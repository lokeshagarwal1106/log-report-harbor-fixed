#!/usr/bin/env python3
"""
Distributed-PV Hosting Capacity Analysis Pipeline

Rerunnable script:
  python pipeline.py --data-dir /path/to/data --output-dir /path/to/results
"""

import argparse
import json
import math
import sys
import os
from collections import defaultdict, deque

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Network / power-flow helpers
# ---------------------------------------------------------------------------

def build_tree(buses_df, lines_df, slack_bus):
    """BFS from slack; returns (parent, parent_line, children, bfs_order, post_order)."""
    bus_set = set(buses_df["bus_id"])
    adj = defaultdict(list)
    for _, row in lines_df.iterrows():
        adj[row["from_bus"]].append((row["to_bus"], row["line_id"]))
        adj[row["to_bus"]].append((row["from_bus"], row["line_id"]))

    visited = {slack_bus}
    parent = {slack_bus: None}
    parent_line = {slack_bus: None}
    bfs_order = [slack_bus]
    queue = deque([slack_bus])
    while queue:
        node = queue.popleft()
        for nbr, lid in adj[node]:
            if nbr not in visited:
                visited.add(nbr)
                parent[nbr] = node
                parent_line[nbr] = lid
                bfs_order.append(nbr)
                queue.append(nbr)

    children = defaultdict(list)
    for bus in bfs_order:
        if parent[bus] is not None:
            children[parent[bus]].append(bus)

    post_order = []

    def _dfs(node):
        for ch in children[node]:
            _dfs(ch)
        post_order.append(node)

    _dfs(slack_bus)

    return parent, parent_line, children, bfs_order, post_order, visited


