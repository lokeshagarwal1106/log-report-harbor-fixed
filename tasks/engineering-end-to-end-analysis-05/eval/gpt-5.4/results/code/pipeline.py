#!/usr/bin/env python3
import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


FLOAT_FORMAT = "%.15g"
DEFAULT_SENSITIVITY_DELTA_KW = 0.001
INTERPRETED_ARTIFACTS = [
    "cleaned_load.csv",
    "hosting_summary.csv",
    "stress_summary.csv",
    "voltage_profile.csv",
    "validation_calibration.csv",
    "validation_residuals.csv",
    "sensitivity.csv",
    "answer.json",
    "report.md",
]


class PipelineError(RuntimeError):
    pass


@dataclass
class TreeModel:
    bus_order: list[str]
    non_slack_bus_ids: list[str]
    parent_index: np.ndarray
    children_indices: list[list[int]]
    branch_z_pu_by_bus: np.ndarray
    branch_ampacity_a_by_bus: np.ndarray
    branch_line_id_by_bus: list[str | None]
    current_base_a: float
    base_mva: float


@dataclass
class ScaleResult:
    pv_scale: float
    voltage_mag: np.ndarray
    max_voltage_pu: float
    min_voltage_pu: float
    max_line_loading_fraction: float
    voltage_violation_count: int
    thermal_violation_count: int
    critical_bus_id: str
    critical_line_id: str
    feasible: bool
    line_loading_fraction: np.ndarray


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Distributed-PV hosting capacity pipeline")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def remove_existing_outputs(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in INTERPRETED_ARTIFACTS:
        path = output_dir / name
        if path.exists():
            path.unlink()


def read_inputs(data_dir: Path) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with (data_dir / "analysis_protocol.json").open("r", encoding="ascii") as f:
        protocol = json.load(f)
    buses = pd.read_csv(data_dir / "buses.csv")
    lines = pd.read_csv(data_dir / "lines.csv")
    load = pd.read_csv(data_dir / "load_measurements.csv")
    pv = pd.read_csv(data_dir / "pv_measurements.csv")
    validation = pd.read_csv(data_dir / "validation_voltage.csv")
    calibration = pd.read_csv(data_dir / "meter_calibration.csv")
    return protocol, buses, lines, load, pv, validation, calibration


def require_unique(df: pd.DataFrame, cols: list[str], what: str) -> None:
    if df.duplicated(cols).any():
        raise PipelineError(f"Duplicate {what} detected")


def validate_measurement_keys(load: pd.DataFrame, pv: pd.DataFrame, validation: pd.DataFrame, calibration: pd.DataFrame) -> None:
    require_unique(load, ["time_index", "bus_id"], "load measurement key")
    require_unique(pv, ["time_index", "bus_id"], "PV measurement key")
    require_unique(validation, ["time_index", "bus_id"], "validation measurement key")
    require_unique(calibration, ["bus_id"], "meter calibration bus_id")


def validate_bus_references(
    buses: pd.DataFrame,
    lines: pd.DataFrame,
    load: pd.DataFrame,
    pv: pd.DataFrame,
    validation: pd.DataFrame,
    calibration: pd.DataFrame,
) -> None:
    bus_set = set(buses["bus_id"])
    unknown_line_buses = set(lines["from_bus"]).union(lines["to_bus"]) - bus_set
    if unknown_line_buses:
        raise PipelineError(f"Unknown bus IDs in lines: {sorted(unknown_line_buses)}")

    for name, df in [
        ("load measurements", load),
        ("PV measurements", pv),
        ("validation measurements", validation),
        ("meter calibration", calibration),
    ]:
        unknown = set(df["bus_id"]) - bus_set
        if unknown:
            raise PipelineError(f"Unknown bus IDs in {name}: {sorted(unknown)}")


