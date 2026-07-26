#!/usr/bin/env python3
import argparse
import json
import math
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd


V_LL_BASE_KV = 12.47
FLOAT_FORMAT = "%.15g"


class PipelineError(RuntimeError):
    pass


def ensure(condition, message):
    if not condition:
        raise PipelineError(message)


def load_protocol(data_dir: Path) -> dict:
    with (data_dir / "analysis_protocol.json").open("r", encoding="ascii") as handle:
        return json.load(handle)


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def validate_unique(df: pd.DataFrame, column: str, label: str) -> None:
    dupes = df[df[column].duplicated()][column].tolist()
    ensure(not dupes, f"Duplicate {label} values: {dupes}")


def validate_measurement_uniqueness(df: pd.DataFrame, keys: list[str], label: str) -> None:
    dupes = df[df.duplicated(keys, keep=False)]
    ensure(dupes.empty, f"Duplicate {label} rows detected")


def build_topology(buses: pd.DataFrame, lines: pd.DataFrame, base_mva: float):
    ensure("substation" in set(buses["bus_id"]), "Missing substation bus")
    slack_rows = buses[buses["bus_type"] == "slack"]
    ensure(len(slack_rows) == 1, "Expected exactly one slack bus")
    slack_bus_id = slack_rows.iloc[0]["bus_id"]
    ensure(slack_bus_id == "substation", "Slack bus must be substation")

    validate_unique(buses, "bus_id", "bus_id")
    validate_unique(lines, "line_id", "line_id")
    validate_measurement_uniqueness(lines, ["from_bus", "to_bus"], "line endpoint")

    numeric_cols = ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]
    lines[numeric_cols] = lines[numeric_cols].apply(pd.to_numeric, errors="coerce")
    finite_mask = np.isfinite(lines[numeric_cols].to_numpy()).all(axis=1)
    ensure(bool(finite_mask.all()), "Non-finite required network values detected")

    bus_ids = set(buses["bus_id"])
    ensure(set(lines["from_bus"]).issubset(bus_ids), "Unknown from_bus in lines.csv")
    ensure(set(lines["to_bus"]).issubset(bus_ids), "Unknown to_bus in lines.csv")

    adjacency: dict[str, list[tuple[str, str]]] = {bus_id: [] for bus_id in buses["bus_id"]}
    for row in lines.itertuples(index=False):
        adjacency[row.from_bus].append((row.to_bus, row.line_id))
        adjacency[row.to_bus].append((row.from_bus, row.line_id))

    parent: dict[str, str | None] = {slack_bus_id: None}
    parent_line: dict[str, str] = {}
    order = [slack_bus_id]
    edge_count = 0
    stack = [slack_bus_id]
    while stack:
        current = stack.pop()
        for neighbor, line_id in adjacency[current]:
            if parent[current] == neighbor:
                continue
            if neighbor in parent:
                raise PipelineError("Non-radial topology (cycle) detected")
            parent[neighbor] = current
            parent_line[neighbor] = line_id
            order.append(neighbor)
            stack.append(neighbor)
            edge_count += 1

    ensure(len(parent) == len(buses), "Disconnected network: bus unreachable from substation")
    ensure(edge_count == len(buses) - 1 == len(lines), "Topology must be a radial tree")

    z_base_ohm = (V_LL_BASE_KV ** 2) / base_mva
    i_base_a = (
        base_mva * 1_000_000.0
        / (math.sqrt(3.0) * V_LL_BASE_KV * 1_000.0)
    )

    line_lookup = lines.set_index("line_id").to_dict("index")
    bus_index = {bus_id: idx for idx, bus_id in enumerate(order)}
    parent_idx = np.full(len(order), -1, dtype=int)
    z_branch_pu = np.zeros(len(order), dtype=np.complex128)
    ampacity_a = np.full(len(order), np.nan, dtype=float)
    line_id_for_bus = np.array([""] * len(order), dtype=object)
    children: list[list[int]] = [[] for _ in order]
    line_id_to_bus_index: dict[str, int] = {}

    for bus_id in order[1:]:
        idx = bus_index[bus_id]
        p_bus_id = parent[bus_id]
        assert p_bus_id is not None
        p_idx = bus_index[p_bus_id]
        parent_idx[idx] = p_idx
        children[p_idx].append(idx)

        line_id = parent_line[bus_id]
        line = line_lookup[line_id]
        z_ohm = complex(line["r_ohm_per_km"], line["x_ohm_per_km"]) * line["length_km"]
        z_branch_pu[idx] = z_ohm / z_base_ohm
        ampacity_a[idx] = float(line["ampacity_a"])
        line_id_for_bus[idx] = line_id
        line_id_to_bus_index[line_id] = idx

    sorted_bus_to_topo_idx = np.array([bus_index[bus_id] for bus_id in sorted([bus_id for bus_id in order if bus_id != slack_bus_id])], dtype=int)
    topo_to_sorted_bus_idx = np.full(len(order), -1, dtype=int)
    for sorted_idx, topo_idx in enumerate(sorted_bus_to_topo_idx):
        topo_to_sorted_bus_idx[topo_idx] = sorted_idx

    return {
        "slack_bus_id": slack_bus_id,
        "order": order,
        "bus_index": bus_index,
        "parent_idx": parent_idx,
        "children": children,
        "z_branch_pu": z_branch_pu,
        "ampacity_a": ampacity_a,
        "line_id_for_bus": line_id_for_bus,
        "line_ids_sorted": sorted(lines["line_id"].tolist()),
        "line_id_to_bus_index": line_id_to_bus_index,
        "bus_ids_sorted_non_slack": sorted([bus_id for bus_id in order if bus_id != slack_bus_id]),
        "sorted_bus_to_topo_idx": sorted_bus_to_topo_idx,
        "topo_to_sorted_bus_idx": topo_to_sorted_bus_idx,
        "z_base_ohm": z_base_ohm,
        "i_base_a": i_base_a,
    }


