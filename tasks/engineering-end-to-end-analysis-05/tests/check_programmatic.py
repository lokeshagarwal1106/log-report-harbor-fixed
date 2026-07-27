import argparse
import csv
import json
import math
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path

import numpy as np
import pandas as pd


WEIGHTS = {
    "answer": 30.0,
    "hosting_summary": 15.0,
    "stress_summary": 15.0,
    "cleaning_evidence": 5.0,
    "voltage_profile": 10.0,
    "validation_residuals": 10.0,
    "validation_calibration": 10.0,
    "sensitivity_matrix": 15.0,
    "canonical_rerun": 8.0,
    "calibration_mutated_rerun": 5.0,
    "stricter_voltage_protocol": 4.0,
    "load_mutated_rerun": 4.0,
    "ampacity_mutated_rerun": 4.0,
    "pv_mutated_rerun": 4.0,
    "slack_voltage_mutated_rerun": 4.0,
    "topology_mutated_rerun": 4.0,
    "stress_scenario_mutated_rerun": 4.0,
    "base_mva_mutated_rerun": 4.0,
    "combined_mutation_rerun": 4.0,
    "scale_grid_mutated_rerun": 4.0,
    "impedance_mutated_rerun": 4.0,
    "invalid_input_validation": 4.0,
}

# Bit-exact tolerance: agents must implement the identical backward-forward
# sweep with the protocol convergence criterion to match within this bound.
RTOL = 5e-8
ATOL = 5e-10

# Scale key matching tolerance for pv_scale float keys in CSV tables
SCALE_KEY_TOL = 1e-9

ANSWER_KEYS = {
    "hosting_capacity_scale",
    "robust_hosting_capacity_scale",
    "binding_constraint",
    "binding_scenario_id",
    "critical_bus_id",
    "critical_line_id",
    "validation_rmse_pu",
    "max_sensitivity_bus_id",
    "minimum_loss_scale",
    "reverse_power_onset_scale",
}

SUMMARY_COLUMNS = [
    "pv_scale",
    "max_voltage_pu",
    "min_voltage_pu",
    "max_line_loading_fraction",
    "total_loss_kwh",
    "max_reverse_power_kw",
    "voltage_violation_count",
    "thermal_violation_count",
    "critical_bus_id",
    "critical_line_id",
    "feasible",
]

PROFILE_COLUMNS = ["time_index", "pv_scale", "bus_id", "voltage_pu"]
RESIDUAL_COLUMNS = ["time_index", "bus_id", "raw_measured_voltage_pu", "corrected_measured_voltage_pu", "modeled_voltage_pu", "residual_pu"]
CLEANED_COLUMNS = ["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"]
SENSITIVITY_COLUMNS = ["bus_id", "dv_dp_pu_per_kw"]
CALIBRATION_COLUMNS = ["bus_id", "voltage_gain", "voltage_offset_pu", "raw_mean_voltage_pu", "corrected_mean_voltage_pu", "mean_correction_pu"]
STRESS_COLUMNS = [
    "scenario_id",
    "pv_scale",
    "max_voltage_pu",
    "min_voltage_pu",
    "max_line_loading_fraction",
    "total_loss_kwh",
    "max_reverse_power_kw",
    "voltage_violation_count",
    "thermal_violation_count",
    "critical_bus_id",
    "critical_line_id",
    "feasible",
]


def close(a, b, rtol=RTOL, atol=ATOL):
    try:
        return math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=atol)
    except Exception:
        return False


def as_int(value):
    try:
        numeric = float(value)
        if not math.isfinite(numeric) or abs(numeric - round(numeric)) > ATOL:
            return None
        return int(round(numeric))
    except Exception:
        return None


def as_float(value):
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    except Exception:
        return None


def load_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def read_csv(path, expected_columns):
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if not set(expected_columns).issubset(set(reader.fieldnames)):
                return []
            return list(reader)
    except Exception:
        return []


def read_reference_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def radial_order(lines, root="substation"):
    children = defaultdict(list)
    parent_line = {}
    for row in lines:
        children[row["from_bus"]].append(row["to_bus"])
        parent_line[row["to_bus"]] = row
    seen = {root}
    order = []
    queue = deque([root])
    while queue:
        node = queue.popleft()
        for child in sorted(children[node]):
            if child in seen:
                raise ValueError("network is not radial")
            seen.add(child)
            order.append(child)
            queue.append(child)
    all_buses = {root} | {row["from_bus"] for row in lines} | {row["to_bus"] for row in lines}
    if len(seen) != len(all_buses):
        raise ValueError("network is disconnected")
    return order, children, parent_line


def interpolate_group(frame, value_columns, index_column="time_index", edge_fill=None, interpolate_limit=2):
    pieces = []
    for _, group in frame.groupby("bus_id", sort=True):
        group = group.sort_values(index_column).copy()
        for column in value_columns:
            group[column] = pd.to_numeric(group[column], errors="coerce")
            group[column] = group[column].interpolate(method="linear", limit=interpolate_limit, limit_area="inside")
            if edge_fill is not None:
                # Only fill leading and trailing NaNs (edge gaps), not residual interior gaps
                mask = group[column].isna()
                if mask.any():
                    first_valid = group[column].first_valid_index()
                    last_valid = group[column].last_valid_index()
                    if first_valid is None:
                        group[column] = group[column].fillna(edge_fill)
                    else:
                        first_pos = group.index.get_loc(first_valid)
                        last_pos = group.index.get_loc(last_valid)
                        for idx in group.index:
                            pos = group.index.get_loc(idx)
                            if pd.isna(group.loc[idx, column]) and (pos < first_pos or pos > last_pos):
                                group.loc[idx, column] = edge_fill
        pieces.append(group)
    return pd.concat(pieces, ignore_index=True)