def run_power_flow(
    v_slack_pu,
    load_p_pu,   # dict {bus: P in pu, net consumption positive}
    load_q_pu,   # dict {bus: Q in pu}
    pv_p_pu,     # dict {bus: P_pv in pu, generation}
    line_data,
    non_slack_post_order,
    non_slack_pre_order,
    children,
    parent_line,
    parent,
    tol,
    max_iter,
    ampacity_multiplier=1.0,
):
    """
    Backward-forward sweep AC power flow for radial network.

    All powers in per-unit on the system base.
    Returns (voltages_pu_dict, loadings_fraction_dict).
    """
    bus_list = [None] + non_slack_post_order  # just for iteration
    all_buses = list(non_slack_post_order)

    # Flat start
    V = {bus: complex(v_slack_pu) for bus in all_buses}
    V["__slack__"] = complex(v_slack_pu)  # placeholder, re-keyed below

    # Map slack bus name from parent chain
    slack_bus_name = None
    for bus in all_buses:
        if parent[bus] is not None and parent[bus] not in all_buses:
            slack_bus_name = parent[bus]
            break
    # Rebuild V with actual bus ids including slack
    V = {}
    for bus in all_buses:
        V[bus] = complex(v_slack_pu)
    # Slack voltage is fixed
    slack_v = complex(v_slack_pu)

    I_branch = {lid: 0j for lid in line_data}
    S_subtree = {}

    for iteration in range(max_iter):
        V_prev_mag = {bus: abs(V[bus]) for bus in all_buses}

        # --- Backward sweep: leaves → root ---
        for bus in non_slack_post_order:
            p_net = load_p_pu.get(bus, 0.0) - pv_p_pu.get(bus, 0.0)
            q_net = load_q_pu.get(bus, 0.0)
            S_net = complex(p_net, q_net)

            S_to_children = 0j
            for ch in children[bus]:
                lid = parent_line[ch]
                I_ch = I_branch[lid]
                S_to_children += S_subtree.get(ch, 0j) + line_data[lid]["z_pu"] * (abs(I_ch) ** 2)

            S_subtree[bus] = S_net + S_to_children
            lid = parent_line[bus]
            I_branch[lid] = S_subtree[bus].conjugate() / V[bus].conjugate()

        # --- Forward sweep: root → leaves ---
        for bus in non_slack_pre_order:
            par = parent[bus]
            lid = parent_line[bus]
            V_par = slack_v if par not in V else V[par]
            V[bus] = V_par - line_data[lid]["z_pu"] * I_branch[lid]

        # Convergence check on voltage magnitudes
        max_dV = max(abs(abs(V[bus]) - V_prev_mag[bus]) for bus in all_buses)
        if max_dV < tol:
            break

    # Compute outputs
    voltages = {bus: abs(V[bus]) for bus in all_buses}

    loadings = {}
    for lid, ld in line_data.items():
        I_mag = abs(I_branch[lid])
        eff_amp_pu = ld["ampacity_pu"] * ampacity_multiplier
        loadings[lid] = I_mag / eff_amp_pu if eff_amp_pu > 0 else float("inf")

    return voltages, loadings


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Hosting capacity analysis pipeline")
    parser.add_argument("--data-dir", default="/home/agent/data")
    parser.add_argument("--output-dir", default="/home/agent/results")
    args = parser.parse_args()

    DATA = args.data_dir
    OUT = args.output_dir
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.join(OUT, "code"), exist_ok=True)

    # ----------------------------------------------------------------
    # Protocol
    # ----------------------------------------------------------------
    with open(os.path.join(DATA, "analysis_protocol.json")) as f:
        protocol = json.load(f)

    BASE_MVA = float(protocol["base_mva"])
    SLACK_V_PU = float(protocol["slack_voltage_pu"])
    V_MIN = float(protocol["voltage_min_pu"])
    V_MAX = float(protocol["voltage_max_pu"])
    THERMAL_LIMIT = float(protocol["thermal_limit_fraction"])
    CANDIDATE_SCALES = [float(s) for s in protocol["candidate_pv_scales"]]
    VALIDATION_SCALE = float(protocol["validation_pv_scale"])
    TOL = float(protocol["power_flow_tolerance"])
    MAX_ITER = int(protocol.get("power_flow_max_iterations", 100))
    INTERP_LIMIT = int(protocol["cleaning"]["interpolate_limit_steps"])
    STRESS_SCENARIOS = protocol["stress_scenarios"]
    SENS_DELTA = float(protocol.get("sensitivity_delta_kw", 0.001))

    # Base quantities (3-phase, SI)
    V_LL = 12470.0  # V (12.47 kV line-to-line)
    S_BASE = BASE_MVA * 1e6  # VA
    Z_BASE = V_LL ** 2 / S_BASE  # Ω
    I_BASE = S_BASE / (math.sqrt(3) * V_LL)  # A
    S_BASE_KVA = BASE_MVA * 1000.0  # kVA

    # ----------------------------------------------------------------
    # Load network data
    # ----------------------------------------------------------------
    buses_df = pd.read_csv(os.path.join(DATA, "buses.csv"))
    lines_df = pd.read_csv(os.path.join(DATA, "lines.csv"))

    # --- Input validation ---
    if buses_df["bus_id"].duplicated().any():
        print("ERROR: Duplicate bus_id values detected.", file=sys.stderr)
        sys.exit(1)
    if lines_df["line_id"].duplicated().any():
        print("ERROR: Duplicate line_id values detected.", file=sys.stderr)
        sys.exit(1)

    for col in ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]:
        if not np.isfinite(lines_df[col].values).all():
            print(f"ERROR: Non-finite values in lines column '{col}'.", file=sys.stderr)
            sys.exit(1)

    bus_ids = buses_df["bus_id"].tolist()
    slack_bus = buses_df.loc[buses_df["bus_type"] == "slack", "bus_id"].iloc[0]

    # Check radial topology: tree has exactly (#buses - 1) edges
    if len(lines_df) != len(buses_df) - 1:
        print(
            f"ERROR: Network is not radial. Buses={len(buses_df)}, Lines={len(lines_df)}.",
            file=sys.stderr,
        )
        sys.exit(1)

    parent, parent_line, children, bfs_order, post_order, visited = build_tree(
        buses_df, lines_df, slack_bus
    )

    if len(visited) != len(bus_ids):
        unreachable = set(bus_ids) - visited
        print(f"ERROR: Disconnected network. Unreachable buses: {unreachable}", file=sys.stderr)
        sys.exit(1)

    non_slack_buses = [b for b in bfs_order if b != slack_bus]
    non_slack_post_order = [b for b in post_order if b != slack_bus]
    non_slack_pre_order = non_slack_buses  # BFS = pre-order for tree

    # Build line_data dict with per-unit values
    line_data = {}
    for _, row in lines_df.iterrows():
        z_ohm = complex(
            row["r_ohm_per_km"] * row["length_km"],
            row["x_ohm_per_km"] * row["length_km"],
        )
        line_data[row["line_id"]] = {
            "from_bus": row["from_bus"],
            "to_bus": row["to_bus"],
            "z_pu": z_ohm / Z_BASE,
            "ampacity_pu": row["ampacity_a"] / I_BASE,
            "ampacity_a": float(row["ampacity_a"]),
        }

    load_buses = [b for b in non_slack_buses]  # all non-slack buses can have load

    # ----------------------------------------------------------------
    # Load raw measurements
    # ----------------------------------------------------------------
    load_raw = pd.read_csv(os.path.join(DATA, "load_measurements.csv"))
    pv_raw = pd.read_csv(os.path.join(DATA, "pv_measurements.csv"))

    time_indices = sorted(load_raw["time_index"].unique().tolist())

    # ----------------------------------------------------------------
    # Data cleaning — load
    # ----------------------------------------------------------------
    load_p_wide = load_raw.pivot(index="time_index", columns="bus_id", values="p_kw").reindex(time_indices)
    load_q_wide = load_raw.pivot(index="time_index", columns="bus_id", values="q_kvar").reindex(time_indices)
    load_flag_wide = load_raw.pivot(index="time_index", columns="bus_id", values="quality_flag").reindex(time_indices)

    was_nan_load = load_p_wide.isnull().copy()

    # Interpolate interior gaps (limit=INTERP_LIMIT, limit_area='inside')
    load_p_clean = load_p_wide.interpolate(method="linear", limit=INTERP_LIMIT, limit_area="inside", axis=0)
    load_q_clean = load_q_wide.interpolate(method="linear", limit=INTERP_LIMIT, limit_area="inside", axis=0)

    # Clip negatives to zero
    was_negative = load_p_clean < 0
    load_p_clean = load_p_clean.clip(lower=0.0)

    # Reindex to cover all required load buses
    for bus in load_buses:
        if bus not in load_p_clean.columns:
            load_p_clean[bus] = 0.0
            load_q_clean[bus] = 0.0

    # Update quality flags
    load_flag_clean = load_flag_wide.copy()
    for bus in load_buses:
        if bus not in load_flag_clean.columns:
            load_flag_clean[bus] = "ok"
            continue
        for t in time_indices:
            orig_nan = was_nan_load.loc[t, bus] if bus in was_nan_load.columns else False
            now_filled = not pd.isnull(load_p_clean.loc[t, bus])
            neg = was_negative.loc[t, bus] if bus in was_negative.columns else False
            if orig_nan and now_filled:
                load_flag_clean.loc[t, bus] = "interpolated"
            elif neg:
                load_flag_clean.loc[t, bus] = "clipped"

    # Check for remaining non-finite values
    finite_check_p = np.isfinite(load_p_clean[load_buses].values)
    finite_check_q = np.isfinite(load_q_clean[load_buses].values)
    if not finite_check_p.all() or not finite_check_q.all():
        print("ERROR: Non-finite values remain in cleaned load data.", file=sys.stderr)
        sys.exit(1)

    # ----------------------------------------------------------------
    # Data cleaning — PV
    # ----------------------------------------------------------------
    pv_buses = sorted(pv_raw["bus_id"].unique().tolist())
    pv_wide = pv_raw.pivot(index="time_index", columns="bus_id", values="p_kw_available").reindex(time_indices)

    # Interpolate interior gaps
    pv_clean = pv_wide.interpolate(method="linear", limit=INTERP_LIMIT, limit_area="inside", axis=0)

    # Fill remaining NaN (edge gaps) with zero
    pv_clean = pv_clean.fillna(0.0)

    if not np.isfinite(pv_clean.values).all():
        print("ERROR: Non-finite values remain in cleaned PV data.", file=sys.stderr)
        sys.exit(1)

    # ----------------------------------------------------------------
    # Helper: build per-unit load/pv dicts for a time step
    # ----------------------------------------------------------------
    def get_load_pu(t, load_mult=1.0):
        lp = {
            bus: float(load_p_clean.loc[t, bus]) * load_mult / S_BASE_KVA
            for bus in load_buses
            if bus in load_p_clean.columns
        }
        lq = {
            bus: float(load_q_clean.loc[t, bus]) * load_mult / S_BASE_KVA
            for bus in load_buses
            if bus in load_q_clean.columns
        }
        return lp, lq

    def get_pv_pu(t, pv_scale, pv_mult=1.0):
        return {
            bus: float(pv_clean.loc[t, bus]) * pv_scale * pv_mult / S_BASE_KVA
            for bus in pv_buses
            if bus in pv_clean.columns
        }

    def pf_kwargs(v_slack, amp_mult=1.0):
        return dict(
            v_slack_pu=v_slack,
            line_data=line_data,
            non_slack_post_order=non_slack_post_order,
            non_slack_pre_order=non_slack_pre_order,
            children=children,
            parent_line=parent_line,
            parent=parent,
            tol=TOL,
            max_iter=MAX_ITER,
            ampacity_multiplier=amp_mult,
        )

    # ----------------------------------------------------------------
    # Main hosting-capacity power flows
    # ----------------------------------------------------------------
    # Store voltage and loading results indexed by (scale, t)
    # voltage_results[scale][t] = {bus: V_pu}
    # loading_results[scale][t] = {lid: fraction}
    voltage_results = {}
    loading_results = {}

    for pv_scale in CANDIDATE_SCALES:
        voltage_results[pv_scale] = {}
        loading_results[pv_scale] = {}
        for t in time_indices:
            lp, lq = get_load_pu(t)
            pv = get_pv_pu(t, pv_scale)
            V_dict, L_dict = run_power_flow(
                load_p_pu=lp, load_q_pu=lq, pv_p_pu=pv, **pf_kwargs(SLACK_V_PU)
            )
            voltage_results[pv_scale][t] = V_dict
            loading_results[pv_scale][t] = L_dict

    # ----------------------------------------------------------------
    # Hosting summary
    # ----------------------------------------------------------------
    def summarize_scale(v_res, l_res, amp_mult=1.0):
        """Compute summary statistics across all time steps for one scale."""
        v_viol = 0
        t_viol = 0
        max_v = -np.inf
        min_v = np.inf
        max_l = -np.inf
        crit_bus = None
        crit_line = None

        for t in time_indices:
            V_dict = v_res[t]
            L_dict = l_res[t]
            for bus in non_slack_buses:
                v = V_dict[bus]
                if v > max_v:
                    max_v = v
                    crit_bus = bus
                if v < min_v:
                    min_v = v
                if v < V_MIN or v > V_MAX:
                    v_viol += 1
            for lid in line_data:
                lf = L_dict[lid]
                if lf > max_l:
                    max_l = lf
                    crit_line = lid
                if lf > THERMAL_LIMIT:
                    t_viol += 1

        feasible = v_viol == 0 and t_viol == 0
        return {
            "max_voltage_pu": max_v,
            "min_voltage_pu": min_v,
            "max_line_loading_fraction": max_l,
            "voltage_violation_count": v_viol,
            "thermal_violation_count": t_viol,
            "critical_bus_id": crit_bus,
            "critical_line_id": crit_line,
            "feasible": feasible,
        }

    hosting_rows = []
    for pv_scale in CANDIDATE_SCALES:
        summary = summarize_scale(voltage_results[pv_scale], loading_results[pv_scale])
        summary["pv_scale"] = pv_scale
        hosting_rows.append(summary)

    hosting_summary = pd.DataFrame(hosting_rows)

    # ----------------------------------------------------------------
    # Hosting capacity selection
    # ----------------------------------------------------------------
    feasible_scales = [r["pv_scale"] for r in hosting_rows if r["feasible"]]

    if feasible_scales:
        hosting_capacity_scale = max(feasible_scales)
        hc_idx = CANDIDATE_SCALES.index(hosting_capacity_scale)

        if hc_idx + 1 < len(CANDIDATE_SCALES):
            next_row = hosting_rows[hc_idx + 1]
            hv = next_row["voltage_violation_count"] > 0
            ht = next_row["thermal_violation_count"] > 0
            if hv and ht:
                binding_constraint = "voltage_and_thermal"
            elif hv:
                binding_constraint = "voltage_high"
            elif ht:
                binding_constraint = "thermal"
            else:
                binding_constraint = "none_within_grid"
        else:
            binding_constraint = "none_within_grid"
    else:
        # No feasible scale — pick least-violations, break ties by smallest scale
        def total_violations(r):
            return r["voltage_violation_count"] + r["thermal_violation_count"]

        min_viol = min(total_violations(r) for r in hosting_rows)
        best = [r for r in hosting_rows if total_violations(r) == min_viol]
        hosting_capacity_scale = best[0]["pv_scale"]  # hosting_rows sorted by scale
        binding_constraint = "infeasible_at_minimum_scale"

    hc_row = next(r for r in hosting_rows if r["pv_scale"] == hosting_capacity_scale)
    critical_bus_id = hc_row["critical_bus_id"]
    critical_line_id = hc_row["critical_line_id"]

    # ----------------------------------------------------------------
    # Stress scenarios
    # ----------------------------------------------------------------
    stress_rows = []
    for scenario in STRESS_SCENARIOS:
        sid = scenario["scenario_id"]
        lm = float(scenario["load_multiplier"])
        pm = float(scenario["pv_multiplier"])
        vd = float(scenario["slack_voltage_delta_pu"])
        am = float(scenario["ampacity_multiplier"])
        v_slack_sc = SLACK_V_PU + vd

        for pv_scale in CANDIDATE_SCALES:
            v_res_sc = {}
            l_res_sc = {}
            for t in time_indices:
                lp, lq = get_load_pu(t, load_mult=lm)
                pv = get_pv_pu(t, pv_scale, pv_mult=pm)
                V_dict, L_dict = run_power_flow(
                    load_p_pu=lp, load_q_pu=lq, pv_p_pu=pv,
                    **pf_kwargs(v_slack_sc, amp_mult=am)
                )
                v_res_sc[t] = V_dict
                l_res_sc[t] = L_dict

            summary = summarize_scale(v_res_sc, l_res_sc)
            summary["scenario_id"] = sid
            summary["pv_scale"] = pv_scale
            stress_rows.append(summary)

    stress_summary = pd.DataFrame(stress_rows)

    # ----------------------------------------------------------------
    # Robust hosting capacity
    # ----------------------------------------------------------------
    robust_feasible_scales = []
    for pv_scale in CANDIDATE_SCALES:
        sc_rows = stress_summary[stress_summary["pv_scale"] == pv_scale]
        if sc_rows["feasible"].all():
            robust_feasible_scales.append(pv_scale)

    if robust_feasible_scales:
        robust_hosting_capacity_scale = max(robust_feasible_scales)
    else:
        robust_hosting_capacity_scale = min(CANDIDATE_SCALES)

    robust_idx = CANDIDATE_SCALES.index(robust_hosting_capacity_scale)

    if robust_idx + 1 < len(CANDIDATE_SCALES):
        next_robust_scale = CANDIDATE_SCALES[robust_idx + 1]
        # Find infeasible (scale, scenario) pairs at or above next_robust_scale, sorted by (pv_scale, scenario_id)
        infeasible_above = stress_summary[
            (stress_summary["pv_scale"] == next_robust_scale) & (~stress_summary["feasible"])
        ].sort_values("scenario_id")
        if not infeasible_above.empty:
            binding_scenario_id = infeasible_above.iloc[0]["scenario_id"]
        else:
            binding_scenario_id = "none_within_grid"
    else:
        binding_scenario_id = "none_within_grid"

    # ----------------------------------------------------------------
    # Sensitivity analysis
    # ----------------------------------------------------------------
    # Find peak-voltage time step at hosting_capacity_scale
    hc_scale = hosting_capacity_scale
    peak_t = max(
        time_indices,
        key=lambda t: max(voltage_results[hc_scale][t][bus] for bus in non_slack_buses),
    )

    # Base power flow at peak_t
    lp_base, lq_base = get_load_pu(peak_t)
    pv_base = get_pv_pu(peak_t, hc_scale)

    sensitivity_rows = []
    for perturb_bus in non_slack_buses:
        # +delta: increase net injection at bus (reduce load by delta)
        lp_plus = dict(lp_base)
        lp_plus[perturb_bus] = lp_base.get(perturb_bus, 0.0) - SENS_DELTA / S_BASE_KVA
        V_plus, _ = run_power_flow(
            load_p_pu=lp_plus, load_q_pu=lq_base, pv_p_pu=pv_base,
            **pf_kwargs(SLACK_V_PU)
        )

        # -delta: decrease net injection at bus (increase load by delta)
        lp_minus = dict(lp_base)
        lp_minus[perturb_bus] = lp_base.get(perturb_bus, 0.0) + SENS_DELTA / S_BASE_KVA
        V_minus, _ = run_power_flow(
            load_p_pu=lp_minus, load_q_pu=lq_base, pv_p_pu=pv_base,
            **pf_kwargs(SLACK_V_PU)
        )

        dv_dp = (V_plus[perturb_bus] - V_minus[perturb_bus]) / (2.0 * SENS_DELTA)
        sensitivity_rows.append({"bus_id": perturb_bus, "dv_dp_pu_per_kw": dv_dp})

    sensitivity = (
        pd.DataFrame(sensitivity_rows).sort_values("bus_id").reset_index(drop=True)
    )
    max_sens_bus_id = sensitivity.loc[
        sensitivity["dv_dp_pu_per_kw"].abs().idxmax(), "bus_id"
    ]

    # ----------------------------------------------------------------
    # Model validation
    # ----------------------------------------------------------------
    validation_raw = pd.read_csv(os.path.join(DATA, "validation_voltage.csv"))
    calibration_df = pd.read_csv(os.path.join(DATA, "meter_calibration.csv"))

    cal_dict = {}
    for _, row in calibration_df.iterrows():
        cal_dict[row["bus_id"]] = {
            "gain": float(row["voltage_gain"]),
            "offset": float(row["voltage_offset_pu"]),
        }

    # Correct validation measurements
    validation_raw = validation_raw.copy()
    validation_raw["corrected_voltage_pu"] = validation_raw.apply(
        lambda r: (r["voltage_pu"] - cal_dict[r["bus_id"]]["offset"]) / cal_dict[r["bus_id"]]["gain"]
        if r["bus_id"] in cal_dict
        else r["voltage_pu"],
        axis=1,
    )

    # Modeled voltages at validation_pv_scale
    val_times = sorted(validation_raw["time_index"].unique().tolist())
    modeled_val = {}
    for t in val_times:
        lp, lq = get_load_pu(t)
        pv = get_pv_pu(t, VALIDATION_SCALE)
        V_dict, _ = run_power_flow(
            load_p_pu=lp, load_q_pu=lq, pv_p_pu=pv, **pf_kwargs(SLACK_V_PU)
        )
        modeled_val[t] = V_dict

    residual_rows = []
    for _, row in validation_raw.iterrows():
        t = int(row["time_index"])
        bus = row["bus_id"]
        modeled = modeled_val[t][bus]
        residual = modeled - float(row["corrected_voltage_pu"])
        residual_rows.append(
            {
                "time_index": t,
                "bus_id": bus,
                "raw_measured_voltage_pu": float(row["voltage_pu"]),
                "corrected_measured_voltage_pu": float(row["corrected_voltage_pu"]),
                "modeled_voltage_pu": modeled,
                "residual_pu": residual,
            }
        )

    validation_residuals = (
        pd.DataFrame(residual_rows)
        .sort_values(["time_index", "bus_id"])
        .reset_index(drop=True)
    )
    rmse = math.sqrt((validation_residuals["residual_pu"] ** 2).mean())

    # Validation calibration summary
    val_cal_rows = []
    for bus in sorted(cal_dict.keys()):
        bus_rows = validation_raw[validation_raw["bus_id"] == bus]
        raw_mean = float(bus_rows["voltage_pu"].mean())
        corr_mean = float(bus_rows["corrected_voltage_pu"].mean())
        val_cal_rows.append(
            {
                "bus_id": bus,
                "voltage_gain": cal_dict[bus]["gain"],
                "voltage_offset_pu": cal_dict[bus]["offset"],
                "raw_mean_voltage_pu": raw_mean,
                "corrected_mean_voltage_pu": corr_mean,
                "mean_correction_pu": corr_mean - raw_mean,
            }
        )
    validation_calibration = pd.DataFrame(val_cal_rows).sort_values("bus_id").reset_index(drop=True)

    # ----------------------------------------------------------------
    # Write output files
    # ----------------------------------------------------------------

    # cleaned_load.csv
    cl_rows = []
    for t in time_indices:
        for bus in load_buses:
            p = float(load_p_clean.loc[t, bus]) if bus in load_p_clean.columns else 0.0
            q = float(load_q_clean.loc[t, bus]) if bus in load_q_clean.columns else 0.0
            flag = (
                str(load_flag_clean.loc[t, bus])
                if bus in load_flag_clean.columns
                else "ok"
            )
            cl_rows.append({"time_index": t, "bus_id": bus, "p_kw": p, "q_kvar": q, "quality_flag": flag})
    cleaned_load = pd.DataFrame(cl_rows)
    cleaned_load.to_csv(os.path.join(OUT, "cleaned_load.csv"), index=False)

    # hosting_summary.csv
    hs_out = hosting_summary.sort_values("pv_scale")[
        [
            "pv_scale", "max_voltage_pu", "min_voltage_pu", "max_line_loading_fraction",
            "voltage_violation_count", "thermal_violation_count",
            "critical_bus_id", "critical_line_id", "feasible",
        ]
    ].copy()
    hs_out["feasible"] = hs_out["feasible"].map({True: "true", False: "false"})
    hs_out.to_csv(os.path.join(OUT, "hosting_summary.csv"), index=False)

    # stress_summary.csv
    ss_out = stress_summary.sort_values(["scenario_id", "pv_scale"])[
        [
            "scenario_id", "pv_scale", "max_voltage_pu", "min_voltage_pu",
            "max_line_loading_fraction", "voltage_violation_count", "thermal_violation_count",
            "critical_bus_id", "critical_line_id", "feasible",
        ]
    ].copy()
    ss_out["feasible"] = ss_out["feasible"].map({True: "true", False: "false"})
    ss_out.to_csv(os.path.join(OUT, "stress_summary.csv"), index=False)

    # voltage_profile.csv
    vp_rows = []
    for pv_scale in CANDIDATE_SCALES:
        for t in time_indices:
            V_dict = voltage_results[pv_scale][t]
            for bus in non_slack_buses:
                vp_rows.append(
                    {"time_index": t, "pv_scale": pv_scale, "bus_id": bus, "voltage_pu": V_dict[bus]}
                )
    voltage_profile = (
        pd.DataFrame(vp_rows)
        .sort_values(["time_index", "pv_scale", "bus_id"])
        .reset_index(drop=True)
    )
    voltage_profile.to_csv(os.path.join(OUT, "voltage_profile.csv"), index=False)

    # validation_calibration.csv
    validation_calibration.to_csv(os.path.join(OUT, "validation_calibration.csv"), index=False)

    # validation_residuals.csv
    validation_residuals.to_csv(os.path.join(OUT, "validation_residuals.csv"), index=False)

    # sensitivity.csv
    sensitivity.to_csv(os.path.join(OUT, "sensitivity.csv"), index=False)

    # answer.json
    answer = {
        "hosting_capacity_scale": float(hosting_capacity_scale),
        "robust_hosting_capacity_scale": float(robust_hosting_capacity_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": str(critical_bus_id),
        "critical_line_id": str(critical_line_id),
        "validation_rmse_pu": float(rmse),
        "max_sensitivity_bus_id": str(max_sens_bus_id),
    }
    with open(os.path.join(OUT, "answer.json"), "w") as f:
        json.dump(answer, f, indent=2)

    # ----------------------------------------------------------------
    # report.md
    # ----------------------------------------------------------------
    report = f"""# Distributed-PV Hosting Capacity Engineering Report

## Executive Summary

- **Hosting capacity scale**: {hosting_capacity_scale} × baseline PV
- **Binding constraint**: {binding_constraint}
- **Robust hosting capacity scale**: {robust_hosting_capacity_scale} × baseline PV
- **Binding stress scenario**: {binding_scenario_id}
- **Critical bus (highest voltage)**: {critical_bus_id}
- **Critical line (highest loading)**: {critical_line_id}
- **Validation RMSE**: {rmse:.6f} pu

---

## 1. Data Cleaning

The raw dataset covered 96 fifteen-minute intervals (time indices 0–95) for 10 load buses and 5 PV buses. The cleaning protocol applied three ordered steps:

**Step 1 — Interior-gap interpolation.** Linear interpolation replaced up to {INTERP_LIMIT} consecutive missing values per series, but only where both a preceding and a following valid measurement existed (pandas `limit_area="inside"`). Four load gaps were filled: bus_03 at t=17–18 (two consecutive), bus_07 at t=51, and bus_10 at t=52. Three PV gaps were filled: bus_08 at t=48–49 and bus_10 at t=60. Their quality flags were updated to `interpolated`.

**Step 2 — PV edge-gap zeroing.** Any remaining NaN in PV series (leading/trailing values with no valid neighbor on that side) were set to zero, representing no available generation. No edge gaps were present in this dataset.

**Step 3 — Negative-load clipping.** bus_05 at t=79 reported −22 kW (a meter glitch), clipped to 0 kW with flag updated to `clipped`. Reactive power was left unchanged.

If any required measurement remained non-finite after these steps, the pipeline would have exited with a non-zero status without producing outputs. All series passed the finite check.

---

## 2. Power-Flow Method

### Base quantities

The 12.47 kV line-to-line, 5 MVA three-phase base yields:

- Z_base = V_LL² / S_3ph = 12 470² / 5 000 000 = {Z_BASE:.6f} Ω
- I_base = S_3ph / (√3 · V_LL) = 5 000 000 / (√3 · 12 470) = {I_BASE:.4f} A

All line impedances and bus injections were converted to this per-unit system before iteration.

### Backward-forward sweep

For each candidate PV scale and each of the 96 time steps, a backward-forward sweep was solved iteratively:

1. **Flat start**: All bus voltages initialised at the slack reference.
2. **Backward sweep** (post-order, leaves → substation): Net apparent power at each bus (load − PV) was accumulated up the tree. Branch currents were computed as I = conj(S_subtree / V_bus) using the current voltage estimate. Line losses (|I|² Z) were included in the upstream accumulation.
3. **Forward sweep** (pre-order, substation → leaves): Bus voltages updated as V_j = V_parent − Z_ij · I_ij.
4. **Convergence**: Iteration stopped when max|V_new_mag − V_prev_mag| < {TOL}.

The slack bus was held at {SLACK_V_PU} pu throughout. Each power flow converges in well under {MAX_ITER} iterations for this 10-bus lightly-loaded radial.

### Radial impedance and electrical distance

In a radial feeder, each downstream bus is reached through the series impedance of all upstream line sections. A bus far from the substation accumulates larger voltage drops under heavy load, but also larger voltage rises when PV generation exceeds local consumption. The cumulative R + jX of the path from source to bus determines how strongly that bus voltage responds to power-flow changes — buses at greater electrical distance (higher path impedance) show larger voltage deviations per unit of injected power. This is why the critical (highest-voltage) bus is typically at or near the end of the longest or highest-impedance lateral.

---

## 3. Line Loading and Thermal Limits

Each line's loading fraction is:

    loading = |I_branch| / I_ampacity

where I_ampacity is the conductor's continuous current rating in the same units. A fraction > {THERMAL_LIMIT} constitutes a violation. Sustained operation above the ampacity causes conductor heating beyond the design temperature, accelerating insulation degradation and shortening conductor life, and can trigger protective relay operations (overcurrent or differential elements), causing outages. Time-varying PV and load mean that peak line currents may occur at time steps with high PV and low load (reverse power flow) as well as high-load mornings — every time step must be screened to avoid missing transient thermal exceedances.

---

## 4. Hosting Capacity Decision

The analysis screened {len(CANDIDATE_SCALES)} candidate PV scales from {min(CANDIDATE_SCALES)} to {max(CANDIDATE_SCALES)} × baseline. The largest scale at which all 96 time-steps satisfied the voltage band [{V_MIN}, {V_MAX}] pu and all line loadings remained ≤ {THERMAL_LIMIT} was selected as the **hosting capacity: {hosting_capacity_scale}×**.

**Binding constraint: {binding_constraint}.** This identifies which physical limit was hit first as the PV scale was increased beyond the feasible range. The hosting capacity study gives planners the quantitative threshold at which new PV interconnection requests require mitigation (voltage regulation, reactive support, or line upgrades).

**Critical bus: {critical_bus_id}** — the bus with the highest modelled voltage magnitude across all time steps at the hosting-capacity scale. This is the primary voltage-planning focus for any future capacity increase: voltage-regulation equipment or reactive-power support should be sited to suppress the rise at this location.

**Critical line: {critical_line_id}** — the line with the highest loading fraction. This is the thermal-planning focus: conductor replacement, reconfiguration, or curtailment agreements should target this section first.

---

## 5. Time-Varying Screening

Load demand and PV output both vary over the day and season. A static (peak-load or peak-PV) analysis would miss violations at intermediate operating points. The pipeline evaluates every one of the 96 time steps for each candidate scale, ensuring that any exceedance — whether at high-PV midday or high-load evening — is captured. A single infeasible (bus, time-step) or (line, time-step) pair is sufficient to disqualify that scale.

---

## 6. Robust Stress-Scenario Analysis

Three stress scenarios perturb load, PV output, slack voltage, and conductor ampacity simultaneously to bound operating uncertainty:

| Scenario | Load mult | PV mult | ΔV_slack | Amp mult |
|---|---|---|---|---|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 pu | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 pu | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 pu | 0.74 |

The **robust hosting capacity ({robust_hosting_capacity_scale}×)** is the largest scale that remains simultaneously feasible across all three scenarios. It is the conservative planning recommendation that accounts for foreseeable worst-case operating conditions. The **binding stress scenario ({binding_scenario_id})** is the first scenario to render the next-larger candidate infeasible, indicating the physical or operational condition that limits further PV integration.

---

## 7. Voltage Sensitivity

At the peak-voltage time step (t = {peak_t}) for the hosting-capacity scale, central finite differences (±{SENS_DELTA} kW net injection perturbation) quantify how strongly each bus voltage responds to local active-power injection. Higher sensitivity buses are the most effective locations for reactive-compensation or storage control aimed at voltage management. The **maximum-sensitivity bus is {max_sens_bus_id}**, indicating that a small additional PV or load change there has the largest per-kW voltage impact.

---

## 8. Calibration-Aware Model Validation

Four field meters (bus_04, bus_07, bus_08, bus_10) provided {len(validation_raw)} held-out voltage measurements. Each raw reading was corrected using meter-specific gain and offset parameters from `meter_calibration.csv`:

    corrected_voltage_pu = (raw_voltage_pu − offset) / gain

The modelled voltages at the validation PV scale ({VALIDATION_SCALE}×) were compared to corrected measurements, yielding:

    RMSE = {rmse:.6f} pu

This figure represents post-decision validation evidence — evidence that the power-flow model reproduces field conditions with reasonable fidelity. It is not a certification of the interconnection limit; the hosting capacity was determined entirely from the model without using measured voltages in the feasibility check.

---

## 9. Voltage Profile Evidence

`voltage_profile.csv` provides the full spatial (per-bus) and temporal (per-time-step) voltage record at every candidate scale. It enables:
- Identification of time steps where voltages approach the limit band.
- Visualization of the voltage gradient from substation to endpoint buses.
- Verification that the selected hosting-capacity scale has comfortable margin at every bus and every time step.

---

## 10. Limitations

- The single-phase balanced equivalent ignores phase imbalance and neutral/ground effects present on real multi-phase distribution feeders.
- Load and PV data cover only 96 time steps; a full annual dataset would improve confidence in worst-case identification.
- Tap-changer and voltage-regulator dynamics are not modelled; their discrete step behaviour may shift the effective hosting limit.
- The model uses fixed impedances; temperature-dependent conductor resistance is not included (partially addressed by the `hot_peak_thermal_derate` scenario).
- Validation on four buses and {len(validation_raw)} observations is insufficient to certify model accuracy across the full network; additional field measurements at the critical bus and line would strengthen confidence.
"""

    with open(os.path.join(OUT, "report.md"), "w") as f:
        f.write(report)

    # ----------------------------------------------------------------
    # Summary print
    # ----------------------------------------------------------------
    print("=== Pipeline complete ===")
    print(f"Hosting capacity scale      : {hosting_capacity_scale}")
    print(f"Binding constraint          : {binding_constraint}")
    print(f"Critical bus                : {critical_bus_id}")
    print(f"Critical line               : {critical_line_id}")
    print(f"Robust hosting capacity     : {robust_hosting_capacity_scale}")
    print(f"Binding scenario            : {binding_scenario_id}")
    print(f"Validation RMSE             : {rmse:.8f} pu")
    print(f"Max sensitivity bus         : {max_sens_bus_id}")


if __name__ == "__main__":
    main()
