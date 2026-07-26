import argparse
import json
import os
import sys
import numpy as np
import pandas as pd

def read_data(data_dir):
    with open(os.path.join(data_dir, 'analysis_protocol.json')) as f:
        protocol = json.load(f)
    buses = pd.read_csv(os.path.join(data_dir, 'buses.csv'))
    lines = pd.read_csv(os.path.join(data_dir, 'lines.csv'))
    load = pd.read_csv(os.path.join(data_dir, 'load_measurements.csv'))
    pv = pd.read_csv(os.path.join(data_dir, 'pv_measurements.csv'))
    val = pd.read_csv(os.path.join(data_dir, 'validation_voltage.csv'))
    cal = pd.read_csv(os.path.join(data_dir, 'meter_calibration.csv'))
    return protocol, buses, lines, load, pv, val, cal

def validate_network(buses, lines):
    if buses['bus_id'].duplicated().any() or lines['line_id'].duplicated().any():
        sys.exit(1)
    for col in ['r_ohm_per_km', 'x_ohm_per_km', 'length_km', 'ampacity_a']:
        if not np.isfinite(lines[col]).all():
            sys.exit(1)
            
    bus_ids = set(buses['bus_id'])
    substation = buses.loc[buses['bus_type'] == 'slack', 'bus_id'].iloc[0]
    parents = {}
    for _, row in lines.iterrows():
        fb, tb = row['from_bus'], row['to_bus']
        if tb in parents: sys.exit(1)
        parents[tb] = fb
    if len(parents) != len(bus_ids) - 1: sys.exit(1)
    for b in bus_ids:
        if b == substation: continue
        curr, visited = b, set()
        while curr in parents:
            if curr in visited: sys.exit(1)
            visited.add(curr)
            curr = parents[curr]
        if curr != substation: sys.exit(1)

def clean_data(load, pv, protocol):
    limit = protocol['cleaning']['interpolate_limit_steps']
    load = load.sort_values(['bus_id', 'time_index']).copy()
    load['p_kw'] = load.groupby('bus_id', group_keys=False)['p_kw'].apply(
        lambda x: x.interpolate(method='linear', limit=limit, limit_area='inside'))
    load['q_kvar'] = load.groupby('bus_id', group_keys=False)['q_kvar'].apply(
        lambda x: x.interpolate(method='linear', limit=limit, limit_area='inside'))
    if protocol['cleaning']['negative_load_action'] == 'clip_to_zero':
        load['p_kw'] = load['p_kw'].clip(lower=0)
        load['q_kvar'] = load['q_kvar'].clip(lower=0)
        
    pv = pv.sort_values(['bus_id', 'time_index']).copy()
    pv['p_kw_available'] = pv.groupby('bus_id', group_keys=False)['p_kw_available'].apply(
        lambda x: x.interpolate(method='linear', limit=limit, limit_area='inside'))
    pv['p_kw_available'] = pv['p_kw_available'].fillna(0)
    
    if not np.isfinite(load['p_kw']).all() or not np.isfinite(load['q_kvar']).all() or not np.isfinite(pv['p_kw_available']).all():
        sys.exit(1)
    return load, pv