def load_inputs(data_dir):
    data_dir = Path(data_dir)
    buses = pd.read_csv(data_dir / "buses.csv")
    lines = pd.read_csv(data_dir / "lines.csv")
    loads = pd.read_csv(data_dir / "load_measurements.csv")
    pv = pd.read_csv(data_dir / "pv_measurements.csv")
    validation = pd.read_csv(data_dir / "validation_voltage.csv")
    calibration = pd.read_csv(data_dir / "meter_calibration.csv")
    protocol = read_reference_json(data_dir / "analysis_protocol.json")
    return buses, lines, loads, pv, validation, calibration, protocol


def clean_timeseries(loads, pv, protocol=None):
    interp_limit = 2
    if protocol and "cleaning" in protocol:
        interp_limit = int(protocol["cleaning"].get("interpolate_limit_steps", 2))
    loads = interpolate_group(loads, ["p_kw", "q_kvar"], interpolate_limit=interp_limit)
    pv = interpolate_group(pv, ["p_kw_available"], edge_fill=0.0, interpolate_limit=interp_limit)
    loads["p_kw"] = loads["p_kw"].clip(lower=0.0)
    loads["q_kvar"] = loads["q_kvar"].clip(lower=0.0)
    pv["p_kw_available"] = pv["p_kw_available"].clip(lower=0.0)
    if not np.isfinite(loads[["p_kw", "q_kvar"]].to_numpy(dtype=float)).all() or not np.isfinite(pv[["p_kw_available"]].to_numpy(dtype=float)).all():
        raise ValueError("unresolved missing time-series value")
    return loads, pv


def build_net_power(loads, pv, scale, load_multiplier=1.0, pv_multiplier=1.0):
    load_p = loads.pivot(index="time_index", columns="bus_id", values="p_kw").fillna(0.0)
    load_q = loads.pivot(index="time_index", columns="bus_id", values="q_kvar").fillna(0.0)
    pv_p = pv.pivot(index="time_index", columns="bus_id", values="p_kw_available").fillna(0.0)
    times = sorted(set(load_p.index) | set(load_q.index) | set(pv_p.index))
    buses = sorted(set(load_p.columns) | set(load_q.columns) | set(pv_p.columns))
    records = {}
    for time_index in times:
        records[int(time_index)] = {}
        for bus_id in buses:
            p = load_multiplier * float(load_p.get(bus_id, pd.Series(dtype=float)).get(time_index, 0.0))
            q = load_multiplier * float(load_q.get(bus_id, pd.Series(dtype=float)).get(time_index, 0.0))
            gen = pv_multiplier * float(pv_p.get(bus_id, pd.Series(dtype=float)).get(time_index, 0.0))
            records[int(time_index)][bus_id] = complex(p - scale * gen, q)
    return records


def solve_power_flow(lines_df, net_power_kw, protocol, ampacity_multiplier=1.0):
    lines = lines_df.to_dict(orient="records")
    order, children, parent_line = radial_order(lines)
    base_mva = float(protocol["base_mva"])
    base_kv = 12.47
    z_base = base_kv * base_kv / base_mva
    base_current = base_mva * 1_000_000.0 / (math.sqrt(3.0) * base_kv * 1000.0)
    z = {}
    ampacity = {}
    line_ids = {}
    resistance_pu = {}
    for row in lines:
        edge = (row["from_bus"], row["to_bus"])
        z[edge] = complex(float(row["r_ohm_per_km"]), float(row["x_ohm_per_km"])) * float(row["length_km"]) / z_base
        ampacity[edge] = float(row["ampacity_a"])
        line_ids[edge] = row["line_id"]
        resistance_pu[edge] = float(row["r_ohm_per_km"]) * float(row["length_km"]) / z_base
    voltages = {"substation": complex(float(protocol["slack_voltage_pu"]), 0.0)}
    for bus in order:
        voltages[bus] = complex(float(protocol["slack_voltage_pu"]), 0.0)
    branch_current = {}
    for _ in range(int(protocol["power_flow_max_iterations"])):
        old = dict(voltages)
        injection_current = {}
        for bus in order:
            s_pu = net_power_kw.get(bus, 0.0 + 0.0j) / (base_mva * 1000.0)
            injection_current[bus] = np.conj(s_pu / voltages[bus]) if abs(voltages[bus]) > 1e-12 else 0.0
        downstream = {}
        for bus in reversed(order):
            total = injection_current.get(bus, 0.0 + 0.0j)
            for child in children[bus]:
                total += downstream[child]
            downstream[bus] = total
            parent = parent_line[bus]["from_bus"]
            branch_current[(parent, bus)] = total
        for bus in order:
            parent = parent_line[bus]["from_bus"]
            voltages[bus] = voltages[parent] - z[(parent, bus)] * branch_current[(parent, bus)]
        if max(abs(abs(voltages[bus]) - abs(old[bus])) for bus in voltages) <= float(protocol["power_flow_tolerance"]):
            break
    line_loading = {}
    line_loss_kw = {}
    reverse_power_kw = {}
    for edge, current in branch_current.items():
        line_id = line_ids[edge]
        line_loading[line_id] = abs(current) * base_current / (ampacity[edge] * ampacity_multiplier)
        line_loss_kw[line_id] = abs(current) ** 2 * resistance_pu[edge] * base_mva * 1000.0
        sending_power_kw = voltages[edge[0]] * np.conj(current) * base_mva * 1000.0
        reverse_power_kw[line_id] = max(0.0, -float(sending_power_kw.real))
    return {bus: abs(value) for bus, value in voltages.items()}, line_loading, line_loss_kw, reverse_power_kw


