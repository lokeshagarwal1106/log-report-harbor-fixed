import argparse
import csv
import json
import math
import shutil
import sys
from collections import defaultdict, deque
from pathlib import Path

import numpy as np
import pandas as pd


ANSWER_KEYS = [
    "hosting_capacity_scale",
    "robust_hosting_capacity_scale",
    "binding_constraint",
    "binding_scenario_id",
    "critical_bus_id",
    "critical_line_id",
    "validation_rmse_pu",
    "minimum_loss_scale",
    "reverse_power_onset_scale",
]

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

PROFILE_COLUMNS = [
    "time_index",
    "pv_scale",
    "bus_id",
    "voltage_pu",
]

RESIDUAL_COLUMNS = [
    "time_index",
    "bus_id",
    "raw_measured_voltage_pu",
    "corrected_measured_voltage_pu",
    "modeled_voltage_pu",
    "residual_pu",
]

CALIBRATION_COLUMNS = [
    "bus_id",
    "voltage_gain",
    "voltage_offset_pu",
    "raw_mean_voltage_pu",
    "corrected_mean_voltage_pu",
    "mean_correction_pu",
]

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


def read_json(path):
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
    if len(seen) != len({root} | {row["from_bus"] for row in lines} | {row["to_bus"] for row in lines}):
        raise ValueError("network is disconnected")
    return order, children, parent_line


def interpolate_group(frame, value_columns, index_column="time_index", edge_fill=None, interpolate_limit=2):
    pieces = []
    for bus_id, group in frame.groupby("bus_id", sort=True):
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
                        # Entire column is NaN — fill all as edge
                        group[column] = group[column].fillna(edge_fill)
                    else:
                        # Fill only positions before first_valid or after last_valid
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
    protocol = read_json(data_dir / "analysis_protocol.json")
    required_bus = {"bus_id", "bus_type", "base_kv_ll", "section", "critical_load"}
    required_line = {"line_id", "from_bus", "to_bus", "r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"}
    required_calibration = {"bus_id", "voltage_gain", "voltage_offset_pu"}
    if set(buses.columns) != required_bus or set(lines.columns) != required_line:
        raise ValueError("unexpected network schema")
    if set(calibration.columns) != required_calibration:
        raise ValueError("unexpected calibration schema")
    if buses["bus_id"].duplicated().any() or lines["line_id"].duplicated().any():
        raise ValueError("duplicate network identifiers")
    if calibration["bus_id"].duplicated().any():
        raise ValueError("duplicate calibration identifiers")
    for frame, columns in [
        (lines, ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]),
        (validation, ["voltage_pu"]),
        (calibration, ["voltage_gain", "voltage_offset_pu"]),
    ]:
        for column in columns:
            values = pd.to_numeric(frame[column], errors="coerce")
            if not np.isfinite(values).all():
                raise ValueError("non-finite numerical input")
    if (calibration["voltage_gain"] <= 0).any():
        raise ValueError("invalid calibration gain")
    validation_buses = set(validation["bus_id"])
    if validation_buses != set(calibration["bus_id"]):
        raise ValueError("calibration coverage does not match validation buses")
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
        value = complex(float(row["r_ohm_per_km"]), float(row["x_ohm_per_km"])) * float(row["length_km"]) / z_base
        z[(row["from_bus"], row["to_bus"])] = value
        ampacity[(row["from_bus"], row["to_bus"])] = float(row["ampacity_a"])
        line_ids[(row["from_bus"], row["to_bus"])] = row["line_id"]
        resistance_pu[(row["from_bus"], row["to_bus"])] = float(row["r_ohm_per_km"]) * float(row["length_km"]) / z_base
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
            if not all(np.isfinite(value) for value in list(voltages.values()) + list(line_loading.values()) + list(line_losses.values()) + list(reverse_power.values())):
                raise ValueError("non-finite power-flow result")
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


