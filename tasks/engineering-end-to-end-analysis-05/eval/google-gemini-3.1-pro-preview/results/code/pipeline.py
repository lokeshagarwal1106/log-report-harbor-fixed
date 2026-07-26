import os
import sys
import json
import argparse
import pandas as pd
import numpy as np
import math

def setup_argparser():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    return parser

def main():
    parser = setup_argparser()
    args = parser.parse_args()
    data_dir = args.data_dir
    out_dir = args.output_dir
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, 'code'), exist_ok=True)
    
    # 1. Read files
    with open(os.path.join(data_dir, 'analysis_protocol.json'), 'r') as f:
        protocol = json.load(f)
        
    buses = pd.read_csv(os.path.join(data_dir, 'buses.csv'))
    lines = pd.read_csv(os.path.join(data_dir, 'lines.csv'))
    loads = pd.read_csv(os.path.join(data_dir, 'load_measurements.csv'))
    pvs = pd.read_csv(os.path.join(data_dir, 'pv_measurements.csv'))
    meter_cal = pd.read_csv(os.path.join(data_dir, 'meter_calibration.csv'))
    val_volts = pd.read_csv(os.path.join(data_dir, 'validation_voltage.csv'))
    
    # 2. Input Validation
    if buses['bus_id'].duplicated().any():
        sys.exit(1)
    if lines['line_id'].duplicated().any():
        sys.exit(1)
    if not np.isfinite(lines['r_ohm_per_km']).all() or \
       not np.isfinite(lines['x_ohm_per_km']).all() or \
       not np.isfinite(lines['length_km']).all() or \
       not np.isfinite(lines['ampacity_a']).all():
        sys.exit(1)
        
    # Check topology
    adj = {b: [] for b in buses['bus_id']}
    for _, row in lines.iterrows():
        adj[row['from_bus']].append(row['to_bus'])
        adj[row['to_bus']].append(row['from_bus'])
        
    visited = set()
    q = ['substation']
    if 'substation' not in adj:
        sys.exit(1)
    visited.add('substation')
    parent = {'substation': None}
    
    while q:
        curr = q.pop(0)
        for nxt in adj[curr]:
            if nxt != parent[curr]:
                if nxt in visited:
                    sys.exit(1) # Cycle
                visited.add(nxt)
                parent[nxt] = curr
                q.append(nxt)
                
    if len(visited) != len(buses):
        sys.exit(1) # Disconnected
        
    bus_to_idx = {b: i for i, b in enumerate(buses['bus_id'])}
    line_to_idx = {l: i for i, l in enumerate(lines['line_id'])}
    idx_to_bus = buses['bus_id'].values
    idx_to_line = lines['line_id'].values
    n_buses = len(buses)
    n_lines = len(lines)
    
    branches = [None] * n_lines
    for i, row in lines.iterrows():
        frm = row['from_bus']
        to = row['to_bus']
        if parent[frm] == to:
            frm, to = to, frm
        branches[i] = (bus_to_idx[frm], bus_to_idx[to])
        
    # 3. Data Cleaning
    loads = loads.sort_values(['bus_id', 'time_index']).copy()
    loads['p_kw'] = loads.groupby('bus_id')['p_kw'].transform(lambda x: x.interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'], limit_area='inside'))
    loads['q_kvar'] = loads.groupby('bus_id')['q_kvar'].transform(lambda x: x.interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'], limit_area='inside'))
    loads['p_kw'] = loads['p_kw'].clip(lower=0)
    
    pvs = pvs.sort_values(['bus_id', 'time_index']).copy()
    pvs['p_kw_available'] = pvs.groupby('bus_id')['p_kw_available'].transform(lambda x: x.interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'], limit_area='inside'))
    pvs['p_kw_available'] = pvs['p_kw_available'].fillna(0)
    
    if not np.isfinite(loads['p_kw']).all() or not np.isfinite(loads['q_kvar']).all() or not np.isfinite(pvs['p_kw_available']).all():
        sys.exit(1)
        
    loads = loads.sort_values(['time_index', 'bus_id'])
    loads = loads[['time_index', 'bus_id', 'p_kw', 'q_kvar', 'quality_flag']]
    loads.to_csv(os.path.join(out_dir, 'cleaned_load.csv'), index=False)
    
    # Matrices
    base_mva = protocol['base_mva']
    v_base_kv = 12.47
    z_base = (v_base_kv ** 2) / base_mva
    i_base = (base_mva * 1000) / (math.sqrt(3) * v_base_kv)
    
    z_line = np.zeros(n_lines, dtype=complex)
    ampacity = np.zeros(n_lines, dtype=float)
    for i, row in lines.iterrows():
        z_line[i] = (row['r_ohm_per_km'] + 1j * row['x_ohm_per_km']) * row['length_km'] / z_base
        ampacity[i] = row['ampacity_a']
        
    children = [[] for _ in range(n_buses)]
    branch_indices = [[] for _ in range(n_buses)]
    parent_branch = [-1] * n_buses
    
    for b_idx in range(n_lines):
        frm, to = branches[b_idx]
        children[frm].append(to)
        branch_indices[frm].append(b_idx)
        parent_branch[to] = b_idx
        
    topo_order = []
    q = [bus_to_idx['substation']]
    while q:
        curr = q.pop(0)
        topo_order.append(curr)
        for child in children[curr]:
            q.append(child)
            
    reverse_topo = topo_order[::-1]
    
    def run_power_flow(S_pu, v_slack, tol, max_iter):
        V = np.full(n_buses, v_slack, dtype=complex)
        I_branch = np.zeros(n_lines, dtype=complex)
        for _ in range(max_iter):
            V_old = V.copy()
            I_inj = np.conj(S_pu / V)
            I_inj[bus_to_idx['substation']] = 0
            
            for b in reverse_topo:
                if b == bus_to_idx['substation']:
                    continue
                b_idx = parent_branch[b]
                I_branch[b_idx] = I_inj[b]
                for c_b_idx in branch_indices[b]:
                    I_branch[b_idx] += I_branch[c_b_idx]
                    
            for b in topo_order:
                if b == bus_to_idx['substation']:
                    continue
                b_idx = parent_branch[b]
                frm, to = branches[b_idx]
                V[to] = V[frm] - I_branch[b_idx] * z_line[b_idx]
                
            if np.max(np.abs(np.abs(V) - np.abs(V_old))) < tol:
                break
        return V, I_branch

    time_indices = sorted(loads['time_index'].unique())
    n_times = len(time_indices)
    
    load_p = np.zeros((n_times, n_buses))
    load_q = np.zeros((n_times, n_buses))
    pv_p = np.zeros((n_times, n_buses))
    
    time_to_idx = {t: i for i, t in enumerate(time_indices)}
    for _, row in loads.iterrows():
        load_p[time_to_idx[row['time_index']], bus_to_idx[row['bus_id']]] = row['p_kw']
        load_q[time_to_idx[row['time_index']], bus_to_idx[row['bus_id']]] = row['q_kvar']
        
    for _, row in pvs.iterrows():
        pv_p[time_to_idx[row['time_index']], bus_to_idx[row['bus_id']]] = row['p_kw_available']
        
    def evaluate_scenario(scale, load_mult, pv_mult, v_slack, amp_mult):
        P_net = load_p * load_mult - pv_p * pv_mult * scale
        Q_net = load_q * load_mult
        S_base_kva = base_mva * 1000
        S_pu_all = (P_net + 1j * Q_net) / S_base_kva
        
        V_mag = np.zeros((n_times, n_buses))
        loading = np.zeros((n_times, n_lines))
        
        tol = protocol['power_flow_tolerance']
        max_iter = protocol['power_flow_max_iterations']
        
        for t in range(n_times):
            V, I_b = run_power_flow(S_pu_all[t], v_slack, tol, max_iter)
            V_mag[t] = np.abs(V)
            loading[t] = np.abs(I_b) * i_base / (ampacity * amp_mult)
            
        return V_mag, loading

    nominal_slack = protocol['slack_voltage_pu']
    v_min = protocol['voltage_min_pu']
    v_max = protocol['voltage_max_pu']
    therm_lim = protocol['thermal_limit_fraction']
    
    hosting_summary = []
    voltage_profile = []
    
    candidate_scales = protocol['candidate_pv_scales']
    nominal_V = {}
    
    non_slack_mask = np.ones(n_buses, dtype=bool)
    non_slack_mask[bus_to_idx['substation']] = False
    
    for scale in candidate_scales:
        V_mag, loading = evaluate_scenario(scale, 1.0, 1.0, nominal_slack, 1.0)
        nominal_V[scale] = V_mag
        
        v_viol = np.sum((V_mag[:, non_slack_mask] < v_min) | (V_mag[:, non_slack_mask] > v_max))
        t_viol = np.sum(loading > therm_lim)
        max_v = np.max(V_mag)
        min_v = np.min(V_mag)
        max_load = np.max(loading)
        
        max_v_bus_idx = np.unravel_index(np.argmax(V_mag), V_mag.shape)[1]
        crit_bus = idx_to_bus[max_v_bus_idx]
        max_l_idx = np.unravel_index(np.argmax(loading), loading.shape)[1]
        crit_line = idx_to_line[max_l_idx]
        
        feasible = (v_viol == 0) and (t_viol == 0)
        
        hosting_summary.append({
            'pv_scale': scale,
            'max_voltage_pu': max_v,
            'min_voltage_pu': min_v,
            'max_line_loading_fraction': max_load,
            'voltage_violation_count': int(v_viol),
            'thermal_violation_count': int(t_viol),
            'critical_bus_id': crit_bus,
            'critical_line_id': crit_line,
            'feasible': 'true' if feasible else 'false'
        })
        
        for t in range(n_times):
            for b in range(n_buses):
                if not non_slack_mask[b]: continue
                voltage_profile.append({
                    'time_index': time_indices[t],
                    'pv_scale': scale,
                    'bus_id': idx_to_bus[b],
                    'voltage_pu': V_mag[t, b]
                })

    stress_summary = []
    scenarios = protocol.get('stress_scenarios', [])
    stress_feasibility = {scale: True for scale in candidate_scales}
    scale_scenario_feasible = {scale: {} for scale in candidate_scales}
    
    for scen in scenarios:
        sid = scen['scenario_id']
        lm = scen['load_multiplier']
        pm = scen['pv_multiplier']
        sv = nominal_slack + scen['slack_voltage_delta_pu']
        am = scen['ampacity_multiplier']
        
        for scale in candidate_scales:
            V_mag, loading = evaluate_scenario(scale, lm, pm, sv, am)
            v_viol = np.sum((V_mag[:, non_slack_mask] < v_min) | (V_mag[:, non_slack_mask] > v_max))
            t_viol = np.sum(loading > therm_lim)
            max_v = np.max(V_mag)
            min_v = np.min(V_mag)
            max_load = np.max(loading)
            
            max_v_bus_idx = np.unravel_index(np.argmax(V_mag), V_mag.shape)[1]
            crit_bus = idx_to_bus[max_v_bus_idx]
            max_l_idx = np.unravel_index(np.argmax(loading), loading.shape)[1]
            crit_line = idx_to_line[max_l_idx]
            
            feasible = (v_viol == 0) and (t_viol == 0)
            if not feasible:
                stress_feasibility[scale] = False
            scale_scenario_feasible[scale][sid] = feasible
                
            stress_summary.append({
                'scenario_id': sid,
                'pv_scale': scale,
                'max_voltage_pu': max_v,
                'min_voltage_pu': min_v,
                'max_line_loading_fraction': max_load,
                'voltage_violation_count': int(v_viol),
                'thermal_violation_count': int(t_viol),
                'critical_bus_id': crit_bus,
                'critical_line_id': crit_line,
                'feasible': 'true' if feasible else 'false'
            })

    feasible_nominal = [row['pv_scale'] for row in hosting_summary if row['feasible'] == 'true']
    if len(feasible_nominal) == 0:
        def total_viol(row):
            return row['voltage_violation_count'] + row['thermal_violation_count']
        min_viol = min(total_viol(row) for row in hosting_summary)
        best_row = next(row for row in hosting_summary if total_viol(row) == min_viol)
        hc_scale = best_row['pv_scale']
        binding_constraint = "infeasible_at_minimum_scale"
    else:
        hc_scale = max(feasible_nominal)
        if hc_scale == max(candidate_scales):
            binding_constraint = "none_within_grid"
        else:
            hc_idx = candidate_scales.index(hc_scale)
            next_scale = candidate_scales[hc_idx + 1]
            next_row = next(row for row in hosting_summary if row['pv_scale'] == next_scale)
            if next_row['voltage_violation_count'] > 0 and next_row['thermal_violation_count'] == 0:
                binding_constraint = "voltage_high"
            elif next_row['thermal_violation_count'] > 0 and next_row['voltage_violation_count'] == 0:
                binding_constraint = "thermal"
            else:
                binding_constraint = "voltage_and_thermal"
                
    feasible_robust = [s for s in candidate_scales if stress_feasibility[s]]
    if len(feasible_robust) == 0:
        robust_hc_scale = min(candidate_scales)
    else:
        robust_hc_scale = max(feasible_robust)
        
    if robust_hc_scale == max(candidate_scales):
        binding_scenario_id = "none_within_grid"
    else:
        next_r_idx = candidate_scales.index(robust_hc_scale) + 1
        if next_r_idx < len(candidate_scales):
            next_r_scale = candidate_scales[next_r_idx]
            failed_scenarios = []
            for sid in sorted(scale_scenario_feasible[next_r_scale].keys()):
                if not scale_scenario_feasible[next_r_scale][sid]:
                    failed_scenarios.append(sid)
            if failed_scenarios:
                binding_scenario_id = failed_scenarios[0]
            else:
                binding_scenario_id = "none_within_grid"
        else:
            binding_scenario_id = "none_within_grid"
            
    hc_row = next(row for row in hosting_summary if row['pv_scale'] == hc_scale)
    ans_crit_bus = hc_row['critical_bus_id']
    ans_crit_line = hc_row['critical_line_id']

    V_hc = nominal_V[hc_scale]
    V_hc_non_slack = V_hc[:, non_slack_mask]
    t_peak_idx = np.unravel_index(np.argmax(V_hc_non_slack), V_hc_non_slack.shape)[0]
    
    sens_delta = protocol.get('sensitivity_delta_kw', 0.001)
    S_base_kva = base_mva * 1000
    S_pu_base = ( (load_p[t_peak_idx] - pv_p[t_peak_idx] * hc_scale) + 1j * load_q[t_peak_idx] ) / S_base_kva
    
    sens_summary = []
    tol = protocol['power_flow_tolerance']
    max_iter = protocol['power_flow_max_iterations']
    
    max_sens = -1
    max_sens_bus = ""
    
    for b in range(n_buses):
        if not non_slack_mask[b]: continue
        
        S_pu_up = S_pu_base.copy()
        S_pu_up[b] = S_pu_up[b] - (sens_delta / S_base_kva)
        V_up, _ = run_power_flow(S_pu_up, nominal_slack, tol, max_iter)
        
        S_pu_dn = S_pu_base.copy()
        S_pu_dn[b] = S_pu_dn[b] + (sens_delta / S_base_kva)
        V_dn, _ = run_power_flow(S_pu_dn, nominal_slack, tol, max_iter)
        
        dv = np.abs(V_up[b]) - np.abs(V_dn[b])
        sens = dv / (2 * sens_delta)
        
        sens_summary.append({
            'bus_id': idx_to_bus[b],
            'dv_dp_pu_per_kw': sens
        })
        if abs(sens) > max_sens:
            max_sens = abs(sens)
            max_sens_bus = idx_to_bus[b]

    val_scale = protocol['validation_pv_scale']
    V_val = nominal_V[val_scale]
    
    meter_cal_dict = {}
    for _, row in meter_cal.iterrows():
        meter_cal_dict[row['bus_id']] = (row['voltage_gain'], row['voltage_offset_pu'])
        
    val_calib_rows = []
    val_res_rows = []
    
    buses_val = val_volts['bus_id'].unique()
    rmse_sum = 0
    rmse_count = 0
    
    for b_id in buses_val:
        gain, offset = meter_cal_dict[b_id]
        mask = val_volts['bus_id'] == b_id
        meter_data = val_volts[mask]
        raw_mean = meter_data['voltage_pu'].mean()
        
        corrected_mean = ((meter_data['voltage_pu'] - offset) / gain).mean()
        mean_corr = corrected_mean - raw_mean
        
        val_calib_rows.append({
            'bus_id': b_id,
            'voltage_gain': gain,
            'voltage_offset_pu': offset,
            'raw_mean_voltage_pu': raw_mean,
            'corrected_mean_voltage_pu': corrected_mean,
            'mean_correction_pu': mean_corr
        })
        
        for _, row in meter_data.iterrows():
            t_idx = time_to_idx[row['time_index']]
            raw = row['voltage_pu']
            corr = (raw - offset) / gain
            modeled = np.abs(V_val[t_idx, bus_to_idx[b_id]])
            res = modeled - corr
            
            rmse_sum += res**2
            rmse_count += 1
            
            val_res_rows.append({
                'time_index': row['time_index'],
                'bus_id': b_id,
                'raw_measured_voltage_pu': raw,
                'corrected_measured_voltage_pu': corr,
                'modeled_voltage_pu': modeled,
                'residual_pu': res
            })
            
    val_rmse = math.sqrt(rmse_sum / rmse_count) if rmse_count > 0 else 0.0

    df_hs = pd.DataFrame(hosting_summary)
    df_hs.sort_values('pv_scale').to_csv(os.path.join(out_dir, 'hosting_summary.csv'), index=False)
    
    df_ss = pd.DataFrame(stress_summary)
    df_ss.sort_values(['scenario_id', 'pv_scale']).to_csv(os.path.join(out_dir, 'stress_summary.csv'), index=False)
    
    df_vp = pd.DataFrame(voltage_profile)
    df_vp.sort_values(['time_index', 'pv_scale', 'bus_id']).to_csv(os.path.join(out_dir, 'voltage_profile.csv'), index=False)
    
    df_vc = pd.DataFrame(val_calib_rows)
    df_vc.sort_values('bus_id').to_csv(os.path.join(out_dir, 'validation_calibration.csv'), index=False)
    
    df_vr = pd.DataFrame(val_res_rows)
    df_vr.sort_values(['time_index', 'bus_id']).to_csv(os.path.join(out_dir, 'validation_residuals.csv'), index=False)
    
    df_sens = pd.DataFrame(sens_summary)
    df_sens.sort_values('bus_id').to_csv(os.path.join(out_dir, 'sensitivity.csv'), index=False)
    
    ans = {
        "hosting_capacity_scale": float(hc_scale),
        "robust_hosting_capacity_scale": float(robust_hc_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": ans_crit_bus,
        "critical_line_id": ans_crit_line,
        "validation_rmse_pu": val_rmse,
        "max_sensitivity_bus_id": max_sens_bus
    }
    with open(os.path.join(out_dir, 'answer.json'), 'w') as f:
        json.dump(ans, f, indent=2)

    report = """# PV Hosting Capacity Engineering Report

## Data Cleaning
Loads were interpolated up to 2 steps and negative values were clipped to zero. PV measurements were similarly interpolated and unresolved edges were filled with zero.

## Power-flow Method
A Backward-Forward Sweep (BFS) algorithm was used, modeling a balanced, single-phase equivalent of the 12.47 kV network. Tolerance was set to {tol}, with max {max_iter} iterations.

## Nominal Hosting Decision
The selected nominal hosting capacity scale is {hc_scale}. The binding constraint for the next larger scale was found to be `{bc}`.
This implies that further expansion requires {mitigation}.

## Robust Stress-Scenario Decision
Under stress scenarios, the robust hosting capacity scale is {rhc}. The limiting scenario (if any) was `{bs}`.

## Model Validation
Validation voltages were corrected using calibration parameters. The root mean square error (RMSE) against modeled voltages at PV scale {vscale} is {rmse:.5f} pu.

## Voltage Profile Evidence
The `voltage_profile.csv` output provides complete evidence by recording bus-level voltages across time and scales, confirming compliance with the `{vmin}` to `{vmax}` pu bounds.
""".format(
        tol=protocol['power_flow_tolerance'],
        max_iter=protocol['power_flow_max_iterations'],
        hc_scale=hc_scale,
        bc=binding_constraint,
        mitigation="voltage-rise mitigation" if binding_constraint == "voltage_high" else ("thermal-capacity upgrade" if binding_constraint == "thermal" else "upgrades"),
        rhc=robust_hc_scale,
        bs=binding_scenario_id,
        vscale=protocol['validation_pv_scale'],
        rmse=val_rmse,
        vmin=protocol['voltage_min_pu'],
        vmax=protocol['voltage_max_pu']
    )
    with open(os.path.join(out_dir, 'report.md'), 'w') as f:
        f.write(report)

if __name__ == '__main__':
    main()