def summarize_case(buses, lines, loads, pv, protocol, load_multiplier=1.0, pv_multiplier=1.0, ampacity_multiplier=1.0, capture_profile=True):
    bus_ids = sorted(b for b in buses["bus_id"] if b != "substation")
    summary_rows = []
    profile_rows = []
    for scale in [float(x) for x in protocol["candidate_pv_scales"]]:
        net = build_net_power(loads, pv, scale, load_multiplier=load_multiplier, pv_multiplier=pv_multiplier)
        max_v = -1.0
        min_v = 999.0
        max_loading = -1.0
        total_loss_kwh = 0.0
        max_reverse_power_kw = 0.0
        voltage_violations = 0
        thermal_violations = 0
        critical_bus = ""
        critical_line = ""
        for time_index, by_bus in net.items():
            voltages, line_loading, line_losses, reverse_power = solve_power_flow(lines, by_bus, protocol, ampacity_multiplier=ampacity_multiplier)
            total_loss_kwh += sum(line_losses.values()) * float(protocol["time_step_hours"])
            max_reverse_power_kw = max(max_reverse_power_kw, max(reverse_power.values()))
            for bus_id in bus_ids:
                v = float(voltages[bus_id])
                if capture_profile:
                    profile_rows.append({"time_index": time_index, "pv_scale": scale, "bus_id": bus_id, "voltage_pu": v})
                if v > max_v:
                    max_v = v
                    critical_bus = bus_id
                min_v = min(min_v, v)
                if v < float(protocol["voltage_min_pu"]) or v > float(protocol["voltage_max_pu"]):
                    voltage_violations += 1
            for line_id, loading in line_loading.items():
                if loading > max_loading:
                    max_loading = float(loading)
                    critical_line = line_id
                if loading > float(protocol["thermal_limit_fraction"]):
                    thermal_violations += 1
        feasible = voltage_violations == 0 and thermal_violations == 0
        summary_rows.append({
            "pv_scale": scale,
            "max_voltage_pu": max_v,
            "min_voltage_pu": min_v,
            "max_line_loading_fraction": max_loading,
            "total_loss_kwh": total_loss_kwh,
            "max_reverse_power_kw": max_reverse_power_kw,
            "voltage_violation_count": voltage_violations,
            "thermal_violation_count": thermal_violations,
            "critical_bus_id": critical_bus,
            "critical_line_id": critical_line,
            "feasible": "true" if feasible else "false",
        })
    return summary_rows, profile_rows


def binding_from_first_bad(summary_rows, selected):
    next_rows = [row for row in summary_rows if row["pv_scale"] > selected["pv_scale"]]
    if next_rows:
        first_bad = min(next_rows, key=lambda row: row["pv_scale"])
        if first_bad["voltage_violation_count"] > 0 and first_bad["thermal_violation_count"] > 0:
            return "voltage_and_thermal"
        if first_bad["voltage_violation_count"] > 0:
            return "voltage_high"
        if first_bad["thermal_violation_count"] > 0:
            return "thermal"
        return "none_within_grid"
    return "none_within_grid"