def build_tree_and_validate(protocol: dict, buses: pd.DataFrame, lines: pd.DataFrame) -> TreeModel:
    require_unique(buses, ["bus_id"], "bus_id")
    require_unique(lines, ["line_id"], "line_id")

    slack_rows = buses.loc[buses["bus_type"] == "slack", "bus_id"]
    if len(slack_rows) != 1 or slack_rows.iloc[0] != "substation":
        raise PipelineError("Expected exactly one slack bus with bus_id 'substation'")
    if "substation" not in set(buses["bus_id"]):
        raise PipelineError("Missing substation bus")

    required_line_cols = ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]
    line_values = lines[required_line_cols].to_numpy(dtype=float)
    if not np.isfinite(line_values).all():
        raise PipelineError("Non-finite required network values detected")

    root = "substation"
    adjacency: dict[str, list[tuple[str, int]]] = {bus_id: [] for bus_id in buses["bus_id"]}
    for line_idx, row in lines.reset_index(drop=True).iterrows():
        adjacency[row["from_bus"]].append((row["to_bus"], line_idx))
        adjacency[row["to_bus"]].append((row["from_bus"], line_idx))

    parent: dict[str, str | None] = {root: None}
    parent_line_idx: dict[str, int] = {}
    bus_order = [root]
    queue: deque[str] = deque([root])
    children: dict[str, list[str]] = {bus_id: [] for bus_id in buses["bus_id"]}

    while queue:
        bus = queue.popleft()
        for neighbor, line_idx in adjacency[bus]:
            if parent[bus] == neighbor:
                continue
            if neighbor in parent:
                raise PipelineError("Non-radial topology detected")
            parent[neighbor] = bus
            parent_line_idx[neighbor] = line_idx
            children[bus].append(neighbor)
            bus_order.append(neighbor)
            queue.append(neighbor)

    if len(parent) != len(buses):
        raise PipelineError("Disconnected network detected")

    v_ll_volts = float(buses["base_kv_ll"].iloc[0]) * 1_000.0
    s_3ph_va = float(protocol["base_mva"]) * 1_000_000.0
    z_base_ohm = (v_ll_volts ** 2) / s_3ph_va
    current_base_a = s_3ph_va / (math.sqrt(3.0) * v_ll_volts)

    bus_index = {bus_id: idx for idx, bus_id in enumerate(bus_order)}
    n_bus = len(bus_order)
    parent_index = np.full(n_bus, -1, dtype=int)
    children_indices: list[list[int]] = [[] for _ in range(n_bus)]
    branch_z_pu_by_bus = np.zeros(n_bus, dtype=np.complex128)
    branch_ampacity_a_by_bus = np.full(n_bus, np.nan, dtype=float)
    branch_line_id_by_bus: list[str | None] = [None] * n_bus

    lines_reset = lines.reset_index(drop=True)
    for bus_id in bus_order[1:]:
        idx = bus_index[bus_id]
        parent_id = parent[bus_id]
        parent_idx = bus_index[parent_id]
        line_row = lines_reset.iloc[parent_line_idx[bus_id]]
        parent_index[idx] = parent_idx
        children_indices[parent_idx].append(idx)
        z_ohm = complex(float(line_row["r_ohm_per_km"]), float(line_row["x_ohm_per_km"])) * float(line_row["length_km"])
        branch_z_pu_by_bus[idx] = z_ohm / z_base_ohm
        branch_ampacity_a_by_bus[idx] = float(line_row["ampacity_a"])
        branch_line_id_by_bus[idx] = str(line_row["line_id"])

    return TreeModel(
        bus_order=bus_order,
        non_slack_bus_ids=bus_order[1:],
        parent_index=parent_index,
        children_indices=children_indices,
        branch_z_pu_by_bus=branch_z_pu_by_bus,
        branch_ampacity_a_by_bus=branch_ampacity_a_by_bus,
        branch_line_id_by_bus=branch_line_id_by_bus,
        current_base_a=current_base_a,
        base_mva=float(protocol["base_mva"]),
    )


def make_full_grid(df: pd.DataFrame, times: list[int], buses: list[str]) -> pd.DataFrame:
    full_index = pd.MultiIndex.from_product([times, buses], names=["time_index", "bus_id"])
    return (
        df.set_index(["time_index", "bus_id"])
        .reindex(full_index)
        .reset_index()
    )


def interpolate_per_bus(df: pd.DataFrame, value_col: str, limit: int) -> pd.Series:
    return df.groupby("bus_id", sort=False)[value_col].transform(
        lambda s: s.interpolate(method="linear", limit=limit, limit_area="inside")
    )


def fill_pv_edge_gaps(series: pd.Series) -> pd.Series:
    values = series.to_numpy(dtype=float, copy=True)
    finite_idx = np.flatnonzero(np.isfinite(values))
    if finite_idx.size == 0:
        values[:] = 0.0
        return pd.Series(values, index=series.index)

    first = finite_idx[0]
    last = finite_idx[-1]
    if first > 0:
        edge = values[:first]
        edge[~np.isfinite(edge)] = 0.0
        values[:first] = edge
    if last + 1 < len(values):
        edge = values[last + 1 :]
        edge[~np.isfinite(edge)] = 0.0
        values[last + 1 :] = edge
    return pd.Series(values, index=series.index)


def clean_load(load: pd.DataFrame, times: list[int], interpolate_limit: int) -> pd.DataFrame:
    load_buses = sorted(load["bus_id"].unique())
    full = make_full_grid(load, times, load_buses).sort_values(["bus_id", "time_index"]).reset_index(drop=True)
    full["quality_flag"] = full["quality_flag"].fillna("missing")

    full["p_kw"] = interpolate_per_bus(full, "p_kw", interpolate_limit)
    full["q_kvar"] = interpolate_per_bus(full, "q_kvar", interpolate_limit)

    interpolated_mask = (
        (full["quality_flag"] == "missing")
        & full["p_kw"].notna()
        & full["q_kvar"].notna()
    )
    clipped_mask = (full["p_kw"] < 0.0) | (full["q_kvar"] < 0.0)
    full["p_kw"] = full["p_kw"].clip(lower=0.0)
    full["q_kvar"] = full["q_kvar"].clip(lower=0.0)

    full["quality_flag"] = np.where(
        interpolated_mask & clipped_mask,
        "interpolated_and_clipped",
        np.where(
            interpolated_mask,
            "interpolated",
            np.where(clipped_mask, "clipped_to_zero", full["quality_flag"]),
        ),
    )

    if not np.isfinite(full[["p_kw", "q_kvar"]].to_numpy(dtype=float)).all():
        raise PipelineError("Non-finite cleaned load measurements remain after cleaning")

    return full.sort_values(["time_index", "bus_id"]).reset_index(drop=True)[
        ["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"]
    ]


