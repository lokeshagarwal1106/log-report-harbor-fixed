#!/usr/bin/env python3
import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import numpy as np
import pandas as pd


OUTPUT_FILES = (
    "cleaned_load.csv",
    "hosting_summary.csv",
    "stress_summary.csv",
    "voltage_profile.csv",
    "validation_residuals.csv",
    "sensitivity.csv",
    "answer.json",
    "report.md",
)


class PipelineError(RuntimeError):
    pass


@dataclass(frozen=True)
class Line:
    line_id: str
    from_bus: str
    to_bus: str
    z_pu: complex
    ampacity_a: float


@dataclass
class FeederModel:
    bus_ids: List[str]
    non_slack_bus_ids: List[str]
    time_index: np.ndarray
    candidate_scales: List[float]
    slack_bus_id: str
    slack_voltage_pu: float
    voltage_min_pu: float
    voltage_max_pu: float
    thermal_limit_fraction: float
    tolerance: float
    max_iterations: int
    base_mva: float
    base_current_a: float
    sensitivity_delta_kw: float
    children: Dict[str, List[str]]
    parent: Dict[str, str]
    line_by_child: Dict[str, Line]
    bfs_order: List[str]
    post_order: List[str]
    load_p_kw: pd.DataFrame
    load_q_kvar: pd.DataFrame
    pv_kw_available: pd.DataFrame


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def remove_existing_outputs(output_dir: Path) -> None:
    for filename in OUTPUT_FILES:
        path = output_dir / filename
        if path.exists():
            path.unlink()


def ensure_unique_values(series: pd.Series, label: str) -> None:
    duplicates = series[series.duplicated()].unique()
    if len(duplicates) > 0:
        raise PipelineError(f"duplicate {label} values detected: {sorted(map(str, duplicates))}")


def load_protocol(data_dir: Path) -> dict:
    with (data_dir / "analysis_protocol.json").open("r", encoding="ascii") as fh:
        return json.load(fh)