def solve_pf(Net_S, Z_line, parents, children, order, slack_V, max_iter, tol):
    N, T = Net_S.shape
    V = np.ones((N, T), dtype=complex) * slack_V
    I_branch = np.zeros((N, T), dtype=complex)
    for _ in range(max_iter):
        V_old = V.copy()
        I_inj = np.conj(Net_S / V)
        I_branch.fill(0)
        for b in reversed(order):
            if b == 0: continue
            I_branch[b] += I_inj[b]
            for c in children[b]: I_branch[b] += I_branch[c]
        for b in order:
            if b == 0: continue
            V[b] = V[parents[b]] - I_branch[b] * Z_line[b]
        if np.max(np.abs(np.abs(V) - np.abs(V_old))) <= tol:
            break
    return V, I_branch

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    args = parser.parse_args()
    os.makedirs(args.output_dir, exist_ok=True)
    
    try:
        data = read_data(args.data_dir)
        protocol, buses, lines, load_meas, pv_meas, val, cal = data
    except Exception:
        sys.exit(1)
        
    validate_network(buses, lines)
    load_clean, pv_clean = clean_data(load_meas, pv_meas, protocol)
    
    # Save cleaned load
    load_clean.to_csv(os.path.join(args.output_dir, 'cleaned_load.csv'), index=False)
    
    # Prepare network arrays
    substation = buses.loc[buses['bus_type'] == 'slack', 'bus_id'].iloc[0]
    bus_ids = [substation] + list(buses[buses['bus_id'] != substation]['bus_id'].sort_values())
    bus2idx = {b: i for i, b in enumerate(bus_ids)}
    
    N = len(bus_ids)
    parents = np.zeros(N, dtype=int)
    Z_line = np.zeros(N, dtype=complex)
    ampacity = np.zeros(N, dtype=float)
    line_ids = [None] * N
    children = {i: [] for i in range(N)}
    
    base_mva = protocol['base_mva']
    Z_base = 12.47**2 / base_mva
    I_base = (base_mva * 1000) / (np.sqrt(3) * 12.47)
    
    for _, row in lines.iterrows():
        fb, tb = bus2idx[row['from_bus']], bus2idx[row['to_bus']]
        parents[tb] = fb
        children[fb].append(tb)
        Z_line[tb] = (row['r_ohm_per_km'] * row['length_km'] + 1j * row['x_ohm_per_km'] * row['length_km']) / Z_base
        ampacity[tb] = row['ampacity_a']
        line_ids[tb] = row['line_id']
        
    order = [0]
    queue = [0]
    while queue:
        curr = queue.pop(0)
        for c in children[curr]:
            order.append(c)
            queue.append(c)
            
    time_indices = sorted(load_clean['time_index'].unique())
    T = len(time_indices)
    time2idx = {t: i for i, t in enumerate(time_indices)}
    
    P_load = np.zeros((N, T))
    Q_load = np.zeros((N, T))
    P_pv_avail = np.zeros((N, T))
    
    for _, row in load_clean.iterrows():
        b, t = bus2idx[row['bus_id']], time2idx[row['time_index']]
        P_load[b, t] = row['p_kw']
        Q_load[b, t] = row['q_kvar']
        
    for _, row in pv_clean.iterrows():
        b, t = bus2idx[row['bus_id']], time2idx[row['time_index']]
        P_pv_avail[b, t] = row['p_kw_available']
        
    max_iter = protocol['power_flow_max_iterations']
    tol = protocol['power_flow_tolerance']
    v_min = protocol['voltage_min_pu']
    v_max = protocol['voltage_max_pu']
    th_limit = protocol['thermal_limit_fraction']
    
    # helper for one run
    def evaluate_scenario(scale, l_mult=1.0, pv_mult=1.0, v_delta=0.0, a_mult=1.0):
        P_net = P_load * l_mult - P_pv_avail * scale * pv_mult
        Q_net = Q_load * l_mult
        Net_S = (P_net + 1j * Q_net) / (base_mva * 1000)
        slack_V = protocol['slack_voltage_pu'] + v_delta
        
        V, I_br = solve_pf(Net_S, Z_line, parents, children, order, slack_V, max_iter, tol)
        
        V_mag = np.abs(V)
        # line loading fraction
        # I_br is per unit. actual current = abs(I_br) * I_base
        # loading = actual_current / (ampacity * a_mult)
        load_frac = np.zeros((N, T))
        for b in range(1, N):
            load_frac[b] = np.abs(I_br[b]) * I_base / (ampacity[b] * a_mult)
            
        return V_mag, load_frac

    print("Setup done. Ready to solve.")

    hc_results = []
    voltage_profiles = []
    
    candidates = protocol['candidate_pv_scales']
    candidates.sort() # ensure sorted
    
    for scale in candidates:
        V_mag, load_frac = evaluate_scenario(scale)
        
        # save voltage profile for non-slack buses
        for b in range(1, N):
            for t in range(T):
                voltage_profiles.append({
                    'time_index': time_indices[t],
                    'pv_scale': scale,
                    'bus_id': bus_ids[b],
                    'voltage_pu': V_mag[b, t]
                })
                
        # metrics
        V_mag_non_slack = V_mag[1:]
        load_frac_non_slack = load_frac[1:]
        
        max_v = np.max(V_mag_non_slack)
        min_v = np.min(V_mag_non_slack)
        max_lf = np.max(load_frac_non_slack)
        
        v_viol_count = np.sum((V_mag_non_slack < v_min) | (V_mag_non_slack > v_max))
        t_viol_count = np.sum(load_frac_non_slack > th_limit)
        
        # critical bus/line
        crit_b_idx = np.unravel_index(np.argmax(V_mag_non_slack), V_mag_non_slack.shape)[0] + 1
        crit_l_idx = np.unravel_index(np.argmax(load_frac_non_slack), load_frac_non_slack.shape)[0] + 1
        
        feasible = bool(v_viol_count == 0 and t_viol_count == 0)
        
        hc_results.append({
            'pv_scale': scale,
            'max_voltage_pu': max_v,
            'min_voltage_pu': min_v,
            'max_line_loading_fraction': max_lf,
            'voltage_violation_count': int(v_viol_count),
            'thermal_violation_count': int(t_viol_count),
            'critical_bus_id': bus_ids[crit_b_idx],
            'critical_line_id': line_ids[crit_l_idx],
            'feasible': feasible
        })

    hc_df = pd.DataFrame(hc_results)
    hc_df['feasible'] = hc_df['feasible'].astype(str).str.lower()
    hc_df.to_csv(os.path.join(args.output_dir, 'hosting_summary.csv'), index=False)
    
    vp_df = pd.DataFrame(voltage_profiles)
    vp_df.sort_values(['time_index', 'pv_scale', 'bus_id']).to_csv(os.path.join(args.output_dir, 'voltage_profile.csv'), index=False)

    print("Hosting capacity done.")

    # HC selection logic
    feasible_hc = [r for r in hc_results if r['feasible']]
    if not feasible_hc:
        best_cand = min(hc_results, key=lambda x: (x['voltage_violation_count'] + x['thermal_violation_count'], x['pv_scale']))
        sel_scale = best_cand['pv_scale']
        binding_constraint = 'infeasible_at_minimum_scale'
    else:
        sel_cand = max(feasible_hc, key=lambda x: x['pv_scale'])
        sel_scale = sel_cand['pv_scale']
        idx = [r['pv_scale'] for r in hc_results].index(sel_scale)
        if idx == len(hc_results) - 1:
            binding_constraint = 'none_within_grid'
        else:
            next_cand = hc_results[idx + 1]
            v_fail = next_cand['voltage_violation_count'] > 0
            t_fail = next_cand['thermal_violation_count'] > 0
            if v_fail and t_fail: binding_constraint = 'voltage_and_thermal'
            elif v_fail: binding_constraint = 'voltage_high'
            elif t_fail: binding_constraint = 'thermal'
            else: binding_constraint = 'voltage_high' # fallback

    sel_crit_bus = next(r['critical_bus_id'] for r in hc_results if r['pv_scale'] == sel_scale)
    sel_crit_line = next(r['critical_line_id'] for r in hc_results if r['pv_scale'] == sel_scale)

    print("HC selection done.")

    stress_results = []
    scenarios = protocol['stress_scenarios']
    # keep track of robustness
    robust_feasibility = {scale: True for scale in candidates}
    
    for scen in scenarios:
        sid = scen['scenario_id']
        l_m = scen['load_multiplier']
        pv_m = scen['pv_multiplier']
        v_d = scen['slack_voltage_delta_pu']
        a_m = scen['ampacity_multiplier']
        
        for scale in candidates:
            V_mag, load_frac = evaluate_scenario(scale, l_m, pv_m, v_d, a_m)
            V_mag_non_slack = V_mag[1:]
            load_frac_non_slack = load_frac[1:]
            
            v_viol = np.sum((V_mag_non_slack < v_min) | (V_mag_non_slack > v_max))
            t_viol = np.sum(load_frac_non_slack > th_limit)
            
            crit_b = np.unravel_index(np.argmax(V_mag_non_slack), V_mag_non_slack.shape)[0] + 1
            crit_l = np.unravel_index(np.argmax(load_frac_non_slack), load_frac_non_slack.shape)[0] + 1
            
            feasible = bool(v_viol == 0 and t_viol == 0)
            if not feasible:
                robust_feasibility[scale] = False
                
            stress_results.append({
                'scenario_id': sid,
                'pv_scale': scale,
                'max_voltage_pu': np.max(V_mag_non_slack),
                'min_voltage_pu': np.min(V_mag_non_slack),
                'max_line_loading_fraction': np.max(load_frac_non_slack),
                'voltage_violation_count': int(v_viol),
                'thermal_violation_count': int(t_viol),
                'critical_bus_id': bus_ids[crit_b],
                'critical_line_id': line_ids[crit_l],
                'feasible': feasible
            })
            
    stress_df = pd.DataFrame(stress_results)
    stress_df['feasible'] = stress_df['feasible'].astype(str).str.lower()
    stress_df.sort_values(['scenario_id', 'pv_scale']).to_csv(os.path.join(args.output_dir, 'stress_summary.csv'), index=False)

    robust_feasible_scales = [s for s in candidates if robust_feasibility[s]]
    if not robust_feasible_scales:
        robust_scale = min(candidates)
    else:
        robust_scale = max(robust_feasible_scales)
        
    binding_scen = 'none_within_grid'
    idx = candidates.index(robust_scale)
    if idx < len(candidates) - 1:
        next_s = candidates[idx + 1]
        # find the first scenario (ordered lexicographically) that makes next_s infeasible
        failing_scens = [r['scenario_id'] for r in stress_results if r['pv_scale'] == next_s and not r['feasible']]
        if failing_scens:
            failing_scens.sort()
            binding_scen = failing_scens[0]

    # Sensitivity
    # At the hosting-capacity scale's peak-voltage time step
    # find peak time step at sel_scale (nominal)
    V_mag_sel, _ = evaluate_scenario(sel_scale)
    # peak-voltage time step across all non-slack buses
    V_mag_sel_non_slack = V_mag_sel[1:]
    peak_t_idx = np.unravel_index(np.argmax(V_mag_sel_non_slack), V_mag_sel_non_slack.shape)[1]
    
    delta_kw = protocol.get('sensitivity_delta_kw', 0.001)
    delta_pu = delta_kw / (base_mva * 1000)
    
    sens_results = []
    
    # base condition for peak_t_idx
    slack_V = protocol['slack_voltage_pu']
    P_base = P_load[:, peak_t_idx] - P_pv_avail[:, peak_t_idx] * sel_scale
    Q_base = Q_load[:, peak_t_idx]
    Net_S_base = (P_base + 1j * Q_base) / (base_mva * 1000)
    
    # we need to perturb net real power injection. 
    # injection = -load. So +delta_kw injection means -delta_kw load.
    
    for b in range(1, N):
        # +delta
        Net_S_plus = Net_S_base.copy()
        Net_S_plus[b] -= delta_pu # net S load decreases
        V_plus, _ = solve_pf(Net_S_plus[:, None], Z_line, parents, children, order, slack_V, max_iter, tol)
        
        # -delta
        Net_S_minus = Net_S_base.copy()
        Net_S_minus[b] += delta_pu
        V_minus, _ = solve_pf(Net_S_minus[:, None], Z_line, parents, children, order, slack_V, max_iter, tol)
        
        dv_dp = (np.abs(V_plus[b, 0]) - np.abs(V_minus[b, 0])) / (2 * delta_kw)
        sens_results.append({
            'bus_id': bus_ids[b],
            'dv_dp_pu_per_kw': dv_dp
        })
        
    sens_df = pd.DataFrame(sens_results).sort_values('bus_id')
    sens_df.to_csv(os.path.join(args.output_dir, 'sensitivity.csv'), index=False)
    
    max_sens_bus = sens_df.loc[sens_df['dv_dp_pu_per_kw'].abs().idxmax(), 'bus_id']

    # Validation & Calibration
    val_scale = protocol['validation_pv_scale']
    V_mag_val, _ = evaluate_scenario(val_scale)
    
    # meter calibration
    cal_dict = cal.set_index('bus_id').to_dict('index')
    
    val_res = []
    
    # validation groups for calibration summary
    val_groups = {b: [] for b in cal_dict.keys()}
    
    for _, row in val.iterrows():
        b = row['bus_id']
        t_idx = time2idx[row['time_index']]
        raw_v = row['voltage_pu']
        
        c_info = cal_dict[b]
        corr_v = (raw_v - c_info['voltage_offset_pu']) / c_info['voltage_gain']
        
        b_idx = bus2idx[b]
        mod_v = V_mag_val[b_idx, t_idx]
        resid = mod_v - corr_v
        
        val_res.append({
            'time_index': row['time_index'],
            'bus_id': b,
            'raw_measured_voltage_pu': raw_v,
            'corrected_measured_voltage_pu': corr_v,
            'modeled_voltage_pu': mod_v,
            'residual_pu': resid
        })
        val_groups[b].append((raw_v, corr_v))
        
    val_res_df = pd.DataFrame(val_res).sort_values(['time_index', 'bus_id'])
    val_res_df.to_csv(os.path.join(args.output_dir, 'validation_residuals.csv'), index=False)
    
    rmse = np.sqrt(np.mean(val_res_df['residual_pu']**2))
    
    cal_res = []
    for b in sorted(cal_dict.keys()):
        raw_vs, corr_vs = zip(*val_groups[b])
        m_raw = np.mean(raw_vs)
        m_corr = np.mean(corr_vs)
        cal_res.append({
            'bus_id': b,
            'voltage_gain': cal_dict[b]['voltage_gain'],
            'voltage_offset_pu': cal_dict[b]['voltage_offset_pu'],
            'raw_mean_voltage_pu': m_raw,
            'corrected_mean_voltage_pu': m_corr,
            'mean_correction_pu': m_corr - m_raw
        })
        
    cal_res_df = pd.DataFrame(cal_res)
    cal_res_df.to_csv(os.path.join(args.output_dir, 'validation_calibration.csv'), index=False)
    
    answer = {
        "hosting_capacity_scale": float(sel_scale),
        "robust_hosting_capacity_scale": float(robust_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scen,
        "critical_bus_id": sel_crit_bus,
        "critical_line_id": sel_crit_line,
        "validation_rmse_pu": float(rmse),
        "max_sensitivity_bus_id": max_sens_bus
    }
    
    with open(os.path.join(args.output_dir, 'answer.json'), 'w') as f:
        json.dump(answer, f, indent=2)

if __name__ == "__main__":
    main()