def clean_pv(pv: pd.DataFrame, times: list[int], interpolate_limit: int) -> pd.DataFrame:
    pv_buses = sorted(pv["bus_id"].unique())
    full = make_full_grid(pv, times, pv_buses).sort_values(["bus_id", "time_index"]).reset_index(drop=True)
    full["quality_flag"] = full["quality_flag"].fillna("missing")

    full["p_kw_available"] = interpolate_per_bus(full, "p_kw_available", interpolate_limit)
    full["p_kw_available"] = full.groupby("bus_id", sort=False)["p_kw_available"].transform(fill_pv_edge_gaps)

    if not np.isfinite(full["p_kw_available"].to_numpy(dtype=float)).all():
        raise PipelineError("Non-finite cleaned PV measurements remain after cleaning")

    return full.sort_values(["time_index", "bus_id"]).reset_index(drop=True)


def build_measurement_matrix(
    df: pd.DataFrame,
    bus_ids: list[str],
    value_col: str,
    times: list[int],
) -> np.ndarray:
    matrix_df = (
        df.pivot(index="time_index", columns="bus_id", values=value_col)
        .reindex(index=times)
        .reindex(columns=bus_ids, fill_value=0.0)
    )
    return matrix_df.to_numpy(dtype=float)


def solve_power_flow_single(
    tree: TreeModel,
    p_kw: np.ndarray,
    q_kvar: np.ndarray,
    slack_voltage_pu: float,
    tolerance: float,
    max_iterations: int,
) -> tuple[np.ndarray, np.ndarray]:
    s_pu = (p_kw + 1j * q_kvar) / (1000.0 * tree.base_mva)
    n_bus = len(tree.bus_order)
    voltages = np.full(n_bus, complex(slack_voltage_pu, 0.0), dtype=np.complex128)
    branch_currents = np.zeros(n_bus, dtype=np.complex128)

    for _ in range(max_iterations):
        previous = voltages.copy()
        if np.any(np.abs(voltages[1:]) < 1e-14):
            raise PipelineError("Power flow encountered a near-zero bus voltage")
        injection_currents = np.conj(s_pu / voltages[1:])

        branch_currents.fill(0.0)
        for bus_idx in range(n_bus - 1, 0, -1):
            total_current = injection_currents[bus_idx - 1]
            for child_idx in tree.children_indices[bus_idx]:
                total_current += branch_currents[child_idx]
            branch_currents[bus_idx] = total_current

        voltages[0] = complex(slack_voltage_pu, 0.0)
        for bus_idx in range(1, n_bus):
            parent_idx = tree.parent_index[bus_idx]
            voltages[bus_idx] = voltages[parent_idx] - tree.branch_z_pu_by_bus[bus_idx] * branch_currents[bus_idx]

        max_change = float(np.max(np.abs(np.abs(voltages) - np.abs(previous))))
        if max_change <= tolerance:
            return voltages, branch_currents[1:].copy()

    raise PipelineError("Power flow did not converge within the maximum iteration count")


def choose_critical_id(ids: list[str], values: np.ndarray) -> str:
    max_value = float(np.max(values))
    winners = [
        item_id
        for item_id, value in zip(ids, values)
        if math.isclose(float(value), max_value, rel_tol=1e-12, abs_tol=1e-14)
    ]
    return sorted(winners)[0]