def clean_load_measurements(
    data_dir: Path,
    non_slack_bus_ids: List[str],
    protocol: dict,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    raw = pd.read_csv(data_dir / "load_measurements.csv")
    ensure_unique_values(
        raw["time_index"].astype(str) + "|" + raw["bus_id"].astype(str),
        "load_measurement time_index/bus_id",
    )
    time_index = np.sort(raw["time_index"].unique())
    expected_index = pd.MultiIndex.from_product(
        [time_index, non_slack_bus_ids], names=["time_index", "bus_id"]
    )
    load = (
        raw.set_index(["time_index", "bus_id"])
        .reindex(expected_index)
        .sort_index()
        .reset_index()
    )
    load["quality_flag"] = load["quality_flag"].fillna("missing")
    interp_limit = int(protocol["cleaning"]["interpolate_limit_steps"])
    load = load.sort_values(["bus_id", "time_index"]).reset_index(drop=True)
    original_p = load["p_kw"].copy()
    original_q = load["q_kvar"].copy()
    load["p_kw"] = load.groupby("bus_id", sort=False)["p_kw"].transform(
        lambda s: s.interpolate(limit=interp_limit, limit_area="inside")
    )
    load["q_kvar"] = load.groupby("bus_id", sort=False)["q_kvar"].transform(
        lambda s: s.interpolate(limit=interp_limit, limit_area="inside")
    )
    negative_mask = (load["p_kw"] < 0) | (load["q_kvar"] < 0)
    load["p_kw"] = load["p_kw"].clip(lower=0.0)
    load["q_kvar"] = load["q_kvar"].clip(lower=0.0)
    interpolated_mask = (
        original_p.isna() & load["p_kw"].notna()
    ) | (
        original_q.isna() & load["q_kvar"].notna()
    )
    load.loc[interpolated_mask, "quality_flag"] = "interpolated"
    load.loc[negative_mask, "quality_flag"] = "clipped_to_zero"
    if not np.isfinite(load["p_kw"]).all() or not np.isfinite(load["q_kvar"]).all():
        raise PipelineError("non-finite cleaned load measurements remain after cleaning")
    p_kw = load.pivot(index="time_index", columns="bus_id", values="p_kw").loc[:, non_slack_bus_ids]
    q_kvar = load.pivot(index="time_index", columns="bus_id", values="q_kvar").loc[:, non_slack_bus_ids]
    return load.loc[:, ["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"]], p_kw, q_kvar


def clean_pv_measurements(
    data_dir: Path,
    time_index: Iterable[int],
    protocol: dict,
) -> pd.DataFrame:
    raw = pd.read_csv(data_dir / "pv_measurements.csv")
    ensure_unique_values(
        raw["time_index"].astype(str) + "|" + raw["bus_id"].astype(str),
        "pv_measurement time_index/bus_id",
    )
    pv_bus_ids = sorted(raw["bus_id"].unique())
    expected_index = pd.MultiIndex.from_product(
        [list(time_index), pv_bus_ids], names=["time_index", "bus_id"]
    )
    pv = (
        raw.set_index(["time_index", "bus_id"])
        .reindex(expected_index)
        .sort_index()
        .reset_index()
    )
    interp_limit = int(protocol["cleaning"]["interpolate_limit_steps"])
    pv["p_kw_available"] = pv.groupby("bus_id", sort=False)["p_kw_available"].transform(
        lambda s: s.interpolate(limit=interp_limit, limit_area="inside")
    )
    pv["p_kw_available"] = pv["p_kw_available"].fillna(0.0)
    if not np.isfinite(pv["p_kw_available"]).all():
        raise PipelineError("non-finite cleaned PV measurements remain after cleaning")
    return pv.pivot(index="time_index", columns="bus_id", values="p_kw_available").sort_index(axis=1)


def build_topology(data_dir: Path, protocol: dict) -> FeederModel:
    buses = pd.read_csv(data_dir / "buses.csv")
    lines = pd.read_csv(data_dir / "lines.csv")
    ensure_unique_values(buses["bus_id"], "bus_id")
    ensure_unique_values(lines["line_id"], "line_id")
    for column in ("r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"):
        if not np.isfinite(lines[column]).all():
            raise PipelineError(f"non-finite line data detected in {column}")
    slack_rows = buses.loc[buses["bus_type"] == "slack", "bus_id"].tolist()
    if len(slack_rows) != 1:
        raise PipelineError("expected exactly one slack bus")
    slack_bus_id = slack_rows[0]
    bus_ids = buses["bus_id"].tolist()
    non_slack_bus_ids = [bus for bus in bus_ids if bus != slack_bus_id]
    children: Dict[str, List[str]] = {bus: [] for bus in bus_ids}
    parent: Dict[str, str] = {}
    z_base = (float(buses["base_kv_ll"].iloc[0]) * 1e3) ** 2 / (float(protocol["base_mva"]) * 1e6)
    base_current_a = (float(protocol["base_mva"]) * 1e6) / (
        math.sqrt(3.0) * float(buses["base_kv_ll"].iloc[0]) * 1e3
    )
    line_by_child: Dict[str, Line] = {}
    for row in lines.itertuples(index=False):
        if row.from_bus not in children or row.to_bus not in children:
            raise PipelineError(f"line references unknown bus: {row.line_id}")
        if row.to_bus in parent:
            raise PipelineError(f"multiple parents detected for bus {row.to_bus}")
        parent[row.to_bus] = row.from_bus
        children[row.from_bus].append(row.to_bus)
        line_by_child[row.to_bus] = Line(
            line_id=row.line_id,
            from_bus=row.from_bus,
            to_bus=row.to_bus,
            z_pu=complex(
                row.r_ohm_per_km * row.length_km / z_base,
                row.x_ohm_per_km * row.length_km / z_base,
            ),
            ampacity_a=float(row.ampacity_a),
        )
    visited: set = set()
    bfs_order: List[str] = []
    stack = [slack_bus_id]
    while stack:
        bus = stack.pop()
        if bus in visited:
            raise PipelineError("non-radial topology detected")
        visited.add(bus)
        bfs_order.append(bus)
        for child in reversed(sorted(children[bus])):
            stack.append(child)
    if visited != set(bus_ids):
        raise PipelineError("disconnected network detected")
    if len(parent) != len(bus_ids) - 1:
        raise PipelineError("non-radial topology detected")
    post_order = list(reversed(bfs_order))
    cleaned_load_df, load_p_kw, load_q_kvar = clean_load_measurements(
        data_dir=data_dir,
        non_slack_bus_ids=non_slack_bus_ids,
        protocol=protocol,
    )
    pv_kw_available = clean_pv_measurements(
        data_dir=data_dir,
        time_index=load_p_kw.index.to_list(),
        protocol=protocol,
    )
    pv_kw_available = pv_kw_available.reindex(index=load_p_kw.index)
    model = FeederModel(
        bus_ids=bus_ids,
        non_slack_bus_ids=non_slack_bus_ids,
        time_index=load_p_kw.index.to_numpy(),
        candidate_scales=[float(value) for value in protocol["candidate_pv_scales"]],
        slack_bus_id=slack_bus_id,
        slack_voltage_pu=float(protocol["slack_voltage_pu"]),
        voltage_min_pu=float(protocol["voltage_min_pu"]),
        voltage_max_pu=float(protocol["voltage_max_pu"]),
        thermal_limit_fraction=float(protocol["thermal_limit_fraction"]),
        tolerance=float(protocol["power_flow_tolerance"]),
        max_iterations=int(protocol["power_flow_max_iterations"]),
        base_mva=float(protocol["base_mva"]),
        base_current_a=base_current_a,
        sensitivity_delta_kw=float(protocol.get("sensitivity_delta_kw", 0.001)),
        children={bus: sorted(values) for bus, values in children.items()},
        parent=parent,
        line_by_child=line_by_child,
        bfs_order=bfs_order,
        post_order=post_order,
        load_p_kw=load_p_kw,
        load_q_kvar=load_q_kvar,
        pv_kw_available=pv_kw_available,
    )
    model.cleaned_load_df = cleaned_load_df
    return model


def solve_time_step(
    model: FeederModel,
    net_p_kw: Dict[str, float],
    net_q_kvar: Dict[str, float],
    slack_voltage_pu: float,
) -> Tuple[Dict[str, complex], Dict[str, complex]]:
    v = {bus: complex(slack_voltage_pu, 0.0) for bus in model.bus_ids}
    s_pu = {
        bus: complex(net_p_kw[bus] / 1000.0, net_q_kvar[bus] / 1000.0) / model.base_mva
        for bus in model.non_slack_bus_ids
    }
    for _ in range(model.max_iterations):
        v_prev = v.copy()
        injection_current: Dict[str, complex] = {}
        branch_current: Dict[str, complex] = {}
        for bus in model.non_slack_bus_ids:
            bus_voltage = v[bus]
            if abs(bus_voltage) == 0.0:
                raise PipelineError(f"zero voltage encountered at {bus}")
            injection_current[bus] = np.conj(s_pu[bus] / bus_voltage)
        for bus in model.post_order:
            if bus == model.slack_bus_id:
                continue
            total_current = injection_current[bus]
            for child in model.children[bus]:
                total_current += branch_current[child]
            branch_current[bus] = total_current
        v[model.slack_bus_id] = complex(slack_voltage_pu, 0.0)
        for bus in model.bfs_order[1:]:
            parent_bus = model.parent[bus]
            v[bus] = v[parent_bus] - model.line_by_child[bus].z_pu * branch_current[bus]
        max_change = max(
            abs(abs(v[bus]) - abs(v_prev[bus])) for bus in model.non_slack_bus_ids
        )
        if max_change <= model.tolerance:
            return v, branch_current
    raise PipelineError("power flow failed to converge within the iteration limit")


def evaluate_scale(
    model: FeederModel,
    pv_scale: float,
    load_multiplier: float = 1.0,
    pv_multiplier: float = 1.0,
    slack_voltage_delta_pu: float = 0.0,
    ampacity_multiplier: float = 1.0,
) -> dict:
    bus_ids = model.non_slack_bus_ids
    voltage_rows = []
    line_loading_rows = []
    max_voltage_pu = -np.inf
    min_voltage_pu = np.inf
    max_line_loading_fraction = -np.inf
    max_voltage_bus = None
    max_line_id = None
    voltage_violation_count = 0
    thermal_violation_count = 0
    slack_voltage_pu = model.slack_voltage_pu + slack_voltage_delta_pu
    for time_value in model.time_index:
        base_load_p = model.load_p_kw.loc[time_value]
        base_load_q = model.load_q_kvar.loc[time_value]
        base_pv = model.pv_kw_available.reindex(columns=bus_ids, fill_value=0.0).loc[time_value]
        net_p_kw = {
            bus: float(base_load_p[bus] * load_multiplier - base_pv.get(bus, 0.0) * pv_scale * pv_multiplier)
            for bus in bus_ids
        }
        net_q_kvar = {bus: float(base_load_q[bus] * load_multiplier) for bus in bus_ids}
        v, branch_current = solve_time_step(
            model=model,
            net_p_kw=net_p_kw,
            net_q_kvar=net_q_kvar,
            slack_voltage_pu=slack_voltage_pu,
        )
        for bus in bus_ids:
            voltage_pu = abs(v[bus])
            voltage_rows.append((int(time_value), float(pv_scale), bus, voltage_pu))
            if voltage_pu > max_voltage_pu or (
                math.isclose(voltage_pu, max_voltage_pu, rel_tol=0.0, abs_tol=1e-15)
                and (max_voltage_bus is None or bus < max_voltage_bus)
            ):
                max_voltage_pu = voltage_pu
                max_voltage_bus = bus
            min_voltage_pu = min(min_voltage_pu, voltage_pu)
            if voltage_pu < model.voltage_min_pu or voltage_pu > model.voltage_max_pu:
                voltage_violation_count += 1
        for child_bus in model.bfs_order[1:]:
            line = model.line_by_child[child_bus]
            loading_fraction = (
                abs(branch_current[child_bus]) * model.base_current_a
                / (line.ampacity_a * ampacity_multiplier)
            )
            line_loading_rows.append((int(time_value), line.line_id, loading_fraction))
            if loading_fraction > max_line_loading_fraction or (
                math.isclose(loading_fraction, max_line_loading_fraction, rel_tol=0.0, abs_tol=1e-15)
                and (max_line_id is None or line.line_id < max_line_id)
            ):
                max_line_loading_fraction = loading_fraction
                max_line_id = line.line_id
            if loading_fraction > model.thermal_limit_fraction:
                thermal_violation_count += 1
    feasible = voltage_violation_count == 0 and thermal_violation_count == 0
    return {
        "pv_scale": float(pv_scale),
        "max_voltage_pu": float(max_voltage_pu),
        "min_voltage_pu": float(min_voltage_pu),
        "max_line_loading_fraction": float(max_line_loading_fraction),
        "voltage_violation_count": int(voltage_violation_count),
        "thermal_violation_count": int(thermal_violation_count),
        "critical_bus_id": max_voltage_bus,
        "critical_line_id": max_line_id,
        "feasible": feasible,
        "voltage_rows": voltage_rows,
        "line_loading_rows": line_loading_rows,
    }


def select_hosting_scale(hosting_results: List[dict]) -> Tuple[dict, str]:
    feasible_results = [result for result in hosting_results if result["feasible"]]
    if feasible_results:
        selected = max(feasible_results, key=lambda row: row["pv_scale"])
        larger_candidates = [row for row in hosting_results if row["pv_scale"] > selected["pv_scale"]]
        if not larger_candidates:
            binding_constraint = "none_within_grid"
        else:
            first_failing = min(larger_candidates, key=lambda row: row["pv_scale"])
            has_voltage = first_failing["voltage_violation_count"] > 0
            has_thermal = first_failing["thermal_violation_count"] > 0
            if has_voltage and has_thermal:
                binding_constraint = "voltage_and_thermal"
            elif has_voltage:
                binding_constraint = "voltage_high"
            elif has_thermal:
                binding_constraint = "thermal"
            else:
                raise PipelineError("expected the next hosting candidate to be infeasible")
        return selected, binding_constraint
    selected = min(
        hosting_results,
        key=lambda row: (row["voltage_violation_count"] + row["thermal_violation_count"], row["pv_scale"]),
    )
    return selected, "infeasible_at_minimum_scale"


def determine_robust_hosting(stress_results: List[dict], candidate_scales: List[float]) -> Tuple[float, str]:
    by_scale: Dict[float, List[dict]] = {}
    for result in stress_results:
        by_scale.setdefault(result["pv_scale"], []).append(result)
    feasible_scales = [
        scale for scale in candidate_scales if all(row["feasible"] for row in by_scale.get(scale, []))
    ]
    if feasible_scales:
        robust_scale = max(feasible_scales)
    else:
        robust_scale = min(candidate_scales)
    higher_scales = [scale for scale in candidate_scales if scale > robust_scale]
    if not higher_scales:
        return float(robust_scale), "none_within_grid"
    next_scale = min(higher_scales)
    failing_scenarios = sorted(
        row["scenario_id"] for row in by_scale[next_scale] if not row["feasible"]
    )
    if not failing_scenarios:
        raise PipelineError("expected the next robust candidate to be infeasible in at least one scenario")
    return float(robust_scale), failing_scenarios[0]


def compute_validation_outputs(
    data_dir: Path,
    model: FeederModel,
    protocol: dict,
    nominal_by_scale: Dict[float, dict],
) -> Tuple[pd.DataFrame, float]:
    validation = pd.read_csv(data_dir / "validation_voltage.csv")
    validation_scale = float(protocol["validation_pv_scale"])
    if validation_scale in nominal_by_scale:
        voltage_rows = nominal_by_scale[validation_scale]["voltage_rows"]
    else:
        voltage_rows = evaluate_scale(model=model, pv_scale=validation_scale)["voltage_rows"]
    modeled = pd.DataFrame(
        voltage_rows, columns=["time_index", "pv_scale", "bus_id", "modeled_voltage_pu"]
    ).loc[:, ["time_index", "bus_id", "modeled_voltage_pu"]]
    merged = validation.merge(modeled, on=["time_index", "bus_id"], how="left")
    if merged["modeled_voltage_pu"].isna().any():
        raise PipelineError("missing modeled voltage for at least one validation row")
    merged = merged.rename(columns={"voltage_pu": "measured_voltage_pu"})
    merged["residual_pu"] = merged["modeled_voltage_pu"] - merged["measured_voltage_pu"]
    merged = merged.loc[
        :, ["time_index", "bus_id", "measured_voltage_pu", "modeled_voltage_pu", "residual_pu"]
    ].sort_values(["time_index", "bus_id"], kind="mergesort")
    rmse = float(np.sqrt(np.mean(np.square(merged["residual_pu"].to_numpy()))))
    return merged, rmse


def compute_sensitivity(
    model: FeederModel,
    selected_scale: float,
    selected_result: dict,
) -> Tuple[pd.DataFrame, str]:
    peak_voltage = selected_result["max_voltage_pu"]
    peak_time = min(
        row[0]
        for row in selected_result["voltage_rows"]
        if math.isclose(row[3], peak_voltage, rel_tol=0.0, abs_tol=1e-15)
    )
    base_load_p = model.load_p_kw.loc[peak_time]
    base_load_q = model.load_q_kvar.loc[peak_time]
    base_pv = model.pv_kw_available.reindex(columns=model.non_slack_bus_ids, fill_value=0.0).loc[peak_time]
    sensitivity_rows = []
    for bus in sorted(model.non_slack_bus_ids):
        net_p_kw = {
            node: float(base_load_p[node] - base_pv.get(node, 0.0) * selected_scale)
            for node in model.non_slack_bus_ids
        }
        net_q_kvar = {node: float(base_load_q[node]) for node in model.non_slack_bus_ids}
        net_p_plus = dict(net_p_kw)
        net_p_minus = dict(net_p_kw)
        net_p_plus[bus] -= model.sensitivity_delta_kw
        net_p_minus[bus] += model.sensitivity_delta_kw
        v_plus, _ = solve_time_step(
            model=model,
            net_p_kw=net_p_plus,
            net_q_kvar=net_q_kvar,
            slack_voltage_pu=model.slack_voltage_pu,
        )
        v_minus, _ = solve_time_step(
            model=model,
            net_p_kw=net_p_minus,
            net_q_kvar=net_q_kvar,
            slack_voltage_pu=model.slack_voltage_pu,
        )
        dv_dp = (abs(v_plus[bus]) - abs(v_minus[bus])) / (2.0 * model.sensitivity_delta_kw)
        sensitivity_rows.append({"bus_id": bus, "dv_dp_pu_per_kw": float(dv_dp)})
    sensitivity = pd.DataFrame(sensitivity_rows).sort_values("bus_id", kind="mergesort")
    max_bus = sensitivity.iloc[
        sensitivity["dv_dp_pu_per_kw"].abs().to_numpy().argmax()
    ]["bus_id"]
    return sensitivity, str(max_bus)


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format="%.15g")