def interpolate_short_interior(series: np.ndarray, limit: int):
    values = series.astype(float, copy=True)
    filled = np.zeros(len(values), dtype=bool)
    idx = 0
    while idx < len(values):
        if not np.isnan(values[idx]):
            idx += 1
            continue
        start = idx
        while idx < len(values) and np.isnan(values[idx]):
            idx += 1
        end = idx - 1
        gap = end - start + 1
        left = start - 1
        right = idx
        if left >= 0 and right < len(values) and gap <= limit:
            left_value = values[left]
            right_value = values[right]
            if np.isfinite(left_value) and np.isfinite(right_value):
                step = (right_value - left_value) / (gap + 1)
                for offset in range(gap):
                    values[start + offset] = left_value + step * (offset + 1)
                    filled[start + offset] = True
    return values, filled


def fill_edge_nans_with_zero(series: np.ndarray):
    values = series.astype(float, copy=True)
    filled = np.zeros(len(values), dtype=bool)
    idx = 0
    while idx < len(values) and np.isnan(values[idx]):
        values[idx] = 0.0
        filled[idx] = True
        idx += 1
    idx = len(values) - 1
    while idx >= 0 and np.isnan(values[idx]):
        values[idx] = 0.0
        filled[idx] = True
        idx -= 1
    return values, filled


def clean_loads(load_raw: pd.DataFrame, all_times: np.ndarray, load_bus_ids: list[str], limit: int):
    validate_measurement_uniqueness(load_raw, ["time_index", "bus_id"], "load measurement")

    indexed = (
        load_raw.assign(
            p_kw=pd.to_numeric(load_raw["p_kw"], errors="coerce"),
            q_kvar=pd.to_numeric(load_raw["q_kvar"], errors="coerce"),
            quality_flag=load_raw["quality_flag"].fillna("missing"),
        )
        .set_index(["time_index", "bus_id"])
        .sort_index()
    )

    full_index = pd.MultiIndex.from_product([all_times, load_bus_ids], names=["time_index", "bus_id"])
    full = indexed.reindex(full_index).reset_index()
    full["quality_flag"] = full["quality_flag"].fillna("missing")

    p_clean = np.empty(len(full), dtype=float)
    q_clean = np.empty(len(full), dtype=float)
    interp_mask = np.zeros(len(full), dtype=bool)
    clip_mask = np.zeros(len(full), dtype=bool)

    for bus_id in load_bus_ids:
        bus_mask = full["bus_id"] == bus_id
        bus_slice = full.loc[bus_mask]
        p_values, p_interp = interpolate_short_interior(bus_slice["p_kw"].to_numpy(dtype=float), limit)
        q_values, q_interp = interpolate_short_interior(bus_slice["q_kvar"].to_numpy(dtype=float), limit)

        negative_mask = (p_values < 0.0) | (q_values < 0.0)
        p_values = np.where(np.isfinite(p_values), np.maximum(p_values, 0.0), p_values)
        q_values = np.where(np.isfinite(q_values), np.maximum(q_values, 0.0), q_values)

        indices = np.flatnonzero(bus_mask.to_numpy())
        p_clean[indices] = p_values
        q_clean[indices] = q_values
        interp_mask[indices] = p_interp | q_interp
        clip_mask[indices] = negative_mask

    full["p_kw"] = p_clean
    full["q_kvar"] = q_clean

    final_flags = []
    for original_flag, did_interp, did_clip in zip(full["quality_flag"], interp_mask, clip_mask, strict=True):
        if did_interp and did_clip:
            final_flags.append("interpolated_and_clipped")
        elif did_interp:
            final_flags.append("interpolated")
        elif did_clip:
            final_flags.append("clipped_negative")
        else:
            final_flags.append(str(original_flag))
    full["quality_flag"] = final_flags

    ensure(np.isfinite(full[["p_kw", "q_kvar"]].to_numpy()).all(), "Non-finite cleaned load measurements remain")

    cleaned_output = full.sort_values(["time_index", "bus_id"]).reset_index(drop=True)
    return cleaned_output