def evaluate_scale(
    tree: TreeModel,
    time_indices: np.ndarray,
    load_p_kw: np.ndarray,
    load_q_kvar: np.ndarray,
    pv_available_kw: np.ndarray,
    pv_scale: float,
    slack_voltage_pu: float,
    voltage_min_pu: float,
    voltage_max_pu: float,
    thermal_limit_fraction: float,
    power_flow_tolerance: float,
    power_flow_max_iterations: int,
    load_multiplier: float = 1.0,
    pv_multiplier: float = 1.0,
    ampacity_multiplier: float = 1.0,
) -> ScaleResult:
    n_time = len(time_indices)
    n_bus = len(tree.non_slack_bus_ids)
    n_line = len(tree.non_slack_bus_ids)
    voltage_mag = np.empty((n_time, n_bus), dtype=float)
    line_loading_fraction = np.empty((n_time, n_line), dtype=float)

    for time_pos in range(n_time):
        net_p_kw = load_multiplier * load_p_kw[time_pos] - pv_scale * pv_multiplier * pv_available_kw[time_pos]
        net_q_kvar = load_multiplier * load_q_kvar[time_pos]
        voltages, branch_currents = solve_power_flow_single(
            tree=tree,
            p_kw=net_p_kw,
            q_kvar=net_q_kvar,
            slack_voltage_pu=slack_voltage_pu,
            tolerance=power_flow_tolerance,
            max_iterations=power_flow_max_iterations,
        )
        voltage_mag[time_pos] = np.abs(voltages[1:])
        line_loading_fraction[time_pos] = (
            np.abs(branch_currents) * tree.current_base_a / (tree.branch_ampacity_a_by_bus[1:] * ampacity_multiplier)
        )

    voltage_violation_mask = (voltage_mag < voltage_min_pu) | (voltage_mag > voltage_max_pu)
    thermal_violation_mask = line_loading_fraction > thermal_limit_fraction
    bus_peak = np.max(voltage_mag, axis=0)
    line_peak = np.max(line_loading_fraction, axis=0)

    return ScaleResult(
        pv_scale=float(pv_scale),
        voltage_mag=voltage_mag,
        max_voltage_pu=float(np.max(voltage_mag)),
        min_voltage_pu=float(np.min(voltage_mag)),
        max_line_loading_fraction=float(np.max(line_loading_fraction)),
        voltage_violation_count=int(np.count_nonzero(voltage_violation_mask)),
        thermal_violation_count=int(np.count_nonzero(thermal_violation_mask)),
        critical_bus_id=choose_critical_id(tree.non_slack_bus_ids, bus_peak),
        critical_line_id=choose_critical_id([line_id for line_id in tree.branch_line_id_by_bus[1:]], line_peak),
        feasible=bool((not voltage_violation_mask.any()) and (not thermal_violation_mask.any())),
        line_loading_fraction=line_loading_fraction,
    )


def bool_to_text(value: bool) -> str:
    return "true" if value else "false"


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format=FLOAT_FORMAT)


def summarize_results(results: list[ScaleResult]) -> pd.DataFrame:
    rows = []
    for result in results:
        rows.append(
            {
                "pv_scale": result.pv_scale,
                "max_voltage_pu": result.max_voltage_pu,
                "min_voltage_pu": result.min_voltage_pu,
                "max_line_loading_fraction": result.max_line_loading_fraction,
                "voltage_violation_count": result.voltage_violation_count,
                "thermal_violation_count": result.thermal_violation_count,
                "critical_bus_id": result.critical_bus_id,
                "critical_line_id": result.critical_line_id,
                "feasible": bool_to_text(result.feasible),
            }
        )
    return pd.DataFrame(rows).sort_values(["pv_scale"]).reset_index(drop=True)


def select_hosting_scale(candidate_scales: list[float], results_by_scale: dict[float, ScaleResult]) -> tuple[float, str]:
    feasible_scales = [scale for scale in candidate_scales if results_by_scale[scale].feasible]
    if feasible_scales:
        selected_scale = feasible_scales[-1]
        selected_idx = candidate_scales.index(selected_scale)
        if selected_idx == len(candidate_scales) - 1:
            return selected_scale, "none_within_grid"
        next_result = results_by_scale[candidate_scales[selected_idx + 1]]
        if next_result.voltage_violation_count > 0 and next_result.thermal_violation_count > 0:
            return selected_scale, "voltage_and_thermal"
        if next_result.voltage_violation_count > 0:
            return selected_scale, "voltage_high"
        if next_result.thermal_violation_count > 0:
            return selected_scale, "thermal"
        return selected_scale, "none_within_grid"

    best_scale = candidate_scales[0]
    best_total = results_by_scale[best_scale].voltage_violation_count + results_by_scale[best_scale].thermal_violation_count
    for scale in candidate_scales[1:]:
        total = results_by_scale[scale].voltage_violation_count + results_by_scale[scale].thermal_violation_count
        if total < best_total:
            best_scale = scale
            best_total = total
    return best_scale, "infeasible_at_minimum_scale"


def select_robust_scale(
    candidate_scales: list[float],
    scenario_ids_sorted: list[str],
    stress_results: dict[tuple[str, float], ScaleResult],
) -> tuple[float, str]:
    robust_feasible = []
    for scale in candidate_scales:
        robust_feasible.append((scale, all(stress_results[(scenario_id, scale)].feasible for scenario_id in scenario_ids_sorted)))

    feasible_scales = [scale for scale, feasible in robust_feasible if feasible]
    robust_scale = feasible_scales[-1] if feasible_scales else candidate_scales[0]
    robust_idx = candidate_scales.index(robust_scale)
    if robust_idx == len(candidate_scales) - 1:
        return robust_scale, "none_within_grid"

    next_scale = candidate_scales[robust_idx + 1]
    failing_scenarios = sorted(
        scenario_id
        for scenario_id in scenario_ids_sorted
        if not stress_results[(scenario_id, next_scale)].feasible
    )
    return robust_scale, (failing_scenarios[0] if failing_scenarios else "none_within_grid")