def write_report(
    output_dir: Path,
    model: FeederModel,
    hosting_scale: float,
    robust_scale: float,
    binding_constraint: str,
    binding_scenario_id: str,
    validation_rmse_pu: float,
) -> None:
    implication = {
        "voltage_high": "The nominal limit is driven by voltage rise, so feeder hosting would most directly improve with voltage-control or impedance-mitigation measures near the critical high-voltage area.",
        "thermal": "The nominal limit is driven by thermal loading, so reconductoring, sectional transfer, or line-rating relief would be the direct planning lever.",
        "voltage_and_thermal": "The nominal limit is joint voltage-rise and thermal stress, so planning would need both voltage-control and conductor-capacity mitigation.",
        "none_within_grid": "The candidate grid did not expose a nominal limiting condition, so the studied grid ceiling is not binding.",
        "infeasible_at_minimum_scale": "Even the lower edge of the candidate grid is infeasible, so the feeder needs remediation before additional PV in this study range can be accommodated.",
    }[binding_constraint]
    report = f"""# Distributed-PV Hosting Capacity Report

## Data cleaning

The pipeline rebuilt a complete load time series for every non-slack bus by linearly interpolating only interior gaps up to the protocol limit and clipping negative load values to zero. PV availability was interpolated the same way and any unresolved leading or trailing gaps were set to zero available generation. The script terminates with a nonzero exit status if any required cleaned load or PV value remains non-finite after these rules, or if the feeder input fails topology or network-value validation.

## Power-flow and hosting decision

The feeder is modeled as a balanced radial single-phase equivalent. For each candidate PV scale and each time step, the script solves an AC backward-forward sweep with the substation fixed at the protocol slack voltage and iterates until the maximum change in bus-voltage magnitude is within tolerance. A candidate is feasible only when every non-slack bus stays within the voltage band and every line loading fraction stays within the thermal limit for all modeled time steps.

The nominal hosting-capacity selection is {hosting_scale:.15g} per unit of the protocol PV scale grid. The binding nominal constraint is `{binding_constraint}`. {implication}

The file `voltage_profile.csv` provides the bus-by-bus modeled voltage evidence behind that decision for every time step and every candidate scale, so the full voltage-feasibility margin can be inspected directly rather than only through aggregate extrema.

## Stress scenarios

The robust hosting-capacity scale, defined as the largest candidate that remains feasible in every protocol stress scenario, is {robust_scale:.15g}. The scenario that first blocks the next larger robust candidate is `{binding_scenario_id}`.

## Validation

At the protocol validation PV scale, modeled voltages were compared against the held-out measurements in `validation_voltage.csv`. The resulting RMSE is {validation_rmse_pu:.15g} pu. The row-level residuals are reported in `validation_residuals.csv`.

## Limitations

This study uses a balanced single-phase equivalent, static time-step power flow, and the provided measurement-derived net-load and PV-availability traces. It does not represent phase imbalance, regulator or capacitor controller dynamics beyond the fixed slack-voltage scenario adjustments, or uncertainty outside the discrete candidate grid and stress scenarios supplied in the protocol.
"""
    (output_dir / "report.md").write_text(report, encoding="ascii")