def clean_pv(pv_raw: pd.DataFrame, all_times: np.ndarray, pv_bus_ids: list[str], limit: int):
    validate_measurement_uniqueness(pv_raw, ["time_index", "bus_id"], "PV measurement")

    indexed = (
        pv_raw.assign(p_kw_available=pd.to_numeric(pv_raw["p_kw_available"], errors="coerce"))
        .set_index(["time_index", "bus_id"])
        .sort_index()
    )
    full_index = pd.MultiIndex.from_product([all_times, pv_bus_ids], names=["time_index", "bus_id"])
    full = indexed.reindex(full_index).reset_index()

    cleaned = np.empty(len(full), dtype=float)
    for bus_id in pv_bus_ids:
        bus_mask = full["bus_id"] == bus_id
        bus_values = full.loc[bus_mask, "p_kw_available"].to_numpy(dtype=float)
        bus_values, _ = interpolate_short_interior(bus_values, limit)
        bus_values, _ = fill_edge_nans_with_zero(bus_values)
        indices = np.flatnonzero(bus_mask.to_numpy())
        cleaned[indices] = bus_values

    full["p_kw_available"] = cleaned
    ensure(np.isfinite(full["p_kw_available"].to_numpy()).all(), "Non-finite cleaned PV measurements remain")
    return full.sort_values(["time_index", "bus_id"]).reset_index(drop=True)


def build_time_bus_matrix(df: pd.DataFrame, value_col: str, all_times: np.ndarray, bus_ids: list[str]) -> np.ndarray:
    pivot = (
        df.pivot(index="time_index", columns="bus_id", values=value_col)
        .reindex(index=all_times, columns=bus_ids)
        .to_numpy(dtype=float)
    )
    return pivot