def build_voltage_profile(candidate_scales: list[float], results_by_scale: dict[float, ScaleResult], time_indices: list[int], bus_ids: list[str]) -> pd.DataFrame:
    records = []
    for time_pos, time_index in enumerate(time_indices):
        for scale in candidate_scales:
            voltage_row = results_by_scale[scale].voltage_mag[time_pos]
            for bus_id, voltage in zip(bus_ids, voltage_row):
                records.append(
                    {
                        "time_index": int(time_index),
                        "pv_scale": float(scale),
                        "bus_id": bus_id,
                        "voltage_pu": float(voltage),
                    }
                )
    return pd.DataFrame(records).sort_values(["time_index", "pv_scale", "bus_id"]).reset_index(drop=True)


def compute_validation_outputs(
    validation: pd.DataFrame,
    calibration: pd.DataFrame,
    modeled_by_scale: dict[float, ScaleResult],
    validation_pv_scale: float,
    candidate_scales: list[float],
    tree: TreeModel,
    time_indices: np.ndarray,
    load_p_kw: np.ndarray,
    load_q_kvar: np.ndarray,
    pv_available_kw: np.ndarray,
    slack_voltage_pu: float,
    voltage_min_pu: float,
    voltage_max_pu: float,
    thermal_limit_fraction: float,
    power_flow_tolerance: float,
    power_flow_max_iterations: int,
) -> tuple[pd.DataFrame, pd.DataFrame, float]:
    if validation_pv_scale in modeled_by_scale:
        validation_result = modeled_by_scale[validation_pv_scale]
    else:
        validation_result = evaluate_scale(
            tree=tree,
            time_indices=time_indices,
            load_p_kw=load_p_kw,
            load_q_kvar=load_q_kvar,
            pv_available_kw=pv_available_kw,
            pv_scale=validation_pv_scale,
            slack_voltage_pu=slack_voltage_pu,
            voltage_min_pu=voltage_min_pu,
            voltage_max_pu=voltage_max_pu,
            thermal_limit_fraction=thermal_limit_fraction,
            power_flow_tolerance=power_flow_tolerance,
            power_flow_max_iterations=power_flow_max_iterations,
        )

    calibration_sorted = calibration.sort_values("bus_id").reset_index(drop=True)
    validation_merged = validation.merge(calibration_sorted, on="bus_id", how="left", validate="many_to_one")
    if validation_merged[["voltage_gain", "voltage_offset_pu"]].isna().any().any():
        raise PipelineError("Missing calibration data for at least one validation meter")

    validation_merged["corrected_measured_voltage_pu"] = (
        (validation_merged["voltage_pu"] - validation_merged["voltage_offset_pu"]) / validation_merged["voltage_gain"]
    )
    raw_means = validation_merged.groupby("bus_id", sort=True)["voltage_pu"].mean().rename("raw_mean_voltage_pu")
    corrected_means = (
        validation_merged.groupby("bus_id", sort=True)["corrected_measured_voltage_pu"]
        .mean()
        .rename("corrected_mean_voltage_pu")
    )
    calibration_summary = calibration_sorted.merge(raw_means, on="bus_id").merge(corrected_means, on="bus_id")
    calibration_summary["mean_correction_pu"] = (
        calibration_summary["corrected_mean_voltage_pu"] - calibration_summary["raw_mean_voltage_pu"]
    )
    calibration_summary = calibration_summary[
        [
            "bus_id",
            "voltage_gain",
            "voltage_offset_pu",
            "raw_mean_voltage_pu",
            "corrected_mean_voltage_pu",
            "mean_correction_pu",
        ]
    ].sort_values("bus_id").reset_index(drop=True)

    time_to_pos = {int(time_idx): pos for pos, time_idx in enumerate(time_indices)}
    bus_to_pos = {bus_id: pos for pos, bus_id in enumerate(tree.non_slack_bus_ids)}
    modeled = []
    for _, row in validation_merged.iterrows():
        modeled.append(validation_result.voltage_mag[time_to_pos[int(row["time_index"])], bus_to_pos[str(row["bus_id"])]])
    validation_merged["modeled_voltage_pu"] = modeled
    validation_merged["residual_pu"] = validation_merged["modeled_voltage_pu"] - validation_merged["corrected_measured_voltage_pu"]
    validation_residuals = validation_merged.rename(
        columns={
            "voltage_pu": "raw_measured_voltage_pu",
        }
    )[
        [
            "time_index",
            "bus_id",
            "raw_measured_voltage_pu",
            "corrected_measured_voltage_pu",
            "modeled_voltage_pu",
            "residual_pu",
        ]
    ].sort_values(["time_index", "bus_id"]).reset_index(drop=True)

    rmse = float(np.sqrt(np.mean(np.square(validation_residuals["residual_pu"].to_numpy(dtype=float)))))
    return calibration_summary, validation_residuals, rmse