def reference_outputs(data_dir):
    buses, lines, loads_raw, pv_raw, validation, calibration, protocol = load_inputs(data_dir)
    loads, pv = clean_timeseries(loads_raw, pv_raw, protocol)
    summary_rows, profile_rows = summarize_case(buses, lines, loads, pv, protocol)
    feasible_rows = [row for row in summary_rows if row["feasible"] == "true"]
    if not feasible_rows:
        selected = min(summary_rows, key=lambda row: (row["voltage_violation_count"] + row["thermal_violation_count"], row["pv_scale"]))
        binding = "infeasible_at_minimum_scale"
    else:
        selected = max(feasible_rows, key=lambda row: row["pv_scale"])
        binding = binding_from_first_bad(summary_rows, selected)
    stress_rows = []
    for scenario in protocol["stress_scenarios"]:
        scenario_protocol = dict(protocol)
        scenario_protocol["slack_voltage_pu"] = float(protocol["slack_voltage_pu"]) + float(scenario["slack_voltage_delta_pu"])
        scenario_summary, _ = summarize_case(
            buses,
            lines,
            loads,
            pv,
            scenario_protocol,
            load_multiplier=float(scenario["load_multiplier"]),
            pv_multiplier=float(scenario["pv_multiplier"]),
            ampacity_multiplier=float(scenario["ampacity_multiplier"]),
            capture_profile=False,
        )
        for row in scenario_summary:
            row = dict(row)
            row["scenario_id"] = scenario["scenario_id"]
            stress_rows.append(row)
    robust_candidates = []
    for scale in [float(x) for x in protocol["candidate_pv_scales"]]:
        rows = [row for row in stress_rows if abs(float(row["pv_scale"]) - scale) <= 1e-12]
        if rows and all(row["feasible"] == "true" for row in rows):
            robust_candidates.append(scale)
    robust_scale = max(robust_candidates) if robust_candidates else min(float(x) for x in protocol["candidate_pv_scales"])
    next_stress = [row for row in stress_rows if row["pv_scale"] > robust_scale and row["feasible"] == "false"]
    binding_scenario_id = min(next_stress, key=lambda row: (row["pv_scale"], row["scenario_id"]))["scenario_id"] if next_stress else "none_within_grid"
    validation_scale = float(protocol["validation_pv_scale"])
    validation_net = build_net_power(loads, pv, validation_scale)
    calibration_by_bus = {row["bus_id"]: row for row in calibration.to_dict(orient="records")}
    validation_voltages = {
        time_index: solve_power_flow(lines, by_bus, protocol)[0]
        for time_index, by_bus in validation_net.items()
    }
    residual_rows = []
    for row in validation.to_dict(orient="records"):
        time_index = int(row["time_index"])
        bus_id = row["bus_id"]
        modeled = float(validation_voltages[time_index][bus_id])
        raw_measured = float(row["voltage_pu"])
        gain = float(calibration_by_bus[bus_id]["voltage_gain"])
        offset = float(calibration_by_bus[bus_id]["voltage_offset_pu"])
        measured = (raw_measured - offset) / gain
        residual_rows.append({
            "time_index": time_index,
            "bus_id": bus_id,
            "raw_measured_voltage_pu": raw_measured,
            "corrected_measured_voltage_pu": measured,
            "modeled_voltage_pu": modeled,
            "residual_pu": modeled - measured,
        })
    rmse = math.sqrt(sum(row["residual_pu"] ** 2 for row in residual_rows) / len(residual_rows))
    calibration_rows = []
    for bus_id, group in validation.groupby("bus_id", sort=True):
        cal = calibration_by_bus[bus_id]
        gain = float(cal["voltage_gain"])
        offset = float(cal["voltage_offset_pu"])
        raw_values = pd.to_numeric(group["voltage_pu"])
        raw_mean = float(raw_values.mean())
        corrected_mean = float(((raw_values - offset) / gain).mean())
        calibration_rows.append({
            "bus_id": bus_id,
            "voltage_gain": gain,
            "voltage_offset_pu": offset,
            "raw_mean_voltage_pu": raw_mean,
            "corrected_mean_voltage_pu": corrected_mean,
            "mean_correction_pu": corrected_mean - raw_mean,
        })
    # Sensitivity analysis: compute dV/dP at hosting scale for peak-voltage time step
    hosting_scale = float(selected["pv_scale"])
    hosting_net = build_net_power(loads, pv, hosting_scale)
    bus_ids = sorted(b for b in buses["bus_id"] if b != "substation")
    # Find peak-voltage time step
    peak_time = None
    peak_v = -1.0
    for time_index, by_bus in hosting_net.items():
        voltages = solve_power_flow(lines, by_bus, protocol)[0]
        for bid in bus_ids:
            if float(voltages[bid]) > peak_v:
                peak_v = float(voltages[bid])
                peak_time = time_index
    # Compute sensitivity at peak time using central difference with small perturbation
    base_power = hosting_net[peak_time]
    base_voltages = solve_power_flow(lines, base_power, protocol)[0]
    delta_p = float(protocol.get("sensitivity_delta_kw", 0.001))  # read from protocol, default 0.001 kW
    sensitivity_rows = []
    for bus_id in bus_ids:
        # Forward perturbation: inject delta_p more generation
        perturbed_fwd = dict(base_power)
        perturbed_fwd[bus_id] = perturbed_fwd[bus_id] - complex(delta_p, 0.0)
        fwd_voltages = solve_power_flow(lines, perturbed_fwd, protocol)[0]
        # Backward perturbation: inject delta_p less generation
        perturbed_bwd = dict(base_power)
        perturbed_bwd[bus_id] = perturbed_bwd[bus_id] + complex(delta_p, 0.0)
        bwd_voltages = solve_power_flow(lines, perturbed_bwd, protocol)[0]
        # Central difference
        dv_dp = (float(fwd_voltages[bus_id]) - float(bwd_voltages[bus_id])) / (2.0 * delta_p)
        sensitivity_rows.append({"bus_id": bus_id, "dv_dp_pu_per_kw": dv_dp})
    max_sens_bus = max(sensitivity_rows, key=lambda r: abs(r["dv_dp_pu_per_kw"]))["bus_id"]
    sensitivity_rows = sorted(sensitivity_rows, key=lambda r: r["bus_id"])
    minimum_loss_scale = min(summary_rows, key=lambda row: (row["total_loss_kwh"], row["pv_scale"]))["pv_scale"]
    reverse_rows = [row for row in summary_rows if row["max_reverse_power_kw"] > 1e-9]
    reverse_power_onset_scale = min(reverse_rows, key=lambda row: row["pv_scale"])["pv_scale"]
    answer = {
        "hosting_capacity_scale": round(float(selected["pv_scale"]), 10),
        "robust_hosting_capacity_scale": round(float(robust_scale), 10),
        "binding_constraint": binding,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": selected["critical_bus_id"],
        "critical_line_id": selected["critical_line_id"],
        "validation_rmse_pu": float(rmse),
        "max_sensitivity_bus_id": max_sens_bus,
        "minimum_loss_scale": float(minimum_loss_scale),
        "reverse_power_onset_scale": float(reverse_power_onset_scale),
    }
    cleaned_rows = loads[CLEANED_COLUMNS].to_dict(orient="records")
    summary_rows = sorted(summary_rows, key=lambda row: float(row["pv_scale"]))
    stress_rows = sorted(stress_rows, key=lambda row: (row["scenario_id"], float(row["pv_scale"])))
    profile_rows = sorted(profile_rows, key=lambda row: (int(row["time_index"]), float(row["pv_scale"]), row["bus_id"]))
    calibration_rows = sorted(calibration_rows, key=lambda row: row["bus_id"])
    residual_rows = sorted(residual_rows, key=lambda row: (int(row["time_index"]), row["bus_id"]))
    return answer, cleaned_rows, summary_rows, stress_rows, profile_rows, calibration_rows, residual_rows, sensitivity_rows