def run_power_flow(
    protocol: dict,
    topology: dict,
    time_series_p_kw: np.ndarray,
    time_series_q_kvar: np.ndarray,
    time_series_pv_kw: np.ndarray,
    pv_scale: float,
    slack_voltage_pu: float,
    ampacity_multiplier: float,
):
    tolerance = float(protocol["power_flow_tolerance"])
    max_iterations = int(protocol["power_flow_max_iterations"])
    base_mva = float(protocol["base_mva"])
    v_min = float(protocol["voltage_min_pu"])
    v_max = float(protocol["voltage_max_pu"])
    thermal_limit = float(protocol["thermal_limit_fraction"])

    order = topology["order"]
    bus_index = topology["bus_index"]
    parent_idx = topology["parent_idx"]
    children = topology["children"]
    z_branch_pu = topology["z_branch_pu"]
    ampacity_a = topology["ampacity_a"]
    line_id_for_bus = topology["line_id_for_bus"]
    line_ids_sorted = topology["line_ids_sorted"]
    line_id_to_bus_index = topology["line_id_to_bus_index"]
    bus_ids_sorted_non_slack = topology["bus_ids_sorted_non_slack"]
    i_base_a = topology["i_base_a"]
    sorted_bus_to_topo_idx = topology["sorted_bus_to_topo_idx"]
    topo_to_sorted_bus_idx = topology["topo_to_sorted_bus_idx"]

    non_slack_topo = order[1:]
    line_sorted_to_topo_idx = np.array([line_id_to_bus_index[line_id] for line_id in line_ids_sorted], dtype=int)

    n_times = time_series_p_kw.shape[0]
    n_buses = len(order)
    n_non_slack = len(non_slack_topo)

    voltage_mags = np.empty((n_times, n_non_slack), dtype=float)
    max_voltage = -np.inf
    min_voltage = np.inf
    max_loading = -np.inf
    critical_bus_id = bus_ids_sorted_non_slack[0]
    critical_line_id = line_ids_sorted[0]
    voltage_violations = 0
    thermal_violations = 0

    slack_voltage = complex(slack_voltage_pu, 0.0)
    branch_ampacity = ampacity_a * ampacity_multiplier

    for t_idx in range(n_times):
        s_bus = np.zeros(n_buses, dtype=np.complex128)
        for bus_id in non_slack_topo:
            idx = bus_index[bus_id]
            column = topo_to_sorted_bus_idx[idx]
            p_kw = time_series_p_kw[t_idx, column] - pv_scale * time_series_pv_kw[t_idx, column]
            q_kvar = time_series_q_kvar[t_idx, column]
            s_bus[idx] = complex(p_kw / 1000.0, q_kvar / 1000.0) / base_mva

        voltage = np.full(n_buses, slack_voltage, dtype=np.complex128)
        for _ in range(max_iterations):
            branch_current = np.zeros(n_buses, dtype=np.complex128)
            for idx in range(n_buses - 1, 0, -1):
                current = np.conj(s_bus[idx] / voltage[idx])
                for child_idx in children[idx]:
                    current += branch_current[child_idx]
                branch_current[idx] = current

            updated = np.empty_like(voltage)
            updated[0] = slack_voltage
            for idx in range(1, n_buses):
                updated[idx] = updated[parent_idx[idx]] - z_branch_pu[idx] * branch_current[idx]

            dv = np.max(np.abs(np.abs(updated) - np.abs(voltage)))
            voltage = updated
            if dv <= tolerance:
                break
        else:
            raise PipelineError(f"Power flow did not converge at time_row={t_idx} scale={pv_scale}")

        voltage_sorted = np.abs(voltage[sorted_bus_to_topo_idx])
        voltage_mags[t_idx, :] = voltage_sorted

        time_max_v = float(np.max(voltage_sorted))
        time_min_v = float(np.min(voltage_sorted))
        if time_max_v > max_voltage:
            max_voltage = time_max_v
            critical_bus_id = bus_ids_sorted_non_slack[int(np.argmax(voltage_sorted))]
        elif time_max_v == max_voltage:
            tied = np.flatnonzero(voltage_sorted == time_max_v)
            if len(tied):
                candidate_bus = bus_ids_sorted_non_slack[int(tied[0])]
                critical_bus_id = min(critical_bus_id, candidate_bus)
        min_voltage = min(min_voltage, time_min_v)

        voltage_violations += int(np.count_nonzero((voltage_sorted < v_min) | (voltage_sorted > v_max)))

        line_loading = np.abs(branch_current[line_sorted_to_topo_idx]) * i_base_a / branch_ampacity[line_sorted_to_topo_idx]
        time_max_loading = float(np.max(line_loading))
        if time_max_loading > max_loading:
            max_loading = time_max_loading
            critical_line_id = line_ids_sorted[int(np.argmax(line_loading))]
        elif time_max_loading == max_loading:
            tied = np.flatnonzero(line_loading == time_max_loading)
            if len(tied):
                candidate_line = line_ids_sorted[int(tied[0])]
                critical_line_id = min(critical_line_id, candidate_line)

        thermal_violations += int(np.count_nonzero(line_loading > thermal_limit))

    return {
        "pv_scale": float(pv_scale),
        "max_voltage_pu": max_voltage,
        "min_voltage_pu": min_voltage,
        "max_line_loading_fraction": max_loading,
        "voltage_violation_count": int(voltage_violations),
        "thermal_violation_count": int(thermal_violations),
        "critical_bus_id": critical_bus_id,
        "critical_line_id": critical_line_id,
        "feasible": voltage_violations == 0 and thermal_violations == 0,
        "voltage_mags": voltage_mags,
    }


def select_hosting_candidate(hosting_rows: list[dict], candidate_scales: list[float]):
    feasible_rows = [row for row in hosting_rows if row["feasible"]]
    if feasible_rows:
        selected = feasible_rows[-1]
        selected_idx = candidate_scales.index(selected["pv_scale"])
        if selected_idx == len(candidate_scales) - 1:
            binding = "none_within_grid"
        else:
            next_row = hosting_rows[selected_idx + 1]
            has_voltage = next_row["voltage_violation_count"] > 0
            has_thermal = next_row["thermal_violation_count"] > 0
            if has_voltage and has_thermal:
                binding = "voltage_and_thermal"
            elif has_voltage:
                binding = "voltage_high"
            elif has_thermal:
                binding = "thermal"
            else:
                binding = "none_within_grid"
        return selected, binding

    selected = min(
        hosting_rows,
        key=lambda row: (
            row["voltage_violation_count"] + row["thermal_violation_count"],
            row["pv_scale"],
        ),
    )
    return selected, "infeasible_at_minimum_scale"