def compute_sensitivity(
    tree: TreeModel,
    selected_scale: float,
    selected_result: ScaleResult,
    candidate_time_indices: np.ndarray,
    load_p_kw: np.ndarray,
    load_q_kvar: np.ndarray,
    pv_available_kw: np.ndarray,
    slack_voltage_pu: float,
    power_flow_tolerance: float,
    power_flow_max_iterations: int,
    delta_kw: float,
) -> tuple[pd.DataFrame, str]:
    flat_peak_index = int(np.argmax(selected_result.voltage_mag))
    peak_time_pos = flat_peak_index // selected_result.voltage_mag.shape[1]

    base_p_kw = load_p_kw[peak_time_pos] - selected_scale * pv_available_kw[peak_time_pos]
    base_q_kvar = load_q_kvar[peak_time_pos]
    sensitivities = []
    for bus_pos, bus_id in enumerate(tree.non_slack_bus_ids):
        p_plus = base_p_kw.copy()
        p_minus = base_p_kw.copy()
        p_plus[bus_pos] -= delta_kw
        p_minus[bus_pos] += delta_kw

        v_plus, _ = solve_power_flow_single(
            tree=tree,
            p_kw=p_plus,
            q_kvar=base_q_kvar,
            slack_voltage_pu=slack_voltage_pu,
            tolerance=power_flow_tolerance,
            max_iterations=power_flow_max_iterations,
        )
        v_minus, _ = solve_power_flow_single(
            tree=tree,
            p_kw=p_minus,
            q_kvar=base_q_kvar,
            slack_voltage_pu=slack_voltage_pu,
            tolerance=power_flow_tolerance,
            max_iterations=power_flow_max_iterations,
        )
        dv_dp = (abs(v_plus[bus_pos + 1]) - abs(v_minus[bus_pos + 1])) / (2.0 * delta_kw)
        sensitivities.append({"bus_id": bus_id, "dv_dp_pu_per_kw": float(dv_dp)})

    sensitivity_df = pd.DataFrame(sensitivities).sort_values("bus_id").reset_index(drop=True)
    max_abs = float(np.max(np.abs(sensitivity_df["dv_dp_pu_per_kw"].to_numpy(dtype=float))))
    max_sensitivity_bus_id = sorted(
        sensitivity_df.loc[
            np.isclose(
                np.abs(sensitivity_df["dv_dp_pu_per_kw"].to_numpy(dtype=float)),
                max_abs,
                rtol=1e-12,
                atol=1e-14,
            ),
            "bus_id",
        ].tolist()
    )[0]
    return sensitivity_df, max_sensitivity_bus_id


def build_report(
    selected_scale: float,
    robust_scale: float,
    binding_constraint: str,
    binding_scenario_id: str,
    selected_result: ScaleResult,
    validation_rmse_pu: float,
    max_sensitivity_bus_id: str,
) -> str:
    return f"""# Distributed-PV Hosting Capacity Report

## Data cleaning
Load and PV measurements were cleaned under the protocol rules before any engineering interpretation. Short interior gaps of up to the allowed consecutive-step limit were linearly interpolated within each bus time series, trailing and leading unresolved PV gaps were set to zero available generation, and any negative load values were clipped to zero. The analysis is configured to terminate with a nonzero exit status if any required cleaned load or PV value remains non-finite after those steps, so all reported results depend on a fully finite cleaned measurement set.

## Power-flow method
The feeder was modeled as a balanced single-phase equivalent of the 12.47 kV line-to-line radial circuit and solved with a backward-forward sweep at every analyzed time step and candidate PV scale. The substation is the slack reference at the protocol slack voltage, line impedances were converted with the protocol three-phase base definition, and branch currents were converted back to amperes with the corresponding current base for thermal loading checks. Each candidate was accepted only if every non-slack bus voltage stayed within the inclusive planning range and every line loading fraction stayed at or below the thermal limit for every time step.

Radial branch impedance and electrical distance control how strongly downstream buses respond to changing net power flow. Higher resistance and reactance, longer lateral distance from the substation, and lower local load all increase the tendency for downstream voltage rise under PV export and voltage drop under load pickup. That is why the farthest or weakest sections are often the first voltage-planning concern even when upstream buses remain within limits.

## Hosting-capacity decision
The nominal hosting-capacity selection from the protocol candidate grid is `{selected_scale}`. Its binding constraint classification is `{binding_constraint}`. The candidate-scale screening had to evaluate every time step because both load and PV vary materially over time; a single snapshot would miss the combinations of light load, strong PV, or high current that determine actual feasibility. The selected scale's critical bus is `{selected_result.critical_bus_id}`, the location with the highest modeled voltage over the full time horizon, and the critical line is `{selected_result.critical_line_id}`, the line with the highest loading fraction over the same horizon. Those are the planning-focus locations because voltage noncompliance and thermal overloading emerge there first as PV grows.

Line loading is interpreted against each line's ampacity, so a loading fraction above the thermal limit means the modeled current exceeds the conductor or equipment continuous rating used for planning. Exceeding that limit matters because sustained overheating accelerates insulation and conductor aging and can also challenge protection coordination or trigger protective action, so thermal feasibility is a direct hosting-capacity constraint rather than a secondary metric.

## Stress scenarios
The robust hosting capacity across all protocol stress scenarios is `{robust_scale}`. The binding scenario identifier is `{binding_scenario_id}`. This robust result is the largest candidate that remains feasible after applying the scenario multipliers to load, PV availability, slack voltage, and effective ampacity. It is a planning screen for uncertainty, not a replacement for more detailed operational studies, but it identifies whether the nominal decision is stable when the feeder is pushed toward higher-voltage or lower-ampacity conditions.

## Validation and evidence
Validation voltages were corrected with the supplied meter gain and offset before comparison to the model at the protocol validation PV scale. The resulting validation RMSE is `{validation_rmse_pu:.12g}` pu. This calibration-aware comparison is post-decision screening evidence only: it shows whether the simplified feeder model reproduces held-out meter behavior reasonably after calibration, but it is not a certification of an interconnection limit and it does not alter the hosting-capacity decision logic.

The bus with the largest absolute local active-power voltage sensitivity at the hosting-capacity peak-voltage time is `{max_sensitivity_bus_id}`. The file `voltage_profile.csv` provides the time-step-by-time-step modeled voltage evidence behind the feasibility decision by listing the non-slack bus voltages for every candidate PV scale, which makes the limiting times and locations auditable outside the summary tables.

## Limitations
This study uses a balanced single-phase equivalent rather than a full unbalanced three-phase model, assumes PV operates with the measured available real-power profile and no reactive-power control, and treats the candidate grid as the resolution of the hosting-capacity answer. It also relies on the provided load, PV, network, and meter-calibration data quality; the validation result improves confidence in the model but does not remove uncertainty in future operating conditions, switching states, protection settings, or equipment ratings.
"""


