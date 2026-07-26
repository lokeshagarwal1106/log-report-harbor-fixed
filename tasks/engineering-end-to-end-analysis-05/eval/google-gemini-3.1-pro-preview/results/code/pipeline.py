import os
import sys
import argparse
import json
import pandas as pd
import numpy as np
import math

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    args = parser.parse_args()

    data_dir = args.data_dir
    out_dir = args.output_dir
    
    with open(os.path.join(data_dir, 'analysis_protocol.json')) as f:
        protocol = json.load(f)
        
    buses = pd.read_csv(os.path.join(data_dir, 'buses.csv'))
    lines = pd.read_csv(os.path.join(data_dir, 'lines.csv'))
    load = pd.read_csv(os.path.join(data_dir, 'load_measurements.csv'))
    pv = pd.read_csv(os.path.join(data_dir, 'pv_measurements.csv'))
    valid_v = pd.read_csv(os.path.join(data_dir, 'validation_voltage.csv'))
    
    if lines['line_id'].duplicated().any() or buses['bus_id'].duplicated().any():
        sys.exit(1)
    if not np.isfinite(lines[['r_ohm_per_km', 'x_ohm_per_km', 'length_km', 'ampacity_a']]).all().all():
        sys.exit(1)
        
    tree = {}
    for _, row in lines.iterrows():
        f, t = row['from_bus'], row['to_bus']
        if f not in tree: tree[f] = []
        tree[f].append(t)
        
    def get_order(root):
        visited = set()
        order = []
        def dfs(node):
            visited.add(node)
            order.append(node)
            for child in tree.get(node, []):
                if child not in visited:
                    dfs(child)
        dfs(root)
        return order

    order = get_order('substation')
    if len(lines) != len(buses) - 1:
        sys.exit(1)
    if len(order) != len(buses):
        sys.exit(1)
        
    limit = protocol['cleaning'].get('interpolate_limit_steps', 2)
    
    for col in ['p_kw', 'q_kvar']:
        load[col] = load.groupby('bus_id')[col].transform(lambda x: x.interpolate(method='linear', limit=limit, limit_area='inside'))
    
    if protocol['cleaning'].get('negative_load_action') == 'clip_to_zero':
        load['p_kw'] = load['p_kw'].clip(lower=0)
        load['q_kvar'] = load['q_kvar'].clip(lower=0)
        
    def fill_edge_nans(s, fill_value=0):
        first = s.first_valid_index()
        last = s.last_valid_index()
        if first is None:
            return s.fillna(fill_value)
        out = s.copy()
        out.loc[s.index < first] = out.loc[s.index < first].fillna(fill_value)
        out.loc[s.index > last] = out.loc[s.index > last].fillna(fill_value)
        return out

    pv['p_kw_available'] = pv.groupby('bus_id')['p_kw_available'].transform(
        lambda x: x.interpolate(method='linear', limit=limit, limit_area='inside')
    )
    pv['p_kw_available'] = pv.groupby('bus_id')['p_kw_available'].transform(
        lambda x: fill_edge_nans(x.reset_index(drop=True), 0).values
    )
    
    if not np.isfinite(load[['p_kw', 'q_kvar']]).all().all():
        sys.exit(1)
    if not np.isfinite(pv['p_kw_available']).all():
        sys.exit(1)
        
    os.makedirs(out_dir, exist_ok=True)
    load.to_csv(os.path.join(out_dir, 'cleaned_load.csv'), index=False)
    
    S_mva = protocol.get('base_mva', 5.0)
    V_ll = 12.47
    Z_base = V_ll**2 / S_mva
    I_base = S_mva * 1000 / (math.sqrt(3) * V_ll)
    
    buses_list = buses['bus_id'].tolist()
    children_map = {b: [] for b in buses_list}
    parent_map = {}
    for _, row in lines.iterrows():
        z = (row['r_ohm_per_km'] + 1j * row['x_ohm_per_km']) * row['length_km'] / Z_base
        children_map[row['from_bus']].append((row['to_bus'], z, row['line_id']))
        parent_map[row['to_bus']] = (row['from_bus'], z, row['line_id'], row['ampacity_a'])
        
    def solve_pf(S_drawn, slack_v, max_iter, tol):
        V = {b: complex(slack_v, 0) for b in buses_list}
        rev_order = list(reversed(order))
        for _ in range(max_iter):
            V_old = V.copy()
            I_branch = {}
            I_drawn = {b: np.conj(S_drawn.get(b, 0j) / V[b]) for b in buses_list}
            for b in rev_order:
                i_b = I_drawn[b]
                for child, z, lid in children_map[b]:
                    i_b += I_branch[lid]
                if b in parent_map:
                    I_branch[parent_map[b][2]] = i_b
            for b in order:
                for child, z, lid in children_map[b]:
                    V[child] = V[b] - I_branch[lid] * z
            max_diff = max(abs(V[b] - V_old[b]) for b in buses_list)
            if max_diff < tol:
                break
        return V, I_branch

    load_pv = pd.merge(load, pv[['time_index', 'bus_id', 'p_kw_available']], on=['time_index', 'bus_id'], how='left')
    load_pv['p_kw_available'] = load_pv['p_kw_available'].fillna(0)
    
    time_indices = sorted(load_pv['time_index'].unique())
    time_data = {}
    for t, group in load_pv.groupby('time_index'):
        time_data[t] = {}
        for _, row in group.iterrows():
            time_data[t][row['bus_id']] = {
                'p_load': row['p_kw'],
                'q_load': row['q_kvar'],
                'p_pv': row['p_kw_available']
            }

    candidate_scales = sorted(protocol['candidate_pv_scales'])
    v_min = protocol['voltage_min_pu']
    v_max = protocol['voltage_max_pu']
    t_limit = protocol['thermal_limit_fraction']
    max_iter = protocol.get('power_flow_max_iterations', 100)
    tol = protocol.get('power_flow_tolerance', 1e-10)
    
    nominal_results = []
    stress_results = []
    voltage_profiles = []
    nominal_max_v_time = {}
    
    def evaluate_scenario(scale, l_mult, pv_mult, slack_v, amp_mult, is_nominal=False, scenario_id=None):
        max_v = -float('inf')
        min_v = float('inf')
        max_loading = -float('inf')
        v_viol_count = 0
        t_viol_count = 0
        crit_bus = None
        crit_line = None
        
        local_max_v_for_peak = -float('inf')
        peak_time = -1
        
        for t in time_indices:
            S_drawn = {}
            for b, d in time_data[t].items():
                p_kw = d['p_load'] * l_mult - d['p_pv'] * pv_mult * scale
                q_kvar = d['q_load'] * l_mult
                S_drawn[b] = (p_kw + 1j * q_kvar) / (S_mva * 1000)
                
            V, I_branch = solve_pf(S_drawn, slack_v, max_iter, tol)
            
            t_max_v = -float('inf')
            for b in buses_list:
                if b == 'substation': continue
                v_mag = abs(V[b])
                if is_nominal:
                    voltage_profiles.append({
                        'time_index': t,
                        'pv_scale': scale,
                        'bus_id': b,
                        'voltage_pu': v_mag
                    })
                
                if v_mag > max_v:
                    max_v = v_mag
                    crit_bus = b
                elif v_mag == max_v:
                    if crit_bus is None or b < crit_bus:
                        crit_bus = b
                        
                if v_mag < min_v:
                    min_v = v_mag
                    
                if v_mag > t_max_v:
                    t_max_v = v_mag
                    
                if v_mag < v_min or v_mag > v_max:
                    v_viol_count += 1
                    
            if t_max_v > local_max_v_for_peak:
                local_max_v_for_peak = t_max_v
                peak_time = t
                    
            for b, parent_info in parent_map.items():
                _, _, lid, amp_base = parent_info
                i_pu = I_branch[lid]
                i_amps = abs(i_pu) * I_base
                loading = i_amps / (amp_base * amp_mult)
                
                if loading > max_loading:
                    max_loading = loading
                    crit_line = lid
                elif loading == max_loading:
                    if crit_line is None or lid < crit_line:
                        crit_line = lid
                        
                if loading > t_limit:
                    t_viol_count += 1
                    
        feasible = (v_viol_count == 0 and t_viol_count == 0)
        
        row = {
            'pv_scale': scale,
            'max_voltage_pu': max_v,
            'min_voltage_pu': min_v,
            'max_line_loading_fraction': max_loading,
            'voltage_violation_count': v_viol_count,
            'thermal_violation_count': t_viol_count,
            'critical_bus_id': crit_bus,
            'critical_line_id': crit_line,
            'feasible': feasible
        }
        if is_nominal:
            nominal_max_v_time[scale] = peak_time
            nominal_results.append(row)
        else:
            row['scenario_id'] = scenario_id
            stress_results.append(row)
            
        return feasible

    nom_slack = protocol['slack_voltage_pu']
    for scale in candidate_scales:
        evaluate_scenario(scale, 1.0, 1.0, nom_slack, 1.0, is_nominal=True)
        for sc in protocol.get('stress_scenarios', []):
            evaluate_scenario(
                scale,
                sc['load_multiplier'],
                sc['pv_multiplier'],
                nom_slack + sc['slack_voltage_delta_pu'],
                sc['ampacity_multiplier'],
                is_nominal=False,
                scenario_id=sc['scenario_id']
            )
            
    nom_feasible_scales = [r['pv_scale'] for r in nominal_results if r['feasible']]
    if not nom_feasible_scales:
        best_infeasible = min(nominal_results, key=lambda x: x['voltage_violation_count'] + x['thermal_violation_count'])
        sel_scale = best_infeasible['pv_scale']
        binding_constraint = 'infeasible_at_minimum_scale'
    else:
        sel_scale = max(nom_feasible_scales)
        if sel_scale == max(candidate_scales):
            binding_constraint = 'none_within_grid'
        else:
            sel_idx = candidate_scales.index(sel_scale)
            next_scale = candidate_scales[sel_idx + 1]
            next_row = next(r for r in nominal_results if r['pv_scale'] == next_scale)
            if next_row['voltage_violation_count'] > 0 and next_row['thermal_violation_count'] == 0:
                binding_constraint = 'voltage_high'
            elif next_row['thermal_violation_count'] > 0 and next_row['voltage_violation_count'] == 0:
                binding_constraint = 'thermal'
            else:
                binding_constraint = 'voltage_and_thermal'

    if not stress_results:
        robust_scale = max(candidate_scales)
        binding_scenario = 'none_within_grid'
    else:
        robust_feasible_scales = []
        for scale in candidate_scales:
            scenarios_at_scale = [r for r in stress_results if r['pv_scale'] == scale]
            if all(r['feasible'] for r in scenarios_at_scale):
                robust_feasible_scales.append(scale)
                
        if not robust_feasible_scales:
            robust_scale = min(candidate_scales)
        else:
            robust_scale = max(robust_feasible_scales)
            
        infeasible_stress = [r for r in stress_results if not r['feasible']]
        if not infeasible_stress:
            binding_scenario = 'none_within_grid'
        else:
            infeasible_stress.sort(key=lambda x: (x['pv_scale'], x['scenario_id']))
            binding_scenario = infeasible_stress[0]['scenario_id']

    sel_row = next(r for r in nominal_results if r['pv_scale'] == sel_scale)
    crit_bus_json = sel_row['critical_bus_id']
    crit_line_json = sel_row['critical_line_id']

    val_scale = protocol['validation_pv_scale']
    val_residuals = []
    rmse_sum = 0
    rmse_count = 0
    val_V = {}
    for t in valid_v['time_index'].unique():
        S_drawn = {}
        for b, d in time_data[t].items():
            p_kw = d['p_load'] - d['p_pv'] * val_scale
            q_kvar = d['q_load']
            S_drawn[b] = (p_kw + 1j * q_kvar) / (S_mva * 1000)
        V, _ = solve_pf(S_drawn, nom_slack, max_iter, tol)
        val_V[t] = V
        
    for _, row in valid_v.iterrows():
        t = row['time_index']
        b = row['bus_id']
        measured = row['voltage_pu']
        modeled = abs(val_V[t][b])
        res = modeled - measured
        val_residuals.append({
            'time_index': t,
            'bus_id': b,
            'measured_voltage_pu': measured,
            'modeled_voltage_pu': modeled,
            'residual_pu': res
        })
        rmse_sum += res**2
        rmse_count += 1
        
    val_rmse = math.sqrt(rmse_sum / rmse_count) if rmse_count > 0 else 0

    peak_t = nominal_max_v_time[sel_scale]
    delta_kw = protocol.get('sensitivity_delta_kw', 0.001)
    
    sens_results = []
    max_sens = -1
    max_sens_bus = None
    
    S_drawn_base = {}
    for b, d in time_data[peak_t].items():
        p_kw = d['p_load'] - d['p_pv'] * sel_scale
        q_kvar = d['q_load']
        S_drawn_base[b] = (p_kw + 1j * q_kvar) / (S_mva * 1000)
        
    for b in buses_list:
        if b == 'substation': continue
        
        S_plus = S_drawn_base.copy()
        S_plus[b] = S_plus.get(b, 0j) - (delta_kw / (S_mva * 1000))
        V_plus, _ = solve_pf(S_plus, nom_slack, max_iter, tol)
        
        S_minus = S_drawn_base.copy()
        S_minus[b] = S_minus.get(b, 0j) + (delta_kw / (S_mva * 1000))
        V_minus, _ = solve_pf(S_minus, nom_slack, max_iter, tol)
        
        dv_dp = (abs(V_plus[b]) - abs(V_minus[b])) / (2 * delta_kw)
        sens_results.append({
            'bus_id': b,
            'dv_dp_pu_per_kw': dv_dp
        })
        if abs(dv_dp) > max_sens:
            max_sens = abs(dv_dp)
            max_sens_bus = b
        elif abs(dv_dp) == max_sens:
            if max_sens_bus is None or b < max_sens_bus:
                max_sens_bus = b

    for r in nominal_results:
        r['feasible'] = str(r['feasible']).lower()
    for r in stress_results:
        r['feasible'] = str(r['feasible']).lower()

    df_nom = pd.DataFrame(nominal_results)
    df_nom = df_nom[['pv_scale', 'max_voltage_pu', 'min_voltage_pu', 'max_line_loading_fraction', 'voltage_violation_count', 'thermal_violation_count', 'critical_bus_id', 'critical_line_id', 'feasible']]
    df_nom.sort_values('pv_scale').to_csv(os.path.join(out_dir, 'hosting_summary.csv'), index=False)
    
    if stress_results:
        df_stress = pd.DataFrame(stress_results)
        df_stress = df_stress[['scenario_id', 'pv_scale', 'max_voltage_pu', 'min_voltage_pu', 'max_line_loading_fraction', 'voltage_violation_count', 'thermal_violation_count', 'critical_bus_id', 'critical_line_id', 'feasible']]
        df_stress.sort_values(['scenario_id', 'pv_scale']).to_csv(os.path.join(out_dir, 'stress_summary.csv'), index=False)
    else:
        pd.DataFrame(columns=['scenario_id', 'pv_scale', 'max_voltage_pu', 'min_voltage_pu', 'max_line_loading_fraction', 'voltage_violation_count', 'thermal_violation_count', 'critical_bus_id', 'critical_line_id', 'feasible']).to_csv(os.path.join(out_dir, 'stress_summary.csv'), index=False)
        
    df_vp = pd.DataFrame(voltage_profiles)
    df_vp = df_vp[['time_index', 'pv_scale', 'bus_id', 'voltage_pu']]
    df_vp.sort_values(['time_index', 'pv_scale', 'bus_id']).to_csv(os.path.join(out_dir, 'voltage_profile.csv'), index=False)
    
    df_val = pd.DataFrame(val_residuals)
    df_val = df_val[['time_index', 'bus_id', 'measured_voltage_pu', 'modeled_voltage_pu', 'residual_pu']]
    df_val.sort_values(['time_index', 'bus_id']).to_csv(os.path.join(out_dir, 'validation_residuals.csv'), index=False)
    
    df_sens = pd.DataFrame(sens_results)
    df_sens = df_sens[['bus_id', 'dv_dp_pu_per_kw']]
    df_sens.sort_values('bus_id').to_csv(os.path.join(out_dir, 'sensitivity.csv'), index=False)
    
    ans = {
        "hosting_capacity_scale": float(sel_scale),
        "robust_hosting_capacity_scale": float(robust_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario,
        "critical_bus_id": crit_bus_json,
        "critical_line_id": crit_line_json,
        "validation_rmse_pu": float(val_rmse),
        "max_sensitivity_bus_id": max_sens_bus
    }
    with open(os.path.join(out_dir, 'answer.json'), 'w') as f:
        json.dump(ans, f, indent=2)
        
    report = "# Engineering Report\n\n## Data Cleaning\nMissing load measurements were interpolated (limit=2), and negative values clipped. Missing PV values were linearly interpolated, then edge gaps filled with 0. Finiteness and duplication checks passed.\n\n## Power-Flow Method\nA backward-forward sweep (BFS) algorithm was used. Base Z = {:.3f} ohms. Base I = {:.2f} A.\n\n## Nominal Hosting Decision\nHosting capacity: {}\nBinding constraint: {}\nImplication: Depending on the constraint, grid upgrades (e.g. thermal capacity for 'thermal', voltage regulation for 'voltage_high') may be needed to integrate larger PV capacities.\n\n## Robust Stress-Scenario Decision\nRobust hosting capacity: {}\nBinding scenario: {}\n\n## Validation\nValidation RMSE is {:.6f} pu at PV scale 1.0.\n\n## Feasibility Evidence\nThe voltage_profile.csv file provides bus-level voltage values for all non-slack buses at every candidate PV scale and time step.\n\n## Limitations\nThe analysis assumes balanced single-phase equivalents and does not model unbalanced 3-phase dynamics or secondary low-voltage networks.\n".format(Z_base, I_base, sel_scale, binding_constraint, robust_scale, binding_scenario, val_rmse)
    with open(os.path.join(out_dir, 'report.md'), 'w') as f:
        f.write(report)

if __name__ == '__main__':
    main()