def main(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    remove_existing_outputs(output_dir)
    protocol = load_protocol(data_dir)
    model = build_topology(data_dir, protocol)
    hosting_results = [evaluate_scale(model=model, pv_scale=scale) for scale in model.candidate_scales]
    hosting_summary = pd.DataFrame(
        [
            {
                "pv_scale": row["pv_scale"],
                "max_voltage_pu": row["max_voltage_pu"],
                "min_voltage_pu": row["min_voltage_pu"],
                "max_line_loading_fraction": row["max_line_loading_fraction"],
                "voltage_violation_count": row["voltage_violation_count"],
                "thermal_violation_count": row["thermal_violation_count"],
                "critical_bus_id": row["critical_bus_id"],
                "critical_line_id": row["critical_line_id"],
                "feasible": "true" if row["feasible"] else "false",
            }
            for row in hosting_results
        ]
    ).sort_values("pv_scale", kind="mergesort")
    selected_result, binding_constraint = select_hosting_scale(hosting_results)
    nominal_by_scale = {row["pv_scale"]: row for row in hosting_results}
    stress_results: List[dict] = []
    for scenario in sorted(protocol["stress_scenarios"], key=lambda row: row["scenario_id"]):
        for scale in model.candidate_scales:
            result = evaluate_scale(
                model=model,
                pv_scale=scale,
                load_multiplier=float(scenario["load_multiplier"]),
                pv_multiplier=float(scenario["pv_multiplier"]),
                slack_voltage_delta_pu=float(scenario["slack_voltage_delta_pu"]),
                ampacity_multiplier=float(scenario["ampacity_multiplier"]),
            )
            stress_results.append({"scenario_id": scenario["scenario_id"], **result})
    stress_summary = pd.DataFrame(
        [
            {
                "scenario_id": row["scenario_id"],
                "pv_scale": row["pv_scale"],
                "max_voltage_pu": row["max_voltage_pu"],
                "min_voltage_pu": row["min_voltage_pu"],
                "max_line_loading_fraction": row["max_line_loading_fraction"],
                "voltage_violation_count": row["voltage_violation_count"],
                "thermal_violation_count": row["thermal_violation_count"],
                "critical_bus_id": row["critical_bus_id"],
                "critical_line_id": row["critical_line_id"],
                "feasible": "true" if row["feasible"] else "false",
            }
            for row in stress_results
        ]
    ).sort_values(["scenario_id", "pv_scale"], kind="mergesort")
    robust_scale, binding_scenario_id = determine_robust_hosting(stress_results, model.candidate_scales)
    voltage_profile = pd.DataFrame(
        [row for result in hosting_results for row in result["voltage_rows"]],
        columns=["time_index", "pv_scale", "bus_id", "voltage_pu"],
    ).sort_values(["time_index", "pv_scale", "bus_id"], kind="mergesort")
    validation_residuals, validation_rmse_pu = compute_validation_outputs(
        data_dir=data_dir,
        model=model,
        protocol=protocol,
        nominal_by_scale=nominal_by_scale,
    )
    sensitivity, max_sensitivity_bus_id = compute_sensitivity(
        model=model,
        selected_scale=selected_result["pv_scale"],
        selected_result=selected_result,
    )
    answer = {
        "hosting_capacity_scale": float(selected_result["pv_scale"]),
        "robust_hosting_capacity_scale": float(robust_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": selected_result["critical_bus_id"],
        "critical_line_id": selected_result["critical_line_id"],
        "validation_rmse_pu": float(validation_rmse_pu),
        "max_sensitivity_bus_id": max_sensitivity_bus_id,
    }
    write_csv(model.cleaned_load_df.sort_values(["time_index", "bus_id"], kind="mergesort"), output_dir / "cleaned_load.csv")
    write_csv(hosting_summary, output_dir / "hosting_summary.csv")
    write_csv(stress_summary, output_dir / "stress_summary.csv")
    write_csv(voltage_profile, output_dir / "voltage_profile.csv")
    write_csv(validation_residuals, output_dir / "validation_residuals.csv")
    write_csv(sensitivity, output_dir / "sensitivity.csv")
    with (output_dir / "answer.json").open("w", encoding="ascii") as fh:
        json.dump(answer, fh, ensure_ascii=True, separators=(",", ":"))
    write_report(
        output_dir=output_dir,
        model=model,
        hosting_scale=selected_result["pv_scale"],
        robust_scale=robust_scale,
        binding_constraint=binding_constraint,
        binding_scenario_id=binding_scenario_id,
        validation_rmse_pu=validation_rmse_pu,
    )
    return 0


if __name__ == "__main__":
    args = parse_args()
    try:
        sys.exit(main(args))
    except PipelineError as exc:
        sys.stderr.write(f"{exc}\n")
        sys.exit(1)