def analyze(data_dir):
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
    # Sensitivity analysis: dV/dP at hosting scale, peak-voltage time step
    hosting_scale = float(selected["pv_scale"])
    hosting_net = build_net_power(loads, pv, hosting_scale)
    bus_ids = sorted(b for b in buses["bus_id"] if b != "substation")
    peak_time = None
    peak_v = -1.0
    for time_index, by_bus in hosting_net.items():
        voltages = solve_power_flow(lines, by_bus, protocol)[0]
        for bid in bus_ids:
            if float(voltages[bid]) > peak_v:
                peak_v = float(voltages[bid])
                peak_time = time_index
    base_power = hosting_net[peak_time]
    base_voltages = solve_power_flow(lines, base_power, protocol)[0]
    delta_p = float(protocol.get("sensitivity_delta_kw", 0.001))  # read from protocol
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
    return loads, pv, summary_rows, profile_rows, residual_rows, stress_rows, calibration_rows, sensitivity_rows, answer


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def write_report(path, answer, summary_rows, residual_rows):
    selected = next(row for row in summary_rows if abs(row["pv_scale"] - answer["hosting_capacity_scale"]) < 1e-12)
    infeasible = [row for row in summary_rows if row["feasible"] == "false"]
    first_bad = min(infeasible, key=lambda row: row["pv_scale"]) if infeasible else None
    rmse = answer["validation_rmse_pu"]
    report = f"""# Electrical feeder hosting-capacity analysis

This analysis estimates distributed-PV hosting capacity for a radial medium-voltage feeder using the mounted semi-raw engineering measurements. The data were cleaned before analysis: short interior load and PV gaps were interpolated by bus, unresolved PV edge gaps were set to zero available generation, negative load glitches were clipped to zero, and unresolved load gaps were rejected before power-flow interpretation. The network was then solved as a radial AC approximation using complex load flow with line impedances converted from ohms to per unit on the supplied base MVA and 12.47 kV line-to-line base. In a radial feeder, voltage drop or rise accumulates through branch impedance with electrical distance from the substation, so downstream buses can experience larger voltage deviations under distributed generation. Line length scales each branch impedance, and ampacity converts branch-current magnitude into the thermal loading fraction; exceeding the thermal limit indicates conductor-overheating or protection-tripping risk and therefore constrains PV hosting.

The selected hosting capacity is PV scale `{answer['hosting_capacity_scale']}`. At that scale the limiting monitored bus `{answer['critical_bus_id']}` is the selected-scale maximum voltage-stress location, and the limiting line `{answer['critical_line_id']}` is the selected-scale maximum loading location. The next infeasible candidate is `{first_bad['pv_scale'] if first_bad else 'none'}`, so the binding constraint is `{answer['binding_constraint']}`. Because the binding condition is high voltage, the planning implication is voltage-rise mitigation or voltage-control review before treating line ampacity as the first upgrade target. This decision is based on all candidate-scale time steps satisfying the voltage range and thermal loading limits, not on a single snapshot.

The nominal loss-minimizing candidate is PV scale `{answer['minimum_loss_scale']}`, which is an efficiency result rather than the voltage/thermal hosting limit. Reverse real-power flow first appears at PV scale `{answer['reverse_power_onset_scale']}`. That onset marks export toward the substation and can motivate protection-directionality, regulator-control, and operating-practice review even before a voltage or thermal feasibility limit is reached.

The robust hosting capacity across the protocol stress scenarios is PV scale `{answer['robust_hosting_capacity_scale']}`. The first adverse scenario that limits the next larger robust candidate is `{answer['binding_scenario_id']}`. That stress result applies the scenario load multiplier, PV multiplier, slack-voltage offset, and ampacity multiplier before repeating the same full time-series feasibility calculation.

The power-flow summary table records the maximum and minimum voltage, maximum line loading, violation counts, critical bus, and critical line for every candidate PV scale. The voltage-profile table preserves the modeled bus-level time-series evidence behind the selected scale; it is not the held-out meter data. The validation stage applies each field meter's supplied gain and offset before computing residuals between modeled voltages and corrected held-out measurements at the validation PV scale. Raw readings, calibration parameters, corrected voltages, residuals, and RMSE are post-decision validation evidence only; none enters nominal or robust feasibility selection. The validation RMSE is `{rmse}` per unit, which is reported as screening evidence about model agreement, not as a certification threshold or certified interconnection limit.

The conclusion is limited to the mounted radial model, supplied candidate PV scale grid, single-phase equivalent impedance representation, measured load and PV interval, and the specified voltage and thermal limits. It does not prove performance under unmodeled protection behavior, voltage-regulator controls, phase imbalance, contingency switching, or future load shapes outside the supplied data.
"""
    path.write_text(report, encoding="utf-8")


def run(data_dir, output_dir):
    output_dir = Path(output_dir)
    loads, pv, summary_rows, profile_rows, residual_rows, stress_rows, calibration_rows, sensitivity_rows, answer = analyze(data_dir)
    cleaned = loads[["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"]].to_dict(orient="records")
    for row in cleaned:
        row["p_kw"] = float(row["p_kw"])
        row["q_kvar"] = float(row["q_kvar"])
    write_csv(output_dir / "cleaned_load.csv", ["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"], cleaned)
    write_csv(output_dir / "hosting_summary.csv", SUMMARY_COLUMNS, summary_rows)
    stress_rows = sorted(stress_rows, key=lambda row: (row["scenario_id"], float(row["pv_scale"])))
    write_csv(output_dir / "stress_summary.csv", STRESS_COLUMNS, stress_rows)
    calibration_rows = sorted(calibration_rows, key=lambda row: row["bus_id"])
    write_csv(output_dir / "validation_calibration.csv", CALIBRATION_COLUMNS, calibration_rows)
    profile_rows = sorted(profile_rows, key=lambda row: (int(row["time_index"]), float(row["pv_scale"]), row["bus_id"]))
    residual_rows = sorted(residual_rows, key=lambda row: (int(row["time_index"]), row["bus_id"]))
    write_csv(output_dir / "voltage_profile.csv", PROFILE_COLUMNS, profile_rows)
    write_csv(output_dir / "validation_residuals.csv", RESIDUAL_COLUMNS, residual_rows)
    write_csv(output_dir / "sensitivity.csv", ["bus_id", "dv_dp_pu_per_kw"], sensitivity_rows)
    (output_dir / "answer.json").write_text(json.dumps(answer, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_report(output_dir / "report.md", answer, summary_rows, residual_rows)
    code_dir = output_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__), code_dir / "pipeline.py")
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output_dir_positional", nargs="?")
    parser.add_argument("--data-dir", default="/home/agent/data")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    out = Path(args.output_dir or args.output_dir_positional or "/home/agent/results")
    run(args.data_dir, out)


if __name__ == "__main__":
    main()