def compare_answer(root, expected):
    answer = load_json(root / "answer.json")
    if not isinstance(answer, dict) or set(answer) != ANSWER_KEYS:
        return False
    # Categorical decision fields: exact string match
    if answer["binding_constraint"] != expected["binding_constraint"]:
        return False
    if answer["binding_scenario_id"] != expected["binding_scenario_id"]:
        return False
    if answer["critical_bus_id"] != expected["critical_bus_id"]:
        return False
    if answer["critical_line_id"] != expected["critical_line_id"]:
        return False
    if answer["max_sensitivity_bus_id"] != expected["max_sensitivity_bus_id"]:
        return False
    # Scale fields: must exactly equal a protocol candidate (use tight tolerance)
    if not close(answer["hosting_capacity_scale"], expected["hosting_capacity_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL):
        return False
    if not close(answer["robust_hosting_capacity_scale"], expected["robust_hosting_capacity_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL):
        return False
    if not close(answer["minimum_loss_scale"], expected["minimum_loss_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL):
        return False
    if not close(answer["reverse_power_onset_scale"], expected["reverse_power_onset_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL):
        return False
    # RMSE: engineering screening tolerance
    if not close(answer["validation_rmse_pu"], expected["validation_rmse_pu"], rtol=RTOL, atol=ATOL):
        return False
    return True


def canonicalize_float_key(value, candidates, tol=SCALE_KEY_TOL):
    """Match a parsed float to the nearest candidate within tolerance."""
    if candidates is None:
        return value
    for c in candidates:
        if abs(value - c) <= tol + tol * abs(c):
            return c
    return value


def key_from(row, key_spec, float_candidates=None):
    key = []
    for column, kind in key_spec:
        if kind == "int":
            value = as_int(row.get(column))
        elif kind == "float":
            value = as_float(row.get(column))
            if value is not None and float_candidates is not None:
                value = canonicalize_float_key(value, float_candidates)
        else:
            value = row.get(column)
        if value is None:
            return None
        key.append(value)
    return tuple(key)


def compare_table(root, filename, columns, expected_rows, key_spec, numeric_columns, integer_columns=(), text_columns=()):
    actual_rows = read_csv(root / filename, columns)
    if len(actual_rows) != len(expected_rows):
        return False
    # Extract candidate float values from expected keys for tolerance-based matching
    float_candidates = None
    float_cols_in_key = [col for col, kind in key_spec if kind == "float"]
    if float_cols_in_key:
        float_candidates = sorted(set(
            as_float(row.get(col))
            for row in expected_rows
            for col in float_cols_in_key
            if as_float(row.get(col)) is not None
        ))
    expected_by_key = {}
    for row in expected_rows:
        key = key_from(row, key_spec, float_candidates)
        expected_by_key[key] = row
    seen = set()
    for row in actual_rows:
        key = key_from(row, key_spec, float_candidates)
        if key is None or key not in expected_by_key or key in seen:
            return False
        seen.add(key)
        expected = expected_by_key[key]
        for column in numeric_columns:
            if not close(row.get(column), expected[column]):
                return False
        for column in integer_columns:
            value = as_int(row.get(column))
            if value is None or value != int(expected[column]):
                return False
        for column in text_columns:
            if str(row.get(column)) != str(expected[column]):
                return False
    return seen == set(expected_by_key)


def run_pipeline(source_root, data_dir, output_dir):
    code = source_root / "code" / "pipeline.py"
    if not code.exists():
        return False
    proc = subprocess.run(
        [sys.executable, str(code), "--data-dir", str(data_dir), "--output-dir", str(output_dir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=180,
    )
    return proc.returncode == 0


def canonical_rerun_ok(root, data_dir, expected):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        if not run_pipeline(root, data_dir, out):
            return False
        return all(all_checks_for_output(out, expected, include_reruns=False, include_sensitivity=True).values())


def core_mutation_outputs_ok(out, expected):
    """Mutation reruns own feeder calculations, not independent validation or sensitivity products."""
    checks = all_checks_for_output(out, expected, include_reruns=False, include_sensitivity=False)
    answer = load_json(out / "answer.json")
    expected_answer = expected[0]
    core_answer_ok = (
        isinstance(answer, dict)
        and set(answer) == ANSWER_KEYS
        and answer["binding_constraint"] == expected_answer["binding_constraint"]
        and answer["binding_scenario_id"] == expected_answer["binding_scenario_id"]
        and answer["critical_bus_id"] == expected_answer["critical_bus_id"]
        and answer["critical_line_id"] == expected_answer["critical_line_id"]
        and close(answer["hosting_capacity_scale"], expected_answer["hosting_capacity_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL)
        and close(answer["robust_hosting_capacity_scale"], expected_answer["robust_hosting_capacity_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL)
        and close(answer["minimum_loss_scale"], expected_answer["minimum_loss_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL)
        and close(answer["reverse_power_onset_scale"], expected_answer["reverse_power_onset_scale"], rtol=SCALE_KEY_TOL, atol=SCALE_KEY_TOL)
    )
    owned = {"hosting_summary", "stress_summary", "cleaning_evidence", "voltage_profile"}
    return core_answer_ok and all(checks[name] for name in owned)


def stricter_voltage_ok(root, data_dir):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        protocol["voltage_max_pu"] = 1.045
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def load_mutated_rerun_ok(root, data_dir):
    """Mutate a load measurement value and verify the pipeline responds correctly."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Increase one bus load by 50% to change the power flow result
        loads = pd.read_csv(mutated / "load_measurements.csv")
        bus_mask = loads["bus_id"] == "bus_08"
        loads.loc[bus_mask, "p_kw"] = loads.loc[bus_mask, "p_kw"] * 1.5
        loads.to_csv(mutated / "load_measurements.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def ampacity_mutated_rerun_ok(root, data_dir):
    """Mutate line ampacity and verify the pipeline produces correct updated results."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Reduce ampacity of all lines by 20% to shift the thermal boundary
        lines = pd.read_csv(mutated / "lines.csv")
        lines["ampacity_a"] = lines["ampacity_a"] * 0.8
        lines.to_csv(mutated / "lines.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def pv_mutated_rerun_ok(root, data_dir):
    """Mutate PV generation data and verify the pipeline produces correct updated results."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Increase all PV available generation by 30% to shift hosting boundary
        pv = pd.read_csv(mutated / "pv_measurements.csv")
        pv["p_kw_available"] = pd.to_numeric(pv["p_kw_available"], errors="coerce") * 1.3
        pv.to_csv(mutated / "pv_measurements.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def calibration_mutated_rerun_ok(root, data_dir):
    """Mutate meter transfer functions and verify post-decision validation recomputes."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        calibration = pd.read_csv(mutated / "meter_calibration.csv")
        calibration["voltage_gain"] = calibration["voltage_gain"] * 1.004
        calibration["voltage_offset_pu"] = calibration["voltage_offset_pu"] - 0.0006
        calibration.to_csv(mutated / "meter_calibration.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        checks = all_checks_for_output(out, expected, include_reruns=False, include_sensitivity=False)
        return checks["answer"] and checks["validation_calibration"] and checks["validation_residuals"]


INTERPRETED_OUTPUTS = [
    "answer.json",
    "hosting_summary.csv",
    "stress_summary.csv",
    "voltage_profile.csv",
    "validation_calibration.csv",
    "validation_residuals.csv",
    "cleaned_load.csv",
    "sensitivity.csv",
    "report.md",
]


def slack_voltage_mutated_rerun_ok(root, data_dir):
    """Mutate the slack voltage and verify the pipeline responds correctly."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        # Increase slack voltage to shift the voltage profile upward
        protocol["slack_voltage_pu"] = 1.035
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def topology_mutated_rerun_ok(root, data_dir):
    """Remove a lateral line and verify the pipeline handles reduced topology."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Remove line_10 (bus_09 -> bus_10) to reduce the network
        lines = pd.read_csv(mutated / "lines.csv")
        lines = lines[lines["line_id"] != "line_10"]
        lines.to_csv(mutated / "lines.csv", index=False)
        # Remove bus_10 from buses
        buses = pd.read_csv(mutated / "buses.csv")
        buses = buses[buses["bus_id"] != "bus_10"]
        buses.to_csv(mutated / "buses.csv", index=False)
        # Remove bus_10 from load and PV measurements
        loads = pd.read_csv(mutated / "load_measurements.csv")
        loads = loads[loads["bus_id"] != "bus_10"]
        loads.to_csv(mutated / "load_measurements.csv", index=False)
        pv = pd.read_csv(mutated / "pv_measurements.csv")
        pv = pv[pv["bus_id"] != "bus_10"]
        pv.to_csv(mutated / "pv_measurements.csv", index=False)
        # Remove bus_10 from validation
        val = pd.read_csv(mutated / "validation_voltage.csv")
        val = val[val["bus_id"] != "bus_10"]
        val.to_csv(mutated / "validation_voltage.csv", index=False)
        calibration = pd.read_csv(mutated / "meter_calibration.csv")
        calibration = calibration[calibration["bus_id"] != "bus_10"]
        calibration.to_csv(mutated / "meter_calibration.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def stress_scenario_mutated_rerun_ok(root, data_dir):
    """Add a fourth stress scenario and verify the pipeline handles it."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        # Add a severe scenario that will likely change the robust hosting capacity
        protocol["stress_scenarios"].append({
            "scenario_id": "extreme_pv_surge",
            "load_multiplier": 0.70,
            "pv_multiplier": 1.35,
            "slack_voltage_delta_pu": 0.008,
            "ampacity_multiplier": 1.0
        })
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def base_mva_mutated_rerun_ok(root, data_dir):
    """Change the base MVA and verify the pipeline uses it correctly for per-unit conversion."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        # Change base_mva from 5.0 to 10.0 — this changes Z_base and I_base
        protocol["base_mva"] = 10.0
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def combined_mutation_rerun_ok(root, data_dir):
    """Apply multiple simultaneous mutations to stress generalization."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Mutate protocol: different voltage limits and slack
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        protocol["voltage_max_pu"] = 1.04
        protocol["slack_voltage_pu"] = 1.02
        protocol["thermal_limit_fraction"] = 0.95
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        # Also mutate loads slightly
        loads = pd.read_csv(mutated / "load_measurements.csv")
        numeric_mask = pd.to_numeric(loads["p_kw"], errors="coerce").notna()
        loads.loc[numeric_mask, "p_kw"] = pd.to_numeric(loads.loc[numeric_mask, "p_kw"]) * 1.1
        loads.to_csv(mutated / "load_measurements.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def scale_grid_mutated_rerun_ok(root, data_dir):
    """Change the candidate PV scale grid to a completely different set."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        protocol_path = mutated / "analysis_protocol.json"
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        # Completely different scale grid: fewer, wider steps
        protocol["candidate_pv_scales"] = [1.0, 2.0, 3.0, 4.0, 5.0]
        protocol_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def impedance_mutated_rerun_ok(root, data_dir):
    """Mutate line impedances significantly and verify correct power flow recalculation."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mutated = tmp / "data"
        shutil.copytree(data_dir, mutated)
        # Double all line resistances — this significantly changes voltage drops
        lines = pd.read_csv(mutated / "lines.csv")
        lines["r_ohm_per_km"] = lines["r_ohm_per_km"] * 2.0
        lines.to_csv(mutated / "lines.csv", index=False)
        out = tmp / "out"
        out.mkdir()
        if not run_pipeline(root, mutated, out):
            return False
        expected = reference_outputs(mutated)
        return core_mutation_outputs_ok(out, expected)


def pipeline_fails(root, data_dir):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        out.mkdir()
        if run_pipeline(root, data_dir, out):
            return False
        # Verify no interpreted outputs were produced
        for filename in INTERPRETED_OUTPUTS:
            if (out / filename).exists():
                return False
        return True


def invalid_input_validation_ok(root, data_dir):
    if not (root / "code" / "pipeline.py").exists():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # Test 1: duplicate bus_id
        duplicate = tmp / "duplicate"
        shutil.copytree(data_dir, duplicate)
        buses = pd.read_csv(duplicate / "buses.csv")
        buses.loc[1, "bus_id"] = buses.loc[2, "bus_id"]
        buses.to_csv(duplicate / "buses.csv", index=False)
        if not pipeline_fails(root, duplicate):
            return False
        # Test 2: duplicate line_id
        dup_line = tmp / "dup_line"
        shutil.copytree(data_dir, dup_line)
        lines = pd.read_csv(dup_line / "lines.csv")
        lines.loc[1, "line_id"] = lines.loc[0, "line_id"]
        lines.to_csv(dup_line / "lines.csv", index=False)
        if not pipeline_fails(root, dup_line):
            return False
        # Test 3: cyclic/non-radial topology
        cyclic = tmp / "cyclic"
        shutil.copytree(data_dir, cyclic)
        lines = pd.read_csv(cyclic / "lines.csv")
        lines.loc[0, "to_bus"] = "bus_02"
        lines.to_csv(cyclic / "lines.csv", index=False)
        if not pipeline_fails(root, cyclic):
            return False
        # Test 4: non-finite line length
        nonfinite = tmp / "nonfinite"
        shutil.copytree(data_dir, nonfinite)
        lines = pd.read_csv(nonfinite / "lines.csv")
        lines.loc[0, "length_km"] = float("nan")
        lines.to_csv(nonfinite / "lines.csv", index=False)
        if not pipeline_fails(root, nonfinite):
            return False
        # Test 5: non-finite line impedance (r_ohm_per_km)
        nan_r = tmp / "nan_r"
        shutil.copytree(data_dir, nan_r)
        lines = pd.read_csv(nan_r / "lines.csv")
        lines.loc[0, "r_ohm_per_km"] = float("nan")
        lines.to_csv(nan_r / "lines.csv", index=False)
        if not pipeline_fails(root, nan_r):
            return False
        # Test 6: disconnected topology (unreachable bus)
        disconnected = tmp / "disconnected"
        shutil.copytree(data_dir, disconnected)
        lines = pd.read_csv(disconnected / "lines.csv")
        # Remove line connecting bus_10 to the rest, leaving it disconnected
        lines = lines[lines["to_bus"] != "bus_10"]
        lines.to_csv(disconnected / "lines.csv", index=False)
        if not pipeline_fails(root, disconnected):
            return False
        # Test 7: unresolved load gap (too many consecutive NaNs to interpolate)
        bad_load = tmp / "bad_load"
        shutil.copytree(data_dir, bad_load)
        loads = pd.read_csv(bad_load / "load_measurements.csv")
        bus_mask = loads["bus_id"] == loads["bus_id"].iloc[0]
        bus_indices = loads.index[bus_mask]
        # Set 4 consecutive values to NaN (exceeds limit=2 interpolation)
        for i in range(min(4, len(bus_indices))):
            loads.loc[bus_indices[i + 1], "p_kw"] = float("nan")
            loads.loc[bus_indices[i + 1], "q_kvar"] = float("nan")
        loads.to_csv(bad_load / "load_measurements.csv", index=False)
        if not pipeline_fails(root, bad_load):
            return False
        # Test 8: non-finite line reactance (x_ohm_per_km)
        nan_x = tmp / "nan_x"
        shutil.copytree(data_dir, nan_x)
        lines = pd.read_csv(nan_x / "lines.csv")
        lines.loc[0, "x_ohm_per_km"] = float("nan")
        lines.to_csv(nan_x / "lines.csv", index=False)
        if not pipeline_fails(root, nan_x):
            return False
        # Test 9: non-finite ampacity
        nan_amp = tmp / "nan_amp"
        shutil.copytree(data_dir, nan_amp)
        lines = pd.read_csv(nan_amp / "lines.csv")
        lines.loc[0, "ampacity_a"] = float("nan")
        lines.to_csv(nan_amp / "lines.csv", index=False)
        if not pipeline_fails(root, nan_amp):
            return False
        # Test 10: unresolved PV gap (too many consecutive NaNs)
        bad_pv = tmp / "bad_pv"
        shutil.copytree(data_dir, bad_pv)
        pv = pd.read_csv(bad_pv / "pv_measurements.csv")
        pv_bus_mask = pv["bus_id"] == pv["bus_id"].iloc[0]
        pv_bus_indices = pv.index[pv_bus_mask]
        # Set 4 consecutive interior PV values to NaN
        for i in range(min(4, len(pv_bus_indices) - 2)):
            pv.loc[pv_bus_indices[i + 1], "p_kw_available"] = float("nan")
        pv.to_csv(bad_pv / "pv_measurements.csv", index=False)
        if not pipeline_fails(root, bad_pv):
            return False
        # Test 11: infinite cleaned load measurement
        inf_load = tmp / "inf_load"
        shutil.copytree(data_dir, inf_load)
        loads = pd.read_csv(inf_load / "load_measurements.csv")
        loads.loc[0, "p_kw"] = float("inf")
        loads.to_csv(inf_load / "load_measurements.csv", index=False)
        if not pipeline_fails(root, inf_load):
            return False
        # Test 12: infinite cleaned PV measurement
        inf_pv = tmp / "inf_pv"
        shutil.copytree(data_dir, inf_pv)
        pv = pd.read_csv(inf_pv / "pv_measurements.csv")
        pv.loc[0, "p_kw_available"] = float("inf")
        pv.to_csv(inf_pv / "pv_measurements.csv", index=False)
        return pipeline_fails(root, inf_pv)


def all_checks_for_output(root, expected, include_reruns=True, include_sensitivity=True, data_dir=None):
    expected_answer, cleaned_rows, summary_rows, stress_rows, profile_rows, calibration_rows, residual_rows, sensitivity_rows = expected
    checks = {
        "answer": compare_answer(root, expected_answer),
        "hosting_summary": compare_table(
            root,
            "hosting_summary.csv",
            SUMMARY_COLUMNS,
            summary_rows,
            [("pv_scale", "float")],
            ["max_voltage_pu", "min_voltage_pu", "max_line_loading_fraction", "total_loss_kwh", "max_reverse_power_kw"],
            ["voltage_violation_count", "thermal_violation_count"],
            ["critical_bus_id", "critical_line_id", "feasible"],
        ),
        "cleaning_evidence": compare_table(
            root,
            "cleaned_load.csv",
            CLEANED_COLUMNS,
            cleaned_rows,
            [("time_index", "int"), ("bus_id", "text")],
            ["p_kw", "q_kvar"],
            [],
            [],
        ),
        "stress_summary": compare_table(
            root,
            "stress_summary.csv",
            STRESS_COLUMNS,
            stress_rows,
            [("scenario_id", "text"), ("pv_scale", "float")],
            ["max_voltage_pu", "min_voltage_pu", "max_line_loading_fraction", "total_loss_kwh", "max_reverse_power_kw"],
            ["voltage_violation_count", "thermal_violation_count"],
            ["critical_bus_id", "critical_line_id", "feasible"],
        ),
        "voltage_profile": compare_table(
            root,
            "voltage_profile.csv",
            PROFILE_COLUMNS,
            profile_rows,
            [("time_index", "int"), ("pv_scale", "float"), ("bus_id", "text")],
            ["voltage_pu"],
        ),
        "validation_residuals": compare_table(
            root,
            "validation_residuals.csv",
            RESIDUAL_COLUMNS,
            residual_rows,
            [("time_index", "int"), ("bus_id", "text")],
            ["raw_measured_voltage_pu", "corrected_measured_voltage_pu", "modeled_voltage_pu", "residual_pu"],
        ),
        "validation_calibration": compare_table(
            root,
            "validation_calibration.csv",
            CALIBRATION_COLUMNS,
            calibration_rows,
            [("bus_id", "text")],
            ["voltage_gain", "voltage_offset_pu", "raw_mean_voltage_pu", "corrected_mean_voltage_pu", "mean_correction_pu"],
        ),
    }
    if include_sensitivity:
        checks["sensitivity_matrix"] = compare_table(
            root,
            "sensitivity.csv",
            SENSITIVITY_COLUMNS,
            sensitivity_rows,
            [("bus_id", "text")],
            ["dv_dp_pu_per_kw"],
        )
    if include_reruns:
        checks["canonical_rerun"] = canonical_rerun_ok(root, data_dir, expected)
        checks["stricter_voltage_protocol"] = stricter_voltage_ok(root, data_dir)
        checks["load_mutated_rerun"] = load_mutated_rerun_ok(root, data_dir)
        checks["ampacity_mutated_rerun"] = ampacity_mutated_rerun_ok(root, data_dir)
        checks["pv_mutated_rerun"] = pv_mutated_rerun_ok(root, data_dir)
        checks["calibration_mutated_rerun"] = calibration_mutated_rerun_ok(root, data_dir)
        checks["slack_voltage_mutated_rerun"] = slack_voltage_mutated_rerun_ok(root, data_dir)
        checks["topology_mutated_rerun"] = topology_mutated_rerun_ok(root, data_dir)
        checks["stress_scenario_mutated_rerun"] = stress_scenario_mutated_rerun_ok(root, data_dir)
        checks["base_mva_mutated_rerun"] = base_mva_mutated_rerun_ok(root, data_dir)
        checks["combined_mutation_rerun"] = combined_mutation_rerun_ok(root, data_dir)
        checks["scale_grid_mutated_rerun"] = scale_grid_mutated_rerun_ok(root, data_dir)
        checks["impedance_mutated_rerun"] = impedance_mutated_rerun_ok(root, data_dir)
        checks["invalid_input_validation"] = invalid_input_validation_ok(root, data_dir)
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()
    root = Path(args.output)
    data_dir = Path("/home/agent/data")
    try:
        expected = reference_outputs(data_dir)
        checks = all_checks_for_output(root, expected, include_reruns=True, data_dir=data_dir)
    except Exception:
        checks = {name: False for name in WEIGHTS}
    total = sum(WEIGHTS.values())
    awarded = sum(WEIGHTS[name] for name, passed in checks.items() if passed)
    result = {
        "score": round(awarded / total, 4),
        "awarded_weight": awarded,
        "total_weight": total,
        "checks": checks,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