def main() -> int:
    args = parse_args()
    data_dir = Path(args.data_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    remove_existing_outputs(output_dir)
    temp_dir = Path(tempfile.mkdtemp(prefix=".pipeline_tmp_", dir=output_dir))

    try:
        protocol, buses, lines, load, pv, validation, calibration = read_inputs(data_dir)
        validate_measurement_keys(load, pv, validation, calibration)
        validate_bus_references(buses, lines, load, pv, validation, calibration)
        tree = build_tree_and_validate(protocol, buses, lines)

        interpolate_limit = int(protocol["cleaning"]["interpolate_limit_steps"])
        time_indices = sorted(int(t) for t in load["time_index"].unique())
        cleaned_load = clean_load(load, time_indices, interpolate_limit)
        cleaned_pv = clean_pv(pv, time_indices, interpolate_limit)

        load_p_kw = build_measurement_matrix(cleaned_load, tree.non_slack_bus_ids, "p_kw", time_indices)
        load_q_kvar = build_measurement_matrix(cleaned_load, tree.non_slack_bus_ids, "q_kvar", time_indices)
        pv_available_kw = build_measurement_matrix(cleaned_pv, tree.non_slack_bus_ids, "p_kw_available", time_indices)

        candidate_scales = [float(scale) for scale in protocol["candidate_pv_scales"]]
        time_index_array = np.asarray(time_indices, dtype=int)
        slack_voltage_pu = float(protocol["slack_voltage_pu"])
        voltage_min_pu = float(protocol["voltage_min_pu"])
        voltage_max_pu = float(protocol["voltage_max_pu"])
        thermal_limit_fraction = float(protocol["thermal_limit_fraction"])
        power_flow_tolerance = float(protocol["power_flow_tolerance"])
        power_flow_max_iterations = int(protocol.get("power_flow_max_iterations", 100))

        nominal_results: list[ScaleResult] = []
        nominal_results_by_scale: dict[float, ScaleResult] = {}
        for scale in candidate_scales:
            result = evaluate_scale(
                tree=tree,
                time_indices=time_index_array,
                load_p_kw=load_p_kw,
                load_q_kvar=load_q_kvar,
                pv_available_kw=pv_available_kw,
                pv_scale=scale,
                slack_voltage_pu=slack_voltage_pu,
                voltage_min_pu=voltage_min_pu,
                voltage_max_pu=voltage_max_pu,
                thermal_limit_fraction=thermal_limit_fraction,
                power_flow_tolerance=power_flow_tolerance,
                power_flow_max_iterations=power_flow_max_iterations,
            )
            nominal_results.append(result)
            nominal_results_by_scale[scale] = result

        hosting_scale, binding_constraint = select_hosting_scale(candidate_scales, nominal_results_by_scale)
        selected_result = nominal_results_by_scale[hosting_scale]

        stress_results: dict[tuple[str, float], ScaleResult] = {}
        stress_rows = []
        scenario_ids_sorted = sorted(str(scenario["scenario_id"]) for scenario in protocol["stress_scenarios"])
        scenario_lookup = {str(scenario["scenario_id"]): scenario for scenario in protocol["stress_scenarios"]}
        for scenario_id in scenario_ids_sorted:
            scenario = scenario_lookup[scenario_id]
            for scale in candidate_scales:
                result = evaluate_scale(
                    tree=tree,
                    time_indices=time_index_array,
                    load_p_kw=load_p_kw,
                    load_q_kvar=load_q_kvar,
                    pv_available_kw=pv_available_kw,
                    pv_scale=scale,
                    slack_voltage_pu=slack_voltage_pu + float(scenario["slack_voltage_delta_pu"]),
                    voltage_min_pu=voltage_min_pu,
                    voltage_max_pu=voltage_max_pu,
                    thermal_limit_fraction=thermal_limit_fraction,
                    power_flow_tolerance=power_flow_tolerance,
                    power_flow_max_iterations=power_flow_max_iterations,
                    load_multiplier=float(scenario["load_multiplier"]),
                    pv_multiplier=float(scenario["pv_multiplier"]),
                    ampacity_multiplier=float(scenario["ampacity_multiplier"]),
                )
                stress_results[(scenario_id, scale)] = result
                stress_rows.append(
                    {
                        "scenario_id": scenario_id,
                        "pv_scale": scale,
                        "max_voltage_pu": result.max_voltage_pu,
                        "min_voltage_pu": result.min_voltage_pu,
                        "max_line_loading_fraction": result.max_line_loading_fraction,
                        "voltage_violation_count": result.voltage_violation_count,
                        "thermal_violation_count": result.thermal_violation_count,
                        "critical_bus_id": result.critical_bus_id,
                        "critical_line_id": result.critical_line_id,
                        "feasible": bool_to_text(result.feasible),
                    }
                )

        robust_scale, binding_scenario_id = select_robust_scale(candidate_scales, scenario_ids_sorted, stress_results)

        validation_pv_scale = float(protocol["validation_pv_scale"])
        validation_calibration, validation_residuals, validation_rmse = compute_validation_outputs(
            validation=validation,
            calibration=calibration,
            modeled_by_scale=nominal_results_by_scale,
            validation_pv_scale=validation_pv_scale,
            candidate_scales=candidate_scales,
            tree=tree,
            time_indices=time_index_array,
            load_p_kw=load_p_kw,
            load_q_kvar=load_q_kvar,
            pv_available_kw=pv_available_kw,
            slack_voltage_pu=slack_voltage_pu,
            voltage_min_pu=voltage_min_pu,
            voltage_max_pu=voltage_max_pu,
            thermal_limit_fraction=thermal_limit_fraction,
            power_flow_tolerance=power_flow_tolerance,
            power_flow_max_iterations=power_flow_max_iterations,
        )

        sensitivity_delta_kw = float(protocol.get("sensitivity_delta_kw", DEFAULT_SENSITIVITY_DELTA_KW))
        sensitivity_df, max_sensitivity_bus_id = compute_sensitivity(
            tree=tree,
            selected_scale=hosting_scale,
            selected_result=selected_result,
            candidate_time_indices=time_index_array,
            load_p_kw=load_p_kw,
            load_q_kvar=load_q_kvar,
            pv_available_kw=pv_available_kw,
            slack_voltage_pu=slack_voltage_pu,
            power_flow_tolerance=power_flow_tolerance,
            power_flow_max_iterations=power_flow_max_iterations,
            delta_kw=sensitivity_delta_kw,
        )

        hosting_summary = summarize_results(nominal_results)
        stress_summary = pd.DataFrame(stress_rows).sort_values(["scenario_id", "pv_scale"]).reset_index(drop=True)
        voltage_profile = build_voltage_profile(candidate_scales, nominal_results_by_scale, time_indices, tree.non_slack_bus_ids)

        answer = {
            "hosting_capacity_scale": float(hosting_scale),
            "robust_hosting_capacity_scale": float(robust_scale),
            "binding_constraint": binding_constraint,
            "binding_scenario_id": binding_scenario_id,
            "critical_bus_id": selected_result.critical_bus_id,
            "critical_line_id": selected_result.critical_line_id,
            "validation_rmse_pu": float(validation_rmse),
            "max_sensitivity_bus_id": max_sensitivity_bus_id,
        }

        report_text = build_report(
            selected_scale=hosting_scale,
            robust_scale=robust_scale,
            binding_constraint=binding_constraint,
            binding_scenario_id=binding_scenario_id,
            selected_result=selected_result,
            validation_rmse_pu=validation_rmse,
            max_sensitivity_bus_id=max_sensitivity_bus_id,
        )

        write_csv(cleaned_load, temp_dir / "cleaned_load.csv")
        write_csv(hosting_summary, temp_dir / "hosting_summary.csv")
        write_csv(stress_summary, temp_dir / "stress_summary.csv")
        write_csv(voltage_profile, temp_dir / "voltage_profile.csv")
        write_csv(validation_calibration, temp_dir / "validation_calibration.csv")
        write_csv(validation_residuals, temp_dir / "validation_residuals.csv")
        write_csv(sensitivity_df, temp_dir / "sensitivity.csv")
        with (temp_dir / "answer.json").open("w", encoding="ascii") as f:
            json.dump(answer, f, ensure_ascii=True, allow_nan=False, indent=2)
            f.write("\n")
        with (temp_dir / "report.md").open("w", encoding="ascii") as f:
            f.write(report_text)

        for artifact in INTERPRETED_ARTIFACTS:
            os.replace(temp_dir / artifact, output_dir / artifact)
        shutil.rmtree(temp_dir)
        return 0
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        sys.stderr.write(f"{exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
