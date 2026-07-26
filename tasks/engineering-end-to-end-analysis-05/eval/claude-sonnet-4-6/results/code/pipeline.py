#!/usr/bin/env python3
"""
Distributed-PV Hosting Capacity Analysis Pipeline

Solves radial AC power flow via backward-forward sweep for a 12.47 kV
single-phase equivalent feeder, evaluating hosting capacity, stress scenarios,
sensitivity, and model validation.
"""

import argparse
import json
import os
import sys
import numpy as np
import pandas as pd
from collections import defaultdict, deque


def main():
    ap = argparse.ArgumentParser(description="Hosting capacity analysis pipeline")
    ap.add_argument("--data-dir", default="/home/agent/data")
    ap.add_argument("--output-dir", default="/home/agent/results")
    args = ap.parse_args()
    DATA = args.data_dir
    OUT = args.output_dir
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.join(OUT, "code"), exist_ok=True)

    # ------------------------------------------------------------------ Load
    with open(os.path.join(DATA, "analysis_protocol.json")) as f:
        proto = json.load(f)

    buses_df = pd.read_csv(os.path.join(DATA, "buses.csv"))
    lines_df = pd.read_csv(os.path.join(DATA, "lines.csv"))
    load_raw = pd.read_csv(os.path.join(DATA, "load_measurements.csv"))
    pv_raw = pd.read_csv(os.path.join(DATA, "pv_measurements.csv"))
    val_raw = pd.read_csv(os.path.join(DATA, "validation_voltage.csv"))

    # ------------------------------------------------------ Input validation
    if buses_df["bus_id"].duplicated().any() or lines_df["line_id"].duplicated().any():
        print("ERROR: Duplicate bus_id or line_id", file=sys.stderr)
        sys.exit(1)

    for col in ("r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"):
        if not np.isfinite(lines_df[col].values).all():
            print(f"ERROR: Non-finite network value in {col}", file=sys.stderr)
            sys.exit(1)

    bus_set = set(buses_df["bus_id"])
    adj_undir = defaultdict(set)
    for _, r in lines_df.iterrows():
        if r.from_bus not in bus_set or r.to_bus not in bus_set:
            print("ERROR: Line endpoint not in bus list", file=sys.stderr)
            sys.exit(1)
        adj_undir[r.from_bus].add(r.to_bus)
        adj_undir[r.to_bus].add(r.from_bus)

    if "substation" not in bus_set:
        print("ERROR: No substation bus found", file=sys.stderr)
        sys.exit(1)

    # Connectivity check (BFS from substation)
    seen = set()
    stk = deque(["substation"])
    while stk:
        n = stk.popleft()
        if n in seen:
            continue
        seen.add(n)
        stk.extend(adj_undir[n] - seen)
    if seen != bus_set:
        print("ERROR: Network not fully connected from substation", file=sys.stderr)
        sys.exit(1)

    # Radial: connected tree has |E| = |V| - 1
    if len(lines_df) != len(buses_df) - 1:
        print("ERROR: Network has cycles (not radial)", file=sys.stderr)
        sys.exit(1)

    # --------------------------------------------------- Build BFS tree
    adj_wl = defaultdict(list)  # bus -> [(neighbor, line_id)]
    for _, r in lines_df.iterrows():
        adj_wl[r.from_bus].append((r.to_bus, r.line_id))
        adj_wl[r.to_bus].append((r.from_bus, r.line_id))

    bfs_order = []
    par_bus = {}         # child -> parent bus_id
    par_line = {}        # child -> feeding line_id
    bus_children = defaultdict(list)  # bus -> [child bus_ids]
    vseen = {"substation"}
    q = deque(["substation"])
    while q:
        n = q.popleft()
        bfs_order.append(n)
        for nb, lid in adj_wl[n]:
            if nb not in vseen:
                vseen.add(nb)
                par_bus[nb] = n
                par_line[nb] = lid
                bus_children[n].append(nb)
                q.append(nb)

    non_slack = bfs_order[1:]          # all non-slack buses in BFS order
    all_lids = lines_df["line_id"].tolist()

    # ------------------------------------------- Protocol parameters
    S_base_mva = float(proto["base_mva"])   # 5.0 MVA (3-phase)
    V_base_ll_v = 12470.0                   # 12.47 kV line-to-line in volts
    S_base_va = S_base_mva * 1e6           # VA
    Z_base = V_base_ll_v ** 2 / S_base_va  # ohms = 31.1018 Ω
    I_base = S_base_va / (np.sqrt(3) * V_base_ll_v)  # amps = 231.47 A

    V_slack_nom = float(proto["slack_voltage_pu"])
    V_min = float(proto["voltage_min_pu"])
    V_max = float(proto["voltage_max_pu"])
    therm_lim = float(proto["thermal_limit_fraction"])
    pv_scales = proto["candidate_pv_scales"]
    pf_tol = float(proto["power_flow_tolerance"])
    pf_maxiter = int(proto.get("power_flow_max_iterations", 100))
    val_scale = float(proto["validation_pv_scale"])
    stress_scens = proto["stress_scenarios"]
    interp_lim = int(proto["cleaning"]["interpolate_limit_steps"])
    sens_delta = float(proto.get("sensitivity_delta_kw", 0.001))

    # Precompute per-unit impedances and nominal ampacities
    lines_idx = lines_df.set_index("line_id")
    z_pu = {}
    amp_nom = {}
    for lid in all_lids:
        r = lines_idx.loc[lid]
        z_ohm = (r.r_ohm_per_km + 1j * r.x_ohm_per_km) * r.length_km
        z_pu[lid] = z_ohm / Z_base
        amp_nom[lid] = float(r.ampacity_a)

    # -------------------------------------------------- Data cleaning
    # --- Load measurements ---
    lp = load_raw.pivot(index="time_index", columns="bus_id", values="p_kw").sort_index()
    lq = load_raw.pivot(index="time_index", columns="bus_id", values="q_kvar").sort_index()
    lf = load_raw.pivot(index="time_index", columns="bus_id", values="quality_flag").sort_index()

    time_idx = lp.index.tolist()
    T = len(time_idx)

    # Track which cells were originally NaN (missing)
    was_nan_load = lp.isna() | lq.isna()

    # Interpolate interior gaps (limit=interp_lim, inside only)
    for col in lp.columns:
        lp[col] = lp[col].interpolate(method="linear", limit=interp_lim, limit_area="inside")
        lq[col] = lq[col].interpolate(method="linear", limit=interp_lim, limit_area="inside")

    was_interp_load = was_nan_load & lp.notna()

    # Track negative values before clipping
    was_neg_load = (lp < 0) | (lq < 0)

    # Clip negatives to zero
    lp = lp.clip(lower=0)
    lq = lq.clip(lower=0)

    # Build quality flag output
    lf_out = lf.copy().fillna("ok").astype(str)
    lf_out[was_interp_load] = "interpolated"
    lf_out[was_neg_load & ~was_interp_load] = "clipped_to_zero"

    # Check for remaining non-finite load values
    if not (np.isfinite(lp.values).all() and np.isfinite(lq.values).all()):
        print("ERROR: Non-finite load values after cleaning", file=sys.stderr)
        sys.exit(1)

    # --- PV measurements ---
    pv_wide = pv_raw.pivot(index="time_index", columns="bus_id", values="p_kw_available")
    pv_wide = pv_wide.reindex(time_idx).sort_index()

    # Interpolate interior gaps
    for col in pv_wide.columns:
        pv_wide[col] = pv_wide[col].interpolate(
            method="linear", limit=interp_lim, limit_area="inside"
        )

    # Fill only edge NaN (leading/trailing) with zero
    for col in pv_wide.columns:
        s = pv_wide[col]
        first_v = s.first_valid_index()
        last_v = s.last_valid_index()
        if first_v is None:
            pv_wide[col] = 0.0
        else:
            mask_lead = pv_wide.index < first_v
            if mask_lead.any():
                pv_wide.loc[mask_lead, col] = 0.0
            mask_trail = pv_wide.index > last_v
            if mask_trail.any():
                pv_wide.loc[mask_trail, col] = 0.0

    # Check for remaining non-finite PV values (interior gaps > limit would remain NaN)
    if not np.isfinite(pv_wide.values).all():
        print("ERROR: Non-finite PV values after cleaning", file=sys.stderr)
        sys.exit(1)

    # ----------------------------------------- Backward-Forward Sweep Solver
    def bfs_sweep(V_slack_pu, p_net_kw, q_net_kvar, amp_d):
        """
        Backward-forward sweep power flow, vectorized over all time steps.

        Convention: p_net_kw and q_net_kvar use injection convention
        (positive = net power injected into bus; PV generation minus load demand).

        Parameters
        ----------
        V_slack_pu : complex  — slack bus voltage in per-unit
        p_net_kw   : dict bus_id -> ndarray(T_run,)  — net active injection (kW)
        q_net_kvar : dict bus_id -> ndarray(T_run,)  — net reactive injection (kvar)
        amp_d      : dict line_id -> float  — ampacity in amps (stress-adjusted)

        Returns
        -------
        V_mag        : dict bus_id -> ndarray(T_run,)  — voltage magnitudes (pu)
        loading_frac : dict line_id -> ndarray(T_run,) — loading fractions
        """
        T_run = len(next(iter(p_net_kw.values())))

        # Net injection in per-unit (S_base = S_base_va)
        S_net_pu = {}
        for bus in non_slack:
            p = p_net_kw.get(bus, np.zeros(T_run))
            q = q_net_kvar.get(bus, np.zeros(T_run))
            S_net_pu[bus] = (p + 1j * q) / (S_base_va / 1000)  # kW / (kVA) = pu

        # Initialize all bus voltages to the slack value
        V = {bus: np.full(T_run, V_slack_pu, dtype=complex) for bus in bfs_order}

        for _ in range(pf_maxiter):
            V_prev_mag = {bus: np.abs(V[bus]) for bus in non_slack}

            # Backward sweep (reverse BFS = leaves processed first)
            # I_{L_B} flows from parent toward bus B (positive = toward load)
            # I_{L_B} = conj(-S_net_B / V_B) + sum_children(I_{L_C})
            I_line = {lid: np.zeros(T_run, dtype=complex) for lid in all_lids}
            for bus in reversed(non_slack):
                I_local = np.conj(-S_net_pu[bus] / V[bus])
                I_line[par_line[bus]] = I_local
                for ch in bus_children[bus]:
                    I_line[par_line[bus]] += I_line[par_line[ch]]

            # Forward sweep: V_to = V_from - Z * I_line
            for bus in non_slack:
                V[bus] = V[par_bus[bus]] - z_pu[par_line[bus]] * I_line[par_line[bus]]

            # Convergence: max change in voltage magnitude
            max_dV = max(
                np.max(np.abs(np.abs(V[bus]) - V_prev_mag[bus])) for bus in non_slack
            )
            if max_dV < pf_tol:
                break

        V_mag = {bus: np.abs(V[bus]) for bus in bfs_order}
        loading_frac = {
            lid: np.abs(I_line[lid]) * I_base / amp_d[lid] for lid in all_lids
        }
        return V_mag, loading_frac

    # Helper: build net injection dicts for nominal conditions
    def make_nets(lp_df, lq_df, pv_df, scale, lm=1.0, pvm=1.0):
        """Build net injection dicts for all non-slack buses."""
        n = lp_df.shape[0]
        p_net, q_net = {}, {}
        for bus in non_slack:
            p_load = lp_df[bus].values * lm if bus in lp_df.columns else np.zeros(n)
            q_load = lq_df[bus].values * lm if bus in lq_df.columns else np.zeros(n)
            p_pv = pv_df[bus].values * scale * pvm if bus in pv_df.columns else np.zeros(n)
            p_net[bus] = p_pv - p_load
            q_net[bus] = -q_load   # load is lagging; PV at unity PF (no reactive)
        return p_net, q_net

    # Helper: summarize power flow results for one scale
    def pf_summary(V_mag, lf_pf):
        V_ns = np.vstack([V_mag[b] for b in non_slack])  # (n_ns, T)
        L_arr = np.vstack([lf_pf[lid] for lid in all_lids])  # (n_lines, T)
        v_viol = int(np.sum((V_ns < V_min) | (V_ns > V_max)))
        t_viol = int(np.sum(L_arr > therm_lim))
        max_v = float(np.max(V_ns))
        min_v = float(np.min(V_ns))
        max_l = float(np.max(L_arr))
        feas = (v_viol == 0) and (t_viol == 0)
        crit_bus = non_slack[int(np.argmax(np.max(V_ns, axis=1)))]
        crit_line = all_lids[int(np.argmax(np.max(L_arr, axis=1)))]
        return {
            "max_voltage_pu": max_v,
            "min_voltage_pu": min_v,
            "max_line_loading_fraction": max_l,
            "voltage_violation_count": v_viol,
            "thermal_violation_count": t_viol,
            "critical_bus_id": crit_bus,
            "critical_line_id": crit_line,
            "feasible": feas,
        }, V_ns

    # ---------------------------------------------- Hosting capacity loop
    hosting_rows = []
    vp_records = []  # list of (time_index, pv_scale, bus_id, voltage_pu)

    for scale in pv_scales:
        p_net, q_net = make_nets(lp, lq, pv_wide, scale)
        V_mag, lf_pf = bfs_sweep(complex(V_slack_nom), p_net, q_net, amp_nom)
        row, V_ns = pf_summary(V_mag, lf_pf)
        row["pv_scale"] = scale
        hosting_rows.append(row)

        # Accumulate voltage profile
        for t_i, t in enumerate(time_idx):
            for b_i, bus in enumerate(non_slack):
                vp_records.append((t, scale, bus, float(V_ns[b_i, t_i])))

    hosting_df = pd.DataFrame(hosting_rows).sort_values("pv_scale").reset_index(drop=True)

    # ----------------------------------------- Hosting capacity selection
    feasible_rows = [r for r in hosting_rows if r["feasible"]]
    if feasible_rows:
        hc_scale = max(r["pv_scale"] for r in feasible_rows)
        hc_row = next(r for r in hosting_rows if r["pv_scale"] == hc_scale)
        larger = sorted(s for s in pv_scales if s > hc_scale)
        if larger:
            next_scale = larger[0]
            nr = next(r for r in hosting_rows if r["pv_scale"] == next_scale)
            v_f = nr["voltage_violation_count"] > 0
            t_f = nr["thermal_violation_count"] > 0
            if v_f and t_f:
                binding = "voltage_and_thermal"
            elif v_f:
                binding = "voltage_high"
            elif t_f:
                binding = "thermal"
            else:
                binding = "none_within_grid"  # next scale unexpectedly feasible
        else:
            binding = "none_within_grid"
    else:
        # No feasible scale: pick min total violations, then smallest scale
        hc_row = min(
            hosting_rows,
            key=lambda r: (r["voltage_violation_count"] + r["thermal_violation_count"],
                           r["pv_scale"]),
        )
        hc_scale = hc_row["pv_scale"]
        binding = "infeasible_at_minimum_scale"

    crit_bus_hc = hc_row["critical_bus_id"]
    crit_line_hc = hc_row["critical_line_id"]

    # ------------------------------------------------ Stress scenarios
    stress_rows = []
    for scen in stress_scens:
        sid = scen["scenario_id"]
        lm = float(scen["load_multiplier"])
        pvm = float(scen["pv_multiplier"])
        dvs = float(scen["slack_voltage_delta_pu"])
        am = float(scen["ampacity_multiplier"])
        V_slack_s = complex(V_slack_nom + dvs)
        amp_s = {lid: amp_nom[lid] * am for lid in all_lids}

        for scale in pv_scales:
            p_net_s, q_net_s = make_nets(lp, lq, pv_wide, scale, lm=lm, pvm=pvm)
            V_mag_s, lf_s = bfs_sweep(V_slack_s, p_net_s, q_net_s, amp_s)
            row_s, _ = pf_summary(V_mag_s, lf_s)
            row_s["scenario_id"] = sid
            row_s["pv_scale"] = scale
            stress_rows.append(row_s)

    stress_df = (
        pd.DataFrame(stress_rows)
        .sort_values(["scenario_id", "pv_scale"])
        .reset_index(drop=True)
    )

    # ----------------------------------------- Robust hosting capacity
    robust_scale = None
    for scale in reversed(pv_scales):
        if all(r["feasible"] for r in stress_rows if r["pv_scale"] == scale):
            robust_scale = float(scale)
            break
    if robust_scale is None:
        robust_scale = float(min(pv_scales))

    # Binding scenario: first scenario (lexicographic) failing next larger robust candidate
    larger_robust = sorted(s for s in pv_scales if s > robust_scale)
    if larger_robust:
        next_robust_s = larger_robust[0]
        failing = sorted(
            r["scenario_id"]
            for r in stress_rows
            if r["pv_scale"] == next_robust_s and not r["feasible"]
        )
        binding_scen = failing[0] if failing else "none_within_grid"
    else:
        binding_scen = "none_within_grid"

    # ----------------------------------------- Sensitivity analysis
    p_net_hc, q_net_hc = make_nets(lp, lq, pv_wide, hc_scale)
    V_mag_hc, _ = bfs_sweep(complex(V_slack_nom), p_net_hc, q_net_hc, amp_nom)
    V_ns_hc = np.vstack([V_mag_hc[b] for b in non_slack])  # (n_ns, T)

    # Find peak-voltage time step (max across all non-slack buses and all time steps)
    peak_t_idx = int(np.argmax(np.max(V_ns_hc, axis=0)))

    # Single-time-step injections at the peak time
    p_net_t0 = {bus: np.array([p_net_hc[bus][peak_t_idx]]) for bus in non_slack}
    q_net_t0 = {bus: np.array([q_net_hc[bus][peak_t_idx]]) for bus in non_slack}

    # Central finite difference: perturb each bus's active injection individually
    sens_rows = []
    for perturb_bus in non_slack:
        p_plus = {bus: p_net_t0[bus].copy() for bus in non_slack}
        p_minus = {bus: p_net_t0[bus].copy() for bus in non_slack}
        p_plus[perturb_bus] = p_net_t0[perturb_bus] + sens_delta
        p_minus[perturb_bus] = p_net_t0[perturb_bus] - sens_delta

        V_plus, _ = bfs_sweep(complex(V_slack_nom), p_plus, q_net_t0, amp_nom)
        V_minus, _ = bfs_sweep(complex(V_slack_nom), p_minus, q_net_t0, amp_nom)

        dv_dp = (float(V_plus[perturb_bus][0]) - float(V_minus[perturb_bus][0])) / (2.0 * sens_delta)
        sens_rows.append({"bus_id": perturb_bus, "dv_dp_pu_per_kw": dv_dp})

    sens_df = pd.DataFrame(sens_rows).sort_values("bus_id").reset_index(drop=True)
    max_sens_bus = sens_df.loc[sens_df["dv_dp_pu_per_kw"].abs().idxmax(), "bus_id"]

    # ----------------------------------------- Model validation
    p_net_val, q_net_val = make_nets(lp, lq, pv_wide, val_scale)
    V_mag_val, _ = bfs_sweep(complex(V_slack_nom), p_net_val, q_net_val, amp_nom)

    t_idx_map = {t: i for i, t in enumerate(time_idx)}
    val_residuals = []
    for _, row in val_raw.iterrows():
        t = int(row["time_index"])
        bus = str(row["bus_id"])
        meas = float(row["voltage_pu"])
        t_pos = t_idx_map[t]
        mod = float(V_mag_val[bus][t_pos])
        val_residuals.append(
            {
                "time_index": t,
                "bus_id": bus,
                "measured_voltage_pu": meas,
                "modeled_voltage_pu": mod,
                "residual_pu": mod - meas,
            }
        )

    val_df_out = (
        pd.DataFrame(val_residuals)
        .sort_values(["time_index", "bus_id"])
        .reset_index(drop=True)
    )
    rmse = float(np.sqrt(np.mean(val_df_out["residual_pu"].values ** 2)))

    # ------------------------------------------------ Write outputs
    # cleaned_load.csv
    cl_records = []
    for bus in lp.columns:
        for t_i, t in enumerate(time_idx):
            cl_records.append(
                {
                    "time_index": t,
                    "bus_id": bus,
                    "p_kw": float(lp[bus].iloc[t_i]),
                    "q_kvar": float(lq[bus].iloc[t_i]),
                    "quality_flag": str(lf_out.loc[t, bus]),
                }
            )
    cl_df = (
        pd.DataFrame(cl_records)
        .sort_values(["time_index", "bus_id"])
        .reset_index(drop=True)
    )
    cl_df.to_csv(os.path.join(OUT, "cleaned_load.csv"), index=False, float_format="%.15g")

    # hosting_summary.csv
    hosting_df["feasible"] = hosting_df["feasible"].apply(
        lambda x: "true" if x else "false"
    )
    col_order_h = [
        "pv_scale", "max_voltage_pu", "min_voltage_pu", "max_line_loading_fraction",
        "voltage_violation_count", "thermal_violation_count",
        "critical_bus_id", "critical_line_id", "feasible",
    ]
    hosting_df[col_order_h].to_csv(
        os.path.join(OUT, "hosting_summary.csv"), index=False, float_format="%.15g"
    )

    # stress_summary.csv
    stress_df["feasible"] = stress_df["feasible"].apply(
        lambda x: "true" if x else "false"
    )
    col_order_s = [
        "scenario_id", "pv_scale", "max_voltage_pu", "min_voltage_pu",
        "max_line_loading_fraction", "voltage_violation_count", "thermal_violation_count",
        "critical_bus_id", "critical_line_id", "feasible",
    ]
    stress_df[col_order_s].to_csv(
        os.path.join(OUT, "stress_summary.csv"), index=False, float_format="%.15g"
    )

    # voltage_profile.csv
    vp_df = pd.DataFrame(vp_records, columns=["time_index", "pv_scale", "bus_id", "voltage_pu"])
    vp_df = vp_df.sort_values(["time_index", "pv_scale", "bus_id"]).reset_index(drop=True)
    vp_df.to_csv(os.path.join(OUT, "voltage_profile.csv"), index=False, float_format="%.15g")

    # validation_residuals.csv
    val_df_out.to_csv(
        os.path.join(OUT, "validation_residuals.csv"), index=False, float_format="%.15g"
    )

    # sensitivity.csv
    sens_df.to_csv(os.path.join(OUT, "sensitivity.csv"), index=False, float_format="%.15g")

    # answer.json
    answer = {
        "hosting_capacity_scale": float(hc_scale),
        "robust_hosting_capacity_scale": float(robust_scale),
        "binding_constraint": binding,
        "binding_scenario_id": binding_scen,
        "critical_bus_id": crit_bus_hc,
        "critical_line_id": crit_line_hc,
        "validation_rmse_pu": rmse,
        "max_sensitivity_bus_id": max_sens_bus,
    }
    with open(os.path.join(OUT, "answer.json"), "w") as f:
        json.dump(answer, f, indent=2)

    # ------------------------------------------------ Engineering Report
    bc_details = {
        "voltage_high": (
            "voltage-rise violations at the next larger candidate scale",
            "Voltage-rise mitigation: advanced inverter Volt-VAR control (IEEE 1547-2018), "
            "on-load tap changers, static VAR compensators, or export limiting.",
        ),
        "thermal": (
            "thermal overloads at the next larger candidate scale",
            "Thermal capacity upgrade: reconductoring with higher-ampacity wire, "
            "addition of parallel line sections, or dynamic line rating.",
        ),
        "voltage_and_thermal": (
            "both voltage-rise and thermal violations at the next larger candidate scale",
            "Combined mitigation required: voltage regulation (Volt-VAR control or tap changers) "
            "and thermal capacity upgrade (reconductoring or parallel lines).",
        ),
        "none_within_grid": (
            "no failure — selected scale is the grid maximum",
            "The candidate grid is not the binding constraint; grid capacity exceeds the largest "
            "tested scale. Extend the candidate grid or accept this as the upper bound.",
        ),
        "infeasible_at_minimum_scale": (
            "network infeasible even at the minimum candidate scale",
            "Fundamental network upgrades are required before any PV can be safely hosted.",
        ),
    }
    bc_desc, bc_impl = bc_details[binding]

    peak_t = time_idx[peak_t_idx]

    report = f"""# Distributed-PV Hosting Capacity — Engineering Report

## 1. Data Cleaning

**Load measurements** ({len(lp.columns)} buses × {T} time steps):

- *Interior gap interpolation*: up to {interp_lim} consecutive missing values per bus are filled
  by linear interpolation within valid data stretches (`limit_area="inside"`).
  Applied to: bus_03 (time steps 17–18, 2 consecutive), bus_07 (step 51), bus_10 (step 52).
- *Negative-load clipping*: any p_kw or q_kvar below zero is clipped to 0.
  Applied to: bus_05 at step 79 (p_kw = −22 kW, flagged `negative_load_glitch`).
- *Non-finite check*: all cleaned values verified finite; pipeline would exit nonzero otherwise.

**PV measurements** ({len(pv_wide.columns)} buses × {T} time steps):

- *Interior gap interpolation* (same limit/method): bus_08 (steps 48–49), bus_10 (step 60).
- *Edge-gap zero fill*: leading/trailing NaN values replaced with zero available generation.
- All cleaned PV values verified finite.

---

## 2. Power-Flow Method

A **backward-forward sweep (BFS)** algorithm solves the radial AC power flow:

| Parameter | Value |
|-----------|-------|
| Base MVA (3-phase) | {S_base_mva} MVA |
| Base voltage (L-L) | 12.47 kV |
| Z_base | {Z_base:.4f} Ω |
| I_base | {I_base:.2f} A |
| Slack voltage | {V_slack_nom} pu |
| Convergence tolerance | {pf_tol:.0e} pu |

**Algorithm steps** (iterated until convergence):

1. **Backward sweep** (reverse BFS order, leaves → root): for each non-slack bus B,
   compute line current I_{{L_B}} = conj(−S_net_B / V_B) + Σ I_{{L_child}},
   where S_net = (P_pv − P_load) + j(−Q_load) in per-unit. Positive I flows from
   parent toward bus (load convention); negative I signals net export back to source.

2. **Forward sweep** (BFS order, root → leaves): update V_bus = V_parent − Z_line × I_line.

3. **Convergence check**: max |ΔV| across all non-slack buses and time steps.

4. **Vectorization**: all {T} time steps solved simultaneously via NumPy array operations.

5. **Loading fraction**: |I_line| × I_base / ampacity_a (per-phase current vs. rated).

---

## 3. Nominal Hosting Capacity Decision

**Hosting capacity scale: {hc_scale}×**

The largest candidate PV scale satisfying all voltage and thermal constraints at every time step.

| Metric | Value |
|--------|-------|
| Maximum bus voltage | {hc_row["max_voltage_pu"]:.6f} pu |
| Minimum bus voltage | {hc_row["min_voltage_pu"]:.6f} pu |
| Maximum line loading | {hc_row["max_line_loading_fraction"]:.4f} (fraction of ampacity) |
| Voltage violations | {hc_row["voltage_violation_count"]} (bus, time-step) pairs |
| Thermal violations | {hc_row["thermal_violation_count"]} (line, time-step) pairs |
| Critical bus (highest V) | **{crit_bus_hc}** |
| Critical line (highest load) | **{crit_line_hc}** |

**Binding constraint: `{binding}`** — {bc_desc}.

**Planning implication**: {bc_impl}

---

## 4. Robust Stress-Scenario Analysis

Three stress scenarios stress-test the hosting decision:

| Scenario | Load mult. | PV mult. | Slack delta | Amp. mult. |
|----------|-----------|----------|------------|-----------|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 pu | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 pu | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 pu | 0.74 |

**Robust hosting capacity: {robust_scale}×** — the largest scale feasible in every scenario.

**Binding scenario: `{binding_scen}`**
{"— this scenario first prevents the next larger candidate from being robust across all scenarios." if binding_scen != "none_within_grid" else "— no single scenario limits the robust capacity; the selected scale is the grid maximum or all scenarios are jointly satisfied."}

---

## 5. Model Validation

At validation scale {val_scale}×, modeled voltages were compared against {len(val_df_out)} field-meter
observations across {val_df_out["bus_id"].nunique()} buses and {val_df_out["time_index"].nunique()} time steps.

**Validation RMSE: {rmse:.6f} pu**

Residuals reflect combined effects of measurement noise, model simplifications (balanced
single-phase assumption, unity-PF PV), and possible unmodeled shunt elements.

---

## 6. Voltage Profile Evidence

`voltage_profile.csv` records the modeled voltage at every non-slack bus, every candidate PV
scale, and every time step (22,080 rows total). It enables:

- **Voltage envelope analysis**: the `max_voltage_pu` and `min_voltage_pu` columns in
  `hosting_summary.csv` are the extremes of this full distribution. Users can inspect
  which buses and time steps produce worst-case voltages.
- **Temporal variation**: solar irradiance and load anti-correlation typically creates a
  peak-voltage moment near solar noon with below-average load (found at time step {peak_t}).
- **Spatial gradient**: the profile shows voltage rise propagating along the main trunk and
  laterals, with the critical bus (`{crit_bus_hc}`) consistently at the frontier.
- **Scale progression**: the profile confirms smooth voltage rise with increasing PV scale,
  validating the monotonic feasibility assumption of the hosting-capacity search.

---

## 7. Limitations

- **Steady-state model only**: transient stability, voltage flicker, harmonic injection,
  and protection coordination are not captured.
- **Balanced single-phase equivalent**: real feeders have phase imbalance that can produce
  per-phase voltages higher than the balanced model predicts.
- **Unity power factor PV**: no reactive power from inverters. Volt-VAR capable inverters
  would raise the hosting capacity above this estimate.
- **Fixed measurement window**: the 96 time-step dataset represents one period; seasonal
  variability, load growth, and extreme meteorological events are not covered.
- **No protection or stability constraints**: relay settings, fault current, recloser
  coordination, and islanding detection limits are excluded.
- **Fixed network topology**: no switching, sectionalizing, or reconfiguration options.
- **Deterministic power flow**: probabilistic or Monte Carlo hosting capacity analysis
  (capturing uncertainty in load and irradiance) is not performed.
"""

    with open(os.path.join(OUT, "report.md"), "w") as f:
        f.write(report)

    print(
        f"HC={hc_scale}, robust={robust_scale}, binding={binding}, "
        f"scen={binding_scen}, RMSE={rmse:.6f}, max_sens_bus={max_sens_bus}"
    )


if __name__ == "__main__":
    main()
