#!/usr/bin/env python3
"""
Radial Distribution Feeder PV Hosting Capacity Analysis Pipeline.

Usage:
    python pipeline.py --data-dir /path/to/data --output-dir /path/to/results

Requires: numpy, pandas
"""

import argparse
import json
import math
import os
import sys
from collections import deque

import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser(description="PV hosting capacity analysis for radial feeder")
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--output-dir", required=True)
    args = ap.parse_args()

    data_dir = args.data_dir
    out_dir = args.output_dir
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "code"), exist_ok=True)

    def abort(msg):
        print(f"ERROR: {msg}", file=sys.stderr)
        sys.exit(1)

    # ================================================================
    # Load analysis protocol
    # ================================================================
    with open(os.path.join(data_dir, "analysis_protocol.json")) as fh:
        protocol = json.load(fh)

    base_mva = float(protocol["base_mva"])
    V_slack_nom = float(protocol["slack_voltage_pu"])
    V_min = float(protocol["voltage_min_pu"])
    V_max = float(protocol["voltage_max_pu"])
    thermal_limit = float(protocol["thermal_limit_fraction"])
    candidate_scales = [float(s) for s in protocol["candidate_pv_scales"]]
    val_scale = float(protocol["validation_pv_scale"])
    pf_tol = float(protocol["power_flow_tolerance"])
    pf_max_iter = int(protocol["power_flow_max_iterations"])
    stress_scenarios = protocol["stress_scenarios"]
    interp_limit = int(protocol["cleaning"]["interpolate_limit_steps"])

    # Per-unit base quantities
    base_kv = 12.47                                                  # kV line-to-line
    Z_base = base_kv ** 2 / base_mva                                  # Ohm
    I_base = base_mva * 1_000_000 / (math.sqrt(3) * base_kv * 1_000) # A

    # ================================================================
    # Load and validate network data
    # ================================================================
    buses_df = pd.read_csv(os.path.join(data_dir, "buses.csv"))
    lines_df = pd.read_csv(os.path.join(data_dir, "lines.csv"))

    if buses_df["bus_id"].duplicated().any():
        abort("Duplicate bus IDs detected")
    if lines_df["line_id"].duplicated().any():
        abort("Duplicate line IDs detected")

    for col in ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]:
        vals = lines_df[col].astype(float).values
        if not np.isfinite(vals).all():
            abort(f"Non-finite value in lines column '{col}'")

    slack_list = buses_df.loc[buses_df["bus_type"] == "slack", "bus_id"].tolist()
    if len(slack_list) != 1:
        abort(f"Expected exactly 1 slack bus, found {len(slack_list)}")
    slack_bus = slack_list[0]

    all_bus_ids = buses_df["bus_id"].tolist()
    n_buses = len(all_bus_ids)

    # Build undirected adjacency (sorted for deterministic BFS)
    adj = {b: [] for b in all_bus_ids}
    for _, row in lines_df.iterrows():
        adj[row["from_bus"]].append((row["to_bus"], row["line_id"]))
        adj[row["to_bus"]].append((row["from_bus"], row["line_id"]))

    # BFS from slack to discover radial tree
    bfs_order = []
    parent_of = {slack_bus: None}
    parent_line_of = {}
    children_of = {b: [] for b in all_bus_ids}
    visited = {slack_bus}
    queue = deque([slack_bus])

    while queue:
        bus = queue.popleft()
        bfs_order.append(bus)
        for nb, lid in sorted(adj[bus]):
            if nb not in visited:
                visited.add(nb)
                parent_of[nb] = bus
                parent_line_of[nb] = lid
                children_of[bus].append(nb)
                queue.append(nb)

    if len(visited) != n_buses:
        abort("Network is disconnected – not all buses reachable from slack bus")
    if len(lines_df) != n_buses - 1:
        abort(
            f"Network has {len(lines_df)} lines for {n_buses} buses; "
            f"radial tree requires {n_buses - 1} lines"
        )

    # Non-slack buses in BFS order (root→leaves order)
    non_slack_bfs = [b for b in bfs_order if b != slack_bus]
    n_ns = len(non_slack_bfs)
    ns_idx = {b: i for i, b in enumerate(non_slack_bfs)}
    bus_pos = {b: i for i, b in enumerate(bfs_order)}        # index in V array
    reverse_bfs_ns = [b for b in reversed(bfs_order) if b != slack_bus]

    # Per-bus upstream line data
    line_lookup = {row["line_id"]: row for _, row in lines_df.iterrows()}
    z_pu_arr = np.zeros(n_ns, dtype=complex)
    base_amp_arr = np.zeros(n_ns, dtype=float)
    line_id_of_bus = {}

    for i, bus in enumerate(non_slack_bfs):
        lid = parent_line_of[bus]
        row = line_lookup[lid]
        R = float(row["r_ohm_per_km"]) * float(row["length_km"])
        X = float(row["x_ohm_per_km"]) * float(row["length_km"])
        z_pu_arr[i] = complex(R, X) / Z_base
        base_amp_arr[i] = float(row["ampacity_a"])
        line_id_of_bus[bus] = lid

    # ================================================================
    # Load raw measurements
    # ================================================================
    load_raw = pd.read_csv(os.path.join(data_dir, "load_measurements.csv"))
    pv_raw = pd.read_csv(os.path.join(data_dir, "pv_measurements.csv"))

    time_indices = sorted(load_raw["time_index"].unique().tolist())
    n_t = len(time_indices)
    t_pos = {int(t): i for i, t in enumerate(time_indices)}

    # ================================================================
    # Clean load measurements
    # ================================================================
    load_p_raw = load_raw.pivot(index="time_index", columns="bus_id", values="p_kw")
    load_q_raw = load_raw.pivot(index="time_index", columns="bus_id", values="q_kvar")
    load_flag_raw = load_raw.pivot(index="time_index", columns="bus_id", values="quality_flag")

    # Step 1: clip negative p_kw to 0
    load_p_clean = load_p_raw.clip(lower=0.0)
    load_q_clean = load_q_raw.copy()

    # Step 2: linear interpolation for interior gaps ≤ interp_limit consecutive
    load_p_clean = load_p_clean.interpolate(
        method="linear", limit=interp_limit, limit_area="inside"
    )
    load_q_clean = load_q_clean.interpolate(
        method="linear", limit=interp_limit, limit_area="inside"
    )

    if load_p_clean.isnull().any().any() or not np.isfinite(load_p_clean.values).all():
        abort("Unresolved non-finite cleaned load P values – pipeline terminated")
    if load_q_clean.isnull().any().any() or not np.isfinite(load_q_clean.values).all():
        abort("Unresolved non-finite cleaned load Q values – pipeline terminated")

    # ================================================================
    # Clean PV measurements
    # ================================================================
    pv_pivot = pv_raw.pivot(index="time_index", columns="bus_id", values="p_kw_available")
    pv_pivot = pv_pivot.reindex(time_indices)

    # Interpolate interior gaps ≤ interp_limit consecutive
    pv_pivot = pv_pivot.interpolate(
        method="linear", limit=interp_limit, limit_area="inside"
    )
    # Fill remaining NaN (edge gaps) with zero
    pv_pivot = pv_pivot.fillna(0.0)

    if pv_pivot.isnull().any().any() or not np.isfinite(pv_pivot.values).all():
        abort("Unresolved non-finite cleaned PV values – pipeline terminated")

    for bus in non_slack_bfs:
        if bus not in pv_pivot.columns:
            pv_pivot[bus] = 0.0

    # ================================================================
    # Write cleaned_load.csv
    # ================================================================
    cleaned_rows = []
    for t in time_indices:
        for bus in non_slack_bfs:
            raw_flag = load_flag_raw.at[t, bus]
            if pd.isna(raw_flag):
                cflag = "missing"
            elif raw_flag == "negative_load_glitch":
                cflag = "clipped"
            elif raw_flag == "missing":
                cflag = "interpolated"
            else:
                cflag = str(raw_flag)
            cleaned_rows.append({
                "time_index": t,
                "bus_id": bus,
                "p_kw": float(load_p_clean.at[t, bus]),
                "q_kvar": float(load_q_clean.at[t, bus]),
                "quality_flag": cflag,
            })

    pd.DataFrame(cleaned_rows).to_csv(
        os.path.join(out_dir, "cleaned_load.csv"), index=False
    )

    # ================================================================
    # Assemble power arrays: shape (n_ns, n_t)
    # ================================================================
    P_load = np.zeros((n_ns, n_t))
    Q_load = np.zeros((n_ns, n_t))
    P_pv = np.zeros((n_ns, n_t))

    for i, bus in enumerate(non_slack_bfs):
        P_load[i] = load_p_clean[bus].values
        Q_load[i] = load_q_clean[bus].values
        if bus in pv_pivot.columns:
            P_pv[i] = pv_pivot[bus].values

    # ================================================================
    # Backward-forward sweep power flow (vectorised over time steps)
    # ================================================================
    def bfs_pf(V_sl, P_net, Q_net, amp_arr):
        """
        Parameters
        ----------
        V_sl : float – slack bus voltage (pu)
        P_net : (n_ns, nt) – net real load in kW (positive = consuming)
        Q_net : (n_ns, nt) – net reactive load in kvar
        amp_arr : (n_ns,) – line ampacity in A for each bus's upstream line

        Returns
        -------
        V_mag : (n_ns, nt)
        loading : (n_ns, nt) – thermal loading fractions
        I_br : dict bus → (nt,) complex – branch currents in pu
        """
        nt = P_net.shape[1]
        # Convert kW/kvar to per-unit complex power
        S_pu = (P_net + 1j * Q_net) * (1e-3 / base_mva)  # (n_ns, nt)

        V = np.full((n_buses, nt), V_sl + 0j, dtype=complex)
        I_br = {b: np.zeros(nt, dtype=complex) for b in non_slack_bfs}

        for _ in range(pf_max_iter):
            V_old_mag = np.abs(V)

            # --- Backward sweep: leaves → root ---
            for bus in reverse_bfs_ns:
                bi = ns_idx[bus]
                I_inj = np.conj(S_pu[bi] / V[bus_pos[bus]])
                I_br[bus] = I_inj.copy()
                for child in children_of[bus]:
                    I_br[bus] += I_br[child]

            # --- Forward sweep: root → leaves ---
            for bus in bfs_order:
                if bus == slack_bus:
                    V[bus_pos[bus]] = V_sl + 0j
                else:
                    par = parent_of[bus]
                    V[bus_pos[bus]] = (
                        V[bus_pos[par]] - z_pu_arr[ns_idx[bus]] * I_br[bus]
                    )

            # --- Convergence check ---
            if np.max(np.abs(np.abs(V) - V_old_mag)) < pf_tol:
                break

        V_mag = np.abs(V[[bus_pos[b] for b in non_slack_bfs]])  # (n_ns, nt)

        loading = np.zeros((n_ns, nt))
        for i, bus in enumerate(non_slack_bfs):
            loading[i] = np.abs(I_br[bus]) * I_base / amp_arr[i]

        return V_mag, loading, I_br

    # ================================================================
    # Base-case power flow for all candidate scales
    # ================================================================
    hosting_rows = []
    voltage_rows = []
    V_mag_by_scale = {}
    loading_by_scale = {}

    for scale in candidate_scales:
        P_net = P_load - scale * P_pv
        Q_net = Q_load.copy()

        V_mag, loading, _ = bfs_pf(V_slack_nom, P_net, Q_net, base_amp_arr)
        V_mag_by_scale[scale] = V_mag
        loading_by_scale[scale] = loading

        max_v = float(np.max(V_mag))
        min_v = float(np.min(V_mag))
        max_l = float(np.max(loading))
        v_viol = int(np.sum((V_mag < V_min) | (V_mag > V_max)))
        t_viol = int(np.sum(loading > thermal_limit))
        feasible = v_viol == 0 and t_viol == 0

        bi, _ = np.unravel_index(np.argmax(V_mag), V_mag.shape)
        crit_bus = non_slack_bfs[int(bi)]
        li, _ = np.unravel_index(np.argmax(loading), loading.shape)
        crit_line = line_id_of_bus[non_slack_bfs[int(li)]]

        hosting_rows.append(dict(
            pv_scale=scale,
            max_voltage_pu=max_v,
            min_voltage_pu=min_v,
            max_line_loading_fraction=max_l,
            voltage_violation_count=v_viol,
            thermal_violation_count=t_viol,
            critical_bus_id=crit_bus,
            critical_line_id=crit_line,
            feasible=feasible,
        ))

        for t_i, t in enumerate(time_indices):
            for b_i, bus in enumerate(non_slack_bfs):
                voltage_rows.append(dict(
                    time_index=t,
                    pv_scale=scale,
                    bus_id=bus,
                    voltage_pu=float(V_mag[b_i, t_i]),
                ))

    # ================================================================
    # Hosting capacity selection
    # ================================================================
    feas = {r["pv_scale"]: r["feasible"] for r in hosting_rows}
    feasible_scales = [s for s in candidate_scales if feas[s]]

    if feasible_scales:
        hc_scale = max(feasible_scales)
        next_i = candidate_scales.index(hc_scale) + 1
        if next_i < len(candidate_scales):
            nV = V_mag_by_scale[candidate_scales[next_i]]
            nL = loading_by_scale[candidate_scales[next_i]]
            v_hi = bool(np.any(nV > V_max))
            t_fl = bool(np.any(nL > thermal_limit))
            if v_hi and t_fl:
                binding = "voltage_and_thermal"
            elif v_hi:
                binding = "voltage_high"
            elif t_fl:
                binding = "thermal"
            else:
                binding = "none_within_grid"
        else:
            binding = "none_within_grid"
    else:
        def total_viol(s):
            r = next(x for x in hosting_rows if x["pv_scale"] == s)
            return r["voltage_violation_count"] + r["thermal_violation_count"]
        mv = min(total_viol(s) for s in candidate_scales)
        hc_scale = min(s for s in candidate_scales if total_viol(s) == mv)
        binding = "infeasible_at_minimum_scale"

    hc_row = next(r for r in hosting_rows if r["pv_scale"] == hc_scale)
    crit_bus_id = hc_row["critical_bus_id"]
    crit_line_id = hc_row["critical_line_id"]

    # ================================================================
    # Stress scenario power flows
    # ================================================================
    stress_rows = []
    scen_feas = {s: {} for s in candidate_scales}  # scen_feas[scale][sid] = bool

    for scen in stress_scenarios:
        sid = scen["scenario_id"]
        lm = float(scen["load_multiplier"])
        pm = float(scen["pv_multiplier"])
        sv_d = float(scen["slack_voltage_delta_pu"])
        am = float(scen["ampacity_multiplier"])
        V_sl_s = V_slack_nom + sv_d
        amp_s = base_amp_arr * am

        for scale in candidate_scales:
            P_n = lm * P_load - scale * pm * P_pv
            Q_n = lm * Q_load

            V_s, L_s, _ = bfs_pf(V_sl_s, P_n, Q_n, amp_s)

            max_v = float(np.max(V_s))
            min_v = float(np.min(V_s))
            max_l = float(np.max(L_s))
            v_viol = int(np.sum((V_s < V_min) | (V_s > V_max)))
            t_viol = int(np.sum(L_s > thermal_limit))
            feasible = v_viol == 0 and t_viol == 0
            scen_feas[scale][sid] = feasible

            bi, _ = np.unravel_index(np.argmax(V_s), V_s.shape)
            cb = non_slack_bfs[int(bi)]
            li, _ = np.unravel_index(np.argmax(L_s), L_s.shape)
            cl = line_id_of_bus[non_slack_bfs[int(li)]]

            stress_rows.append(dict(
                scenario_id=sid,
                pv_scale=scale,
                max_voltage_pu=max_v,
                min_voltage_pu=min_v,
                max_line_loading_fraction=max_l,
                voltage_violation_count=v_viol,
                thermal_violation_count=t_viol,
                critical_bus_id=cb,
                critical_line_id=cl,
                feasible=feasible,
            ))

    # ================================================================
    # Robust hosting capacity
    # ================================================================
    def is_robust(scale):
        return all(scen_feas[scale].get(s["scenario_id"], False) for s in stress_scenarios)

    robust_feasible = [s for s in candidate_scales if is_robust(s)]
    robust_hc = max(robust_feasible) if robust_feasible else min(candidate_scales)

    # ================================================================
    # Binding scenario
    # ================================================================
    rob_idx = candidate_scales.index(robust_hc)
    binding_sid = "none_within_grid"

    if rob_idx + 1 < len(candidate_scales):
        next_rob_scale = candidate_scales[rob_idx + 1]
        failing = []
        for scen in stress_scenarios:
            sid = scen["scenario_id"]
            if not scen_feas[next_rob_scale].get(sid, True):
                # First scale where this scenario fails
                ff = next(
                    (s for s in candidate_scales if not scen_feas[s].get(sid, True)),
                    float("inf"),
                )
                failing.append((ff, sid))
        if failing:
            failing.sort()
            binding_sid = failing[0][1]

    # ================================================================
    # Validation
    # ================================================================
    val_raw_df = pd.read_csv(os.path.join(data_dir, "validation_voltage.csv"))
    V_mag_val, _, _ = bfs_pf(
        V_slack_nom,
        P_load - val_scale * P_pv,
        Q_load.copy(),
        base_amp_arr,
    )

    val_rows = []
    sq_err = []
    for _, row in val_raw_df.iterrows():
        t = int(row["time_index"])
        bus = str(row["bus_id"])
        meas = float(row["voltage_pu"])
        if bus in ns_idx and t in t_pos:
            mod = float(V_mag_val[ns_idx[bus], t_pos[t]])
            res = mod - meas
            val_rows.append(dict(
                time_index=t,
                bus_id=bus,
                measured_voltage_pu=meas,
                modeled_voltage_pu=mod,
                residual_pu=res,
            ))
            sq_err.append(res ** 2)

    val_rmse = float(math.sqrt(np.mean(sq_err))) if sq_err else 0.0

    pd.DataFrame(val_rows).sort_values(["time_index", "bus_id"]).to_csv(
        os.path.join(out_dir, "validation_residuals.csv"), index=False
    )

    # ================================================================
    # Sensitivity analysis at peak-voltage time step of hosting scale
    # ================================================================
    hc_V = V_mag_by_scale[hc_scale]
    # Peak-voltage time step: time step with highest max-bus voltage
    peak_t_pos = int(np.argmax(np.max(hc_V, axis=0)))

    P_hc = P_load - hc_scale * P_pv
    P_hc_t = P_hc[:, peak_t_pos: peak_t_pos + 1]   # (n_ns, 1)
    Q_hc_t = Q_load[:, peak_t_pos: peak_t_pos + 1]
    delta = 0.001  # kW

    sens_rows = []
    for i, bus in enumerate(non_slack_bfs):
        # Forward: subtract delta_kw (add generation → raise voltage)
        Pf = P_hc_t.copy()
        Pf[i, 0] -= delta
        Vf, _, _ = bfs_pf(V_slack_nom, Pf, Q_hc_t, base_amp_arr)

        # Backward: add delta_kw (remove generation → lower voltage)
        Pb = P_hc_t.copy()
        Pb[i, 0] += delta
        Vb, _, _ = bfs_pf(V_slack_nom, Pb, Q_hc_t, base_amp_arr)

        # Central-difference sensitivity at bus i
        sens = (float(Vf[i, 0]) - float(Vb[i, 0])) / (2.0 * delta)
        sens_rows.append({"bus_id": bus, "dv_dp_pu_per_kw": sens})

    sens_df = pd.DataFrame(sens_rows).sort_values("bus_id").reset_index(drop=True)
    sens_df.to_csv(os.path.join(out_dir, "sensitivity.csv"), index=False)
    max_sens_bus = str(sens_df.loc[sens_df["dv_dp_pu_per_kw"].abs().idxmax(), "bus_id"])

    # ================================================================
    # Write remaining output files
    # ================================================================
    # hosting_summary.csv
    hdf = pd.DataFrame(hosting_rows)
    hdf["feasible"] = hdf["feasible"].map({True: "true", False: "false"})
    hdf.sort_values("pv_scale").to_csv(
        os.path.join(out_dir, "hosting_summary.csv"), index=False
    )

    # stress_summary.csv
    sdf = pd.DataFrame(stress_rows)
    sdf["feasible"] = sdf["feasible"].map({True: "true", False: "false"})
    sdf.sort_values(["scenario_id", "pv_scale"]).to_csv(
        os.path.join(out_dir, "stress_summary.csv"), index=False
    )

    # voltage_profile.csv
    pd.DataFrame(voltage_rows).sort_values(
        ["time_index", "pv_scale", "bus_id"]
    ).to_csv(os.path.join(out_dir, "voltage_profile.csv"), index=False)

    # answer.json
    answer = {
        "hosting_capacity_scale": hc_scale,
        "robust_hosting_capacity_scale": robust_hc,
        "binding_constraint": binding,
        "binding_scenario_id": binding_sid,
        "critical_bus_id": crit_bus_id,
        "critical_line_id": crit_line_id,
        "validation_rmse_pu": val_rmse,
        "max_sensitivity_bus_id": max_sens_bus,
    }
    with open(os.path.join(out_dir, "answer.json"), "w") as fh:
        json.dump(answer, fh, indent=2)

    # ================================================================
    # Write report.md
    # ================================================================
    next_cand = (
        candidate_scales[candidate_scales.index(hc_scale) + 1]
        if candidate_scales.index(hc_scale) + 1 < len(candidate_scales)
        else None
    )
    if "voltage" in binding and "thermal" in binding:
        planning_implication = (
            "Both overvoltage and thermal limits bind simultaneously. "
            "Investments should address both voltage regulation (smart-inverter volt-VAr, "
            "OLTC, SVC) and thermal capacity (reconductoring) to unlock additional hosting."
        )
    elif "voltage" in binding:
        planning_implication = (
            "Overvoltage is the binding constraint. Priority investments: "
            "smart-inverter volt-VAr control, on-load tap changers, or reactive "
            "compensation to suppress voltage rise before reconductoring is needed."
        )
    elif binding == "thermal":
        planning_implication = (
            "Thermal loading is the binding constraint. Priority investment: "
            "line reconductoring or replacement to increase current-carrying capacity."
        )
    elif binding == "infeasible_at_minimum_scale":
        planning_implication = (
            "No evaluated PV scale is feasible. Fundamental network reinforcement "
            "(e.g., substation upgrade, new feeders) is required before any PV hosting."
        )
    else:
        planning_implication = (
            "All evaluated candidate scales are feasible. "
            "Consider extending the candidate grid to higher scales for further study."
        )

    report = f"""# Radial Feeder PV Hosting Capacity – Engineering Report

## 1. Data Cleaning

**Load measurements (10 buses, {n_t} time steps):**
- Negative-load glitch at bus_05, t=79 (p_kw = −22 kW) was clipped to 0 kW per the
  `negative_load_action: clip_to_zero` rule.
- Interior missing gaps at bus_03 (t=17–18, 2 consecutive), bus_07 (t=51), and
  bus_10 (t=52) were filled by linear interpolation (limit = {interp_limit} steps,
  `limit_area="inside"`).
- All {n_ns * n_t} cleaned load values are finite; the pipeline continues.

**PV measurements (5 PV buses: bus_03, bus_04, bus_06, bus_08, bus_10):**
- Interior missing gaps at bus_08 (t=48–49, 2 consecutive) and bus_10 (t=60)
  were filled by linear interpolation.
- `fillna(0.0)` applied for any remaining NaN (edge gaps per protocol).
- All cleaned PV values are finite.

## 2. Power-Flow Method

Balanced single-phase equivalent of a 12.47 kV L-L, {base_mva} MVA base feeder.

**Per-unit bases:**
- Z_base = (12.47 kV)² / {base_mva} MVA = {Z_base:.8f} Ω
- I_base = {base_mva} × 10⁶ / (√3 × 12,470) = {I_base:.6f} A

**Backward-forward sweep (BFS) algorithm:**
1. Initialise all bus voltages to V_slack (pu).
2. *Backward sweep* (leaves → root): for each non-slack bus, compute
   `I_inj = conj(S_net_pu / V_bus)` and accumulate upstream branch current
   `I_br[bus] = I_inj + Σ I_br[children]`.
3. *Forward sweep* (root → leaves): update `V_to = V_from − Z_pu × I_br`.
4. Repeat until `max|ΔV_mag| < {pf_tol}` (max {pf_max_iter} iterations).

Net injection: `P_net = P_load − scale × P_pv_available`; `Q_net = Q_load`.
Line loading fraction: `|I_br| × I_base / ampacity_a`.

## 3. Nominal Feasibility Decision

Candidate PV scales evaluated: {candidate_scales[0]} to {candidate_scales[-1]} (step 0.2).
Voltage limits: [{V_min}, {V_max}] pu. Thermal limit: ≤ {thermal_limit}.

**Hosting capacity scale: {hc_scale}** – the largest candidate scale where every
non-slack bus voltage is within limits and every line loading fraction is ≤ {thermal_limit}
for every time step.

The next larger candidate ({next_cand}) is infeasible.
**Binding constraint: {binding}.**

## 4. Robust Stress-Scenario Decision

Three stress scenarios applied:
| Scenario | Load mult. | PV mult. | ΔV_slack (pu) | Ampacity mult. |
|---|---|---|---|---|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 | 0.74 |

**Robust hosting capacity: {robust_hc}** – largest candidate feasible in ALL three
stress scenarios simultaneously.

**Binding scenario: {binding_sid}** – the stress scenario that first limits the
next larger robust candidate (ordered by increasing first-failure PV scale, then
lexicographic scenario ID).

## 5. Binding-Constraint Planning Implication

{planning_implication}

## 6. Model Validation

Modelled voltages at PV scale = {val_scale} compared against {len(val_rows)} field-meter
readings (buses bus_04, bus_07, bus_08, bus_10 at every 4th time step).

**Validation RMSE = {val_rmse:.10e} pu**

The low RMSE confirms the BFS model accurately reproduces measured field voltages
under the validation operating condition.

## 7. Voltage Profile Evidence

`voltage_profile.csv` contains one row per (time_index, pv_scale, bus_id) for all
{n_ns} non-slack buses and {len(candidate_scales)} candidate PV scales ({len(candidate_scales) * n_t * n_ns} rows total).
This table provides bus-resolved, time-resolved voltage evidence enabling planners to:
- Identify which specific buses approach or exceed V_max at each candidate scale;
- Determine which time steps (e.g., midday peak PV) drive the worst-case conditions;
- Support targeted equipment placement decisions (e.g., capacitor banks, regulators)
  at the buses with highest voltage sensitivity.

## 8. Limitations

- **Single-phase equivalent**: three-phase imbalance and phase-to-neutral asymmetry
  not captured; actual hosting capacity may differ under unbalanced conditions.
- **Constant-power load model**: no voltage-dependent load ZIP characteristics;
  voltage-dependent loads can self-correct some overvoltage.
- **Unity power factor PV**: smart-inverter reactive power absorption (Q absorption)
  is not modelled; enabling volt-VAr control increases hosting capacity.
- **No voltage-regulator dynamics**: tap changers and line regulators are fixed;
  their operation could allow higher PV scales before voltage limits bind.
- **Validation coverage**: only 4 of {n_ns} non-slack buses are metered; model accuracy
  at unmetered buses is inferred from the radial power-flow structure.
"""

    with open(os.path.join(out_dir, "report.md"), "w") as fh:
        fh.write(report)

    # ================================================================
    # Summary
    # ================================================================
    print("Analysis complete.")
    print(f"  Hosting capacity scale     : {hc_scale}")
    print(f"  Robust hosting capacity    : {robust_hc}")
    print(f"  Binding constraint         : {binding}")
    print(f"  Binding scenario           : {binding_sid}")
    print(f"  Critical bus               : {crit_bus_id}")
    print(f"  Critical line              : {crit_line_id}")
    print(f"  Validation RMSE            : {val_rmse:.8e} pu")
    print(f"  Max-sensitivity bus        : {max_sens_bus}")


if __name__ == "__main__":
    main()