def determine_robust_scale(stress_rows: list[dict], candidate_scales: list[float], scenario_ids: list[str]):
    feasible_by_scale = {}
    for scale in candidate_scales:
        rows = [row for row in stress_rows if row["pv_scale"] == scale]
        feasible_by_scale[scale] = all(row["feasible"] for row in rows)

    feasible_scales = [scale for scale in candidate_scales if feasible_by_scale[scale]]
    robust_scale = feasible_scales[-1] if feasible_scales else candidate_scales[0]

    robust_idx = candidate_scales.index(robust_scale)
    if robust_idx == len(candidate_scales) - 1:
        return robust_scale, "none_within_grid"

    next_scale = candidate_scales[robust_idx + 1]
    failing = sorted(
        row["scenario_id"] for row in stress_rows if row["pv_scale"] == next_scale and not row["feasible"]
    )
    binding_scenario_id = failing[0] if failing else "none_within_grid"
    return robust_scale, binding_scenario_id


def compute_sensitivity(
    protocol: dict,
    topology: dict,
    all_times: np.ndarray,
    bus_ids_sorted_non_slack: list[str],
    p_matrix: np.ndarray,
    q_matrix: np.ndarray,
    pv_matrix: np.ndarray,
    hosting_scale: float,
    hosting_voltages: np.ndarray,
):
    delta_kw = float(protocol.get("sensitivity_delta_kw", 0.001))
    peak_idx = int(np.argmax(hosting_voltages))
    peak_time_idx = peak_idx // hosting_voltages.shape[1]

    base_p = p_matrix[peak_time_idx, :].copy()
    base_q = q_matrix[peak_time_idx, :].copy()
    base_pv = pv_matrix[peak_time_idx, :].copy()

    rows = []
    for bus_position, bus_id in enumerate(bus_ids_sorted_non_slack):
        p_hi_inj = base_p.copy()
        p_lo_inj = base_p.copy()
        p_hi_inj[bus_position] -= delta_kw
        p_lo_inj[bus_position] += delta_kw

        hi = run_power_flow(
            protocol,
            topology,
            p_hi_inj.reshape(1, -1),
            base_q.reshape(1, -1),
            base_pv.reshape(1, -1),
            hosting_scale,
            float(protocol["slack_voltage_pu"]),
            1.0,
        )["voltage_mags"][0, bus_position]
        lo = run_power_flow(
            protocol,
            topology,
            p_lo_inj.reshape(1, -1),
            base_q.reshape(1, -1),
            base_pv.reshape(1, -1),
            hosting_scale,
            float(protocol["slack_voltage_pu"]),
            1.0,
        )["voltage_mags"][0, bus_position]

        rows.append({"bus_id": bus_id, "dv_dp_pu_per_kw": (hi - lo) / (2.0 * delta_kw)})

    sensitivity = pd.DataFrame(rows).sort_values("bus_id").reset_index(drop=True)
    max_bus = sensitivity.iloc[np.argmax(np.abs(sensitivity["dv_dp_pu_per_kw"].to_numpy()))]["bus_id"]
    return sensitivity, max_bus


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format=FLOAT_FORMAT)


def write_report(
    path: Path,
    selected: dict,
    robust_scale: float,
    binding_constraint: str,
    binding_scenario_id: str,
    validation_rmse_pu: float,
    max_sensitivity_bus_id: str,
):
    implication = {
        "voltage_high": "The limiting next-higher candidate is driven by voltage-rise violations, so practical mitigation would focus on voltage control, inverter Volt/VAR or Volt/Watt behavior, or feeder voltage-regulation changes before additional PV is added.",
        "thermal": "The limiting next-higher candidate is driven by conductor or equipment loading, so the practical mitigation is thermal-capacity relief such as reconductoring, uprating, or sectional transfer.",
        "voltage_and_thermal": "The limiting next-higher candidate violates both voltage and thermal constraints, so additional PV would need a combined voltage-control and thermal-capacity strategy.",
        "none_within_grid": "The candidate grid maximum remains feasible, so the analysis does not identify a binding limit within the tested scale range.",
        "infeasible_at_minimum_scale": "Even the minimum tested PV scale is infeasible under the protocol counts, so feeder remediation is needed before incremental PV can be accommodated within this candidate grid.",
    }[binding_constraint]

    text = f"""# Distributed-PV Hosting Capacity Report

## Data cleaning

The pipeline applied the protocol cleaning rules exactly: short interior gaps up to the interpolation limit were linearly interpolated within each bus series, unresolved PV edge gaps were set to zero available generation, and negative load values were clipped to zero. The cleaned load time series are documented in `cleaned_load.csv`. The workflow is fail-fast: if required cleaned load or PV measurements remain non-finite after these steps, it exits nonzero without committing interpreted outputs.

## Power-flow and nominal hosting result

A radial backward-forward sweep AC power flow was solved at every time step for every candidate PV scale on the balanced single-phase feeder equivalent, using the 12.47 kV line-to-line base and the protocol three-phase apparent-power base for per-unit impedance and current conversion. The selected nominal hosting-capacity scale is **{selected["pv_scale"]:.15g}**, with critical voltage at bus **{selected["critical_bus_id"]}** and critical loading on line **{selected["critical_line_id"]}**. The binding constraint is **{binding_constraint}**. {implication}

`hosting_summary.csv` reports the per-scale extrema, violation counts, critical elements, and feasibility flags. `voltage_profile.csv` provides the bus-level evidence behind that decision by recording every modeled non-slack bus voltage for every time step and candidate scale.

## Stress scenarios and robust decision

Each stress scenario scaled load, PV availability, slack voltage, and effective ampacity per the protocol before rerunning the same feasibility screen across the full candidate grid. The robust hosting-capacity scale, defined as the largest candidate feasible in every stress scenario, is **{robust_scale:.15g}**. The stress scenario that first binds the next-higher robust candidate is **{binding_scenario_id}**. Scenario-by-scenario feasibility results are in `stress_summary.csv`.

## Validation and sensitivity

Validation voltages were corrected meter-by-meter using `(voltage_pu - voltage_offset_pu) / voltage_gain` before comparing them with modeled voltages at the protocol validation PV scale. The resulting RMSE is **{validation_rmse_pu:.15g} pu**. Calibration summary statistics are in `validation_calibration.csv`, and row-level modeled-versus-measured residuals are in `validation_residuals.csv`.

Voltage sensitivity at the hosting-capacity scale was computed at the peak-voltage time step using a central finite difference on active-power injection. The highest absolute local sensitivity occurs at bus **{max_sensitivity_bus_id}**; the full per-bus sensitivities are listed in `sensitivity.csv`.

## Limitations

The study uses a balanced single-phase feeder equivalent, fixed load power at each time step, and active-power-only PV injection. It screens only the candidate scales in the protocol grid, so a feasible value between grid points is not searched. Validation is post-decision only by design and does not influence the hosting-capacity selection.
"""
    path.write_text(text, encoding="ascii")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    output_dir = Path(args.output_dir).resolve()

    protocol = load_protocol(data_dir)
    buses = read_csv(data_dir / "buses.csv")
    lines = read_csv(data_dir / "lines.csv")
    load_raw = read_csv(data_dir / "load_measurements.csv")
    pv_raw = read_csv(data_dir / "pv_measurements.csv")
    validation_voltage = read_csv(data_dir / "validation_voltage.csv")
    meter_calibration = read_csv(data_dir / "meter_calibration.csv")

    validate_measurement_uniqueness(validation_voltage, ["time_index", "bus_id"], "validation voltage")
    validate_unique(meter_calibration, "bus_id", "validation calibration bus_id")

    topology = build_topology(buses.copy(), lines.copy(), float(protocol["base_mva"]))
    bus_ids_sorted_non_slack = topology["bus_ids_sorted_non_slack"]

    load_times = np.sort(pd.to_numeric(load_raw["time_index"], errors="raise").unique())
    pv_times = np.sort(pd.to_numeric(pv_raw["time_index"], errors="raise").unique())
    all_times = np.array(sorted(set(load_times).union(set(pv_times))), dtype=int)

    load_bus_ids = sorted(set(load_raw["bus_id"]))
    pv_bus_ids = sorted(set(pv_raw["bus_id"]))
    ensure(load_bus_ids == bus_ids_sorted_non_slack, "Load measurements must cover every non-slack bus")
    ensure(set(pv_bus_ids).issubset(set(bus_ids_sorted_non_slack)), "PV bus is not a modeled non-slack bus")

    cleaning_limit = int(protocol["cleaning"]["interpolate_limit_steps"])
    cleaned_load = clean_loads(load_raw, all_times, load_bus_ids, cleaning_limit)
    cleaned_pv = clean_pv(pv_raw, all_times, pv_bus_ids, cleaning_limit)

    p_matrix = build_time_bus_matrix(cleaned_load, "p_kw", all_times, bus_ids_sorted_non_slack)
    q_matrix = build_time_bus_matrix(cleaned_load, "q_kvar", all_times, bus_ids_sorted_non_slack)

    pv_full = pd.MultiIndex.from_product([all_times, bus_ids_sorted_non_slack], names=["time_index", "bus_id"]).to_frame(index=False)
    pv_full = pv_full.merge(cleaned_pv[["time_index", "bus_id", "p_kw_available"]], on=["time_index", "bus_id"], how="left")
    pv_full["p_kw_available"] = pv_full["p_kw_available"].fillna(0.0)
    pv_matrix = build_time_bus_matrix(pv_full, "p_kw_available", all_times, bus_ids_sorted_non_slack)

    candidate_scales = [float(scale) for scale in protocol["candidate_pv_scales"]]
    nominal_results: dict[float, dict] = {}
    hosting_rows = []
    for scale in candidate_scales:
        result = run_power_flow(
            protocol,
            topology,
            p_matrix,
            q_matrix,
            pv_matrix,
            scale,
            float(protocol["slack_voltage_pu"]),
            1.0,
        )
        nominal_results[scale] = result
        hosting_rows.append({key: value for key, value in result.items() if key != "voltage_mags"})

    selected, binding_constraint = select_hosting_candidate(hosting_rows, candidate_scales)
    selected_scale = float(selected["pv_scale"])

    scenario_defs = sorted(protocol["stress_scenarios"], key=lambda item: item["scenario_id"])
    stress_rows = []
    for scenario in scenario_defs:
        for scale in candidate_scales:
            result = run_power_flow(
                protocol,
                topology,
                p_matrix * float(scenario["load_multiplier"]),
                q_matrix * float(scenario["load_multiplier"]),
                pv_matrix * float(scenario["pv_multiplier"]),
                scale,
                float(protocol["slack_voltage_pu"]) + float(scenario["slack_voltage_delta_pu"]),
                float(scenario["ampacity_multiplier"]),
            )
            row = {key: value for key, value in result.items() if key != "voltage_mags"}
            row["scenario_id"] = scenario["scenario_id"]
            stress_rows.append(row)

    robust_scale, binding_scenario_id = determine_robust_scale(
        stress_rows, candidate_scales, [scenario["scenario_id"] for scenario in scenario_defs]
    )

    sensitivity_df, max_sensitivity_bus_id = compute_sensitivity(
        protocol,
        topology,
        all_times,
        bus_ids_sorted_non_slack,
        p_matrix,
        q_matrix,
        pv_matrix,
        selected_scale,
        nominal_results[selected_scale]["voltage_mags"],
    )

    validation_scale = float(protocol["validation_pv_scale"])
    validation_model = nominal_results.get(validation_scale)
    if validation_model is None:
        validation_model = run_power_flow(
            protocol,
            topology,
            p_matrix,
            q_matrix,
            pv_matrix,
            validation_scale,
            float(protocol["slack_voltage_pu"]),
            1.0,
        )

    validate_measurement_uniqueness(meter_calibration, ["bus_id"], "meter calibration")
    validation = validation_voltage.merge(meter_calibration, on="bus_id", how="left")
    ensure(validation[["voltage_gain", "voltage_offset_pu"]].notna().all().all(), "Missing calibration for validation meter")
    validation["corrected_measured_voltage_pu"] = (
        (pd.to_numeric(validation["voltage_pu"], errors="coerce") - pd.to_numeric(validation["voltage_offset_pu"], errors="coerce"))
        / pd.to_numeric(validation["voltage_gain"], errors="coerce")
    )

    modeled_lookup = {}
    validation_voltage_matrix = validation_model["voltage_mags"]
    time_to_row = {int(time_index): idx for idx, time_index in enumerate(all_times)}
    bus_to_col = {bus_id: idx for idx, bus_id in enumerate(bus_ids_sorted_non_slack)}
    for row in validation.itertuples(index=False):
        modeled_lookup[(int(row.time_index), row.bus_id)] = validation_voltage_matrix[
            time_to_row[int(row.time_index)], bus_to_col[row.bus_id]
        ]

    validation["modeled_voltage_pu"] = [modeled_lookup[(int(t), bus_id)] for t, bus_id in zip(validation["time_index"], validation["bus_id"], strict=True)]
    validation["raw_measured_voltage_pu"] = pd.to_numeric(validation["voltage_pu"], errors="coerce")
    validation["residual_pu"] = validation["modeled_voltage_pu"] - validation["corrected_measured_voltage_pu"]
    validation_rmse_pu = float(np.sqrt(np.mean(np.square(validation["residual_pu"].to_numpy(dtype=float)))))

    validation_residuals = validation[
        [
            "time_index",
            "bus_id",
            "raw_measured_voltage_pu",
            "corrected_measured_voltage_pu",
            "modeled_voltage_pu",
            "residual_pu",
        ]
    ].sort_values(["time_index", "bus_id"]).reset_index(drop=True)

    validation_calibration = validation.groupby("bus_id", as_index=False).agg(
        voltage_gain=("voltage_gain", "first"),
        voltage_offset_pu=("voltage_offset_pu", "first"),
        raw_mean_voltage_pu=("raw_measured_voltage_pu", "mean"),
        corrected_mean_voltage_pu=("corrected_measured_voltage_pu", "mean"),
    )
    validation_calibration["mean_correction_pu"] = (
        validation_calibration["corrected_mean_voltage_pu"] - validation_calibration["raw_mean_voltage_pu"]
    )
    validation_calibration = validation_calibration.sort_values("bus_id").reset_index(drop=True)

    hosting_summary = pd.DataFrame(hosting_rows).sort_values("pv_scale").reset_index(drop=True)
    hosting_summary["feasible"] = hosting_summary["feasible"].map({True: "true", False: "false"})

    stress_summary = pd.DataFrame(stress_rows)[
        [
            "scenario_id",
            "pv_scale",
            "max_voltage_pu",
            "min_voltage_pu",
            "max_line_loading_fraction",
            "voltage_violation_count",
            "thermal_violation_count",
            "critical_bus_id",
            "critical_line_id",
            "feasible",
        ]
    ].sort_values(["scenario_id", "pv_scale"]).reset_index(drop=True)
    stress_summary["feasible"] = stress_summary["feasible"].map({True: "true", False: "false"})

    voltage_profile_rows = []
    for time_index in all_times:
        t_row = time_to_row[int(time_index)]
        for scale in candidate_scales:
            profile = nominal_results[scale]["voltage_mags"][t_row]
            for bus_id in bus_ids_sorted_non_slack:
                voltage_profile_rows.append(
                    {
                        "time_index": int(time_index),
                        "pv_scale": scale,
                        "bus_id": bus_id,
                        "voltage_pu": profile[bus_to_col[bus_id]],
                    }
                )
    voltage_profile = pd.DataFrame(voltage_profile_rows).sort_values(["time_index", "pv_scale", "bus_id"]).reset_index(drop=True)

    answer = {
        "hosting_capacity_scale": selected_scale,
        "robust_hosting_capacity_scale": float(robust_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": selected["critical_bus_id"],
        "critical_line_id": selected["critical_line_id"],
        "validation_rmse_pu": validation_rmse_pu,
        "max_sensitivity_bus_id": max_sensitivity_bus_id,
    }

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_dir.parent) as tmp_dir_name:
        tmp_dir = Path(tmp_dir_name)
        write_csv(cleaned_load, tmp_dir / "cleaned_load.csv")
        write_csv(hosting_summary, tmp_dir / "hosting_summary.csv")
        write_csv(stress_summary, tmp_dir / "stress_summary.csv")
        write_csv(voltage_profile, tmp_dir / "voltage_profile.csv")
        write_csv(validation_calibration, tmp_dir / "validation_calibration.csv")
        write_csv(validation_residuals, tmp_dir / "validation_residuals.csv")
        write_csv(sensitivity_df, tmp_dir / "sensitivity.csv")
        with (tmp_dir / "answer.json").open("w", encoding="ascii") as handle:
            json.dump(answer, handle, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        write_report(
            tmp_dir / "report.md",
            selected,
            float(robust_scale),
            binding_constraint,
            binding_scenario_id,
            validation_rmse_pu,
            max_sensitivity_bus_id,
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        for name in [
            "cleaned_load.csv",
            "hosting_summary.csv",
            "stress_summary.csv",
            "voltage_profile.csv",
            "validation_calibration.csv",
            "validation_residuals.csv",
            "sensitivity.csv",
            "answer.json",
            "report.md",
        ]:
            destination = output_dir / name
            if destination.exists():
                destination.unlink()
            shutil.move(str(tmp_dir / name), str(destination))


if __name__ == "__main__":
    main()
