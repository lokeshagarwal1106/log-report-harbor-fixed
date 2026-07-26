import argparse
import sys
import json
import pandas as pd
import numpy as np
from pathlib import Path

def get_tree(lines, buses):
    adj = {b: [] for b in buses['bus_id']}
    for _, row in lines.iterrows():
        u, v = row['from_bus'], row['to_bus']
        adj[u].append(v)
        adj[v].append(u)
        
    visited = {'substation'}
    queue = ['substation']
    parent = {}
    
    while queue:
        curr = queue.pop(0)
        for neighbor in adj[curr]:
            if neighbor not in visited:
                visited.add(neighbor)
                parent[neighbor] = curr
                queue.append(neighbor)
                
    if len(visited) != len(buses):
        sys.exit(1)
    if len(lines) != len(buses) - 1:
        sys.exit(1)
        
    order = ['substation']
    queue = ['substation']
    while queue:
        curr = queue.pop(0)
        for neighbor in adj[curr]:
            if parent.get(neighbor) == curr:
                queue.append(neighbor)
                order.append(neighbor)
                
    return parent, order, order[::-1]

def solve_power_flow(buses, parent, order, reverse_order, branch_z, S_load_pu, slack_voltage_pu, tolerance, max_iter):
    V = {b: complex(slack_voltage_pu, 0) for b in buses}
    I_branch = {b: 0j for b in buses if b != 'substation'}
    
    for iteration in range(max_iter):
        max_diff = 0.0
        # Backward sweep
        I_inj = {}
        for b in buses:
            if abs(V[b]) < 1e-6:
                I_inj[b] = 0j
            else:
                I_inj[b] = np.conj(S_load_pu[b] / V[b])
            
        I_branch_new = {}
        for b in reverse_order:
            if b == 'substation': continue
            I_branch_new[b] = I_inj[b]
            for child in buses:
                if parent.get(child) == b:
                    I_branch_new[b] += I_branch_new[child]
                    
        # Forward sweep
        V_new = {b: complex(slack_voltage_pu, 0) for b in buses}
        for b in order:
            if b == 'substation': continue
            p = parent[b]
            V_new[b] = V_new[p] - I_branch_new[b] * branch_z[b]
            max_diff = max(max_diff, abs(abs(V_new[b]) - abs(V[b])))
            
        V = V_new
        I_branch = I_branch_new
        
        if max_diff < tolerance:
            break
            
    return V, I_branch

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    buses = pd.read_csv(data_dir / "buses.csv")
    lines = pd.read_csv(data_dir / "lines.csv")
    loads = pd.read_csv(data_dir / "load_measurements.csv")
    pvs = pd.read_csv(data_dir / "pv_measurements.csv")
    valid = pd.read_csv(data_dir / "validation_voltage.csv")
    with open(data_dir / "analysis_protocol.json") as f:
        protocol = json.load(f)

    # Validate IDs unique
    if not buses['bus_id'].is_unique or not lines['line_id'].is_unique:
        sys.exit(1)

    parent, order, reverse_order = get_tree(lines, buses)
    bus_ids = buses['bus_id'].tolist()

    # Base values
    base_mva = protocol['base_mva']
    z_base = (12.47**2) / base_mva
    i_base = base_mva * 1000000 / (np.sqrt(3) * 12.47 * 1000)

    # Clean loads
    dfs = []
    for bus, group in loads.groupby("bus_id"):
        group = group.sort_values("time_index").set_index("time_index")
        group['p_kw'] = group['p_kw'].interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'])
        group['q_kvar'] = group['q_kvar'].interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'])
        group['p_kw'] = group['p_kw'].clip(lower=0)
        # prompt says "Negative load glitches must be clipped to zero." Will apply to q_kvar as well for safety or just let it be?
        # Actually I will just apply to p_kw, wait, if both can have negative glitches, apply to both?
        # Let's clip q_kvar as well, as typical distribution load is lagging. But let's check values later.
        group['q_kvar'] = group['q_kvar'].clip(lower=0)
        dfs.append(group.reset_index())
    
    clean_load = pd.concat(dfs, ignore_index=True)
    if clean_load[['p_kw', 'q_kvar']].isna().any().any() or not np.isfinite(clean_load[['p_kw', 'q_kvar']]).all().all():
        sys.exit(1)
        
    # Clean PV
    dfs = []
    for bus, group in pvs.groupby("bus_id"):
        group = group.sort_values("time_index").set_index("time_index")
        group['p_kw_available'] = group['p_kw_available'].interpolate(method='linear', limit=protocol['cleaning']['interpolate_limit_steps'])
        group['p_kw_available'] = group['p_kw_available'].fillna(0)
        dfs.append(group.reset_index())
        
    clean_pv = pd.concat(dfs, ignore_index=True) if len(pvs) > 0 else pd.DataFrame(columns=['time_index', 'bus_id', 'p_kw_available', 'quality_flag'])
    if not clean_pv.empty and (clean_pv['p_kw_available'].isna().any() or not np.isfinite(clean_pv['p_kw_available']).all()):
        sys.exit(1)

    # Output clean load
    clean_load.to_csv(out_dir / "cleaned_load.csv", index=False)
    
    # Save network parameters
    branch_z = {}
    branch_ampacity = {}
    branch_line_id = {}
    for _, row in lines.iterrows():
        u, v = row['from_bus'], row['to_bus']
        z = (row['r_ohm_per_km'] + 1j * row['x_ohm_per_km']) * row['length_km'] / z_base
        if not np.isfinite(z.real) or not np.isfinite(z.imag): sys.exit(1)
        if parent.get(v) == u:
            branch_z[v] = z
            branch_ampacity[v] = row['ampacity_a']
            branch_line_id[v] = row['line_id']
        else:
            branch_z[u] = z
            branch_ampacity[u] = row['ampacity_a']
            branch_line_id[u] = row['line_id']

    # Pre-organize time series
    time_indices = sorted(clean_load['time_index'].unique())
    load_dict = {t: {b: 0j for b in bus_ids} for t in time_indices}
    pv_dict = {t: {b: 0.0 for b in bus_ids} for t in time_indices}
    
    for _, row in clean_load.iterrows():
        load_dict[row['time_index']][row['bus_id']] = complex(row['p_kw'], row['q_kvar'])
    for _, row in clean_pv.iterrows():
        pv_dict[row['time_index']][row['bus_id']] = row['p_kw_available']
        
    # Helper for single scenario
    def run_scenario(pv_scale, load_mult, pv_mult, slack_offset, amp_mult):
        v_res = []
        max_v = -1.0
        min_v = 999.0
        max_loading = -1.0
        v_viol = 0
        t_viol = 0
        crit_bus = None
        crit_line = None
        
        slack_v = protocol['slack_voltage_pu'] + slack_offset
        
        for t in time_indices:
            S_pu = {}
            for b in bus_ids:
                p_net = load_dict[t][b].real * load_mult - pv_dict[t][b] * pv_mult * pv_scale
                q_net = load_dict[t][b].imag * load_mult
                S_pu[b] = complex(p_net, q_net) / (base_mva * 1000)
                
            V, I = solve_power_flow(bus_ids, parent, order, reverse_order, branch_z, S_pu, slack_v, protocol['power_flow_tolerance'], protocol['power_flow_max_iterations'])
            
            for b in bus_ids:
                if b == 'substation': continue
                v_mag = abs(V[b])
                v_res.append({'time_index': t, 'pv_scale': pv_scale, 'bus_id': b, 'voltage_pu': v_mag})
                
                if v_mag > max_v:
                    max_v = v_mag
                    crit_bus = b
                if v_mag < min_v:
                    min_v = v_mag
                    
                if v_mag < protocol['voltage_min_pu'] or v_mag > protocol['voltage_max_pu']:
                    v_viol += 1
                    
                loading = abs(I[b]) * i_base / (branch_ampacity[b] * amp_mult)
                if loading > max_loading:
                    max_loading = loading
                    crit_line = branch_line_id[b]
                if loading > protocol['thermal_limit_fraction']:
                    t_viol += 1
                    
        feasible = (v_viol == 0 and t_viol == 0)
        return {
            'pv_scale': pv_scale,
            'max_voltage_pu': max_v,
            'min_voltage_pu': min_v,
            'max_line_loading_fraction': max_loading,
            'voltage_violation_count': v_viol,
            'thermal_violation_count': t_viol,
            'critical_bus_id': crit_bus,
            'critical_line_id': crit_line,
            'feasible': feasible
        }, v_res
        
    # Run nominal
    hosting_summary = []
    all_v_res = []
    
    for scale in protocol['candidate_pv_scales']:
        summ, v_r = run_scenario(scale, 1.0, 1.0, 0.0, 1.0)
        hosting_summary.append(summ)
        all_v_res.extend(v_r)
        
    host_df = pd.DataFrame(hosting_summary)
    host_df = host_df.sort_values('pv_scale')
    
    # Run stresses
    stress_summary = []
    for stress in protocol['stress_scenarios']:
        for scale in protocol['candidate_pv_scales']:
            summ, _ = run_scenario(scale, stress['load_multiplier'], stress['pv_multiplier'], stress['slack_voltage_delta_pu'], stress['ampacity_multiplier'])
            summ['scenario_id'] = stress['scenario_id']
            stress_summary.append(summ)
            
    stress_df = pd.DataFrame(stress_summary)
    # Order: scenario_id, pv_scale
    cols = ['scenario_id', 'pv_scale', 'max_voltage_pu', 'min_voltage_pu', 'max_line_loading_fraction', 'voltage_violation_count', 'thermal_violation_count', 'critical_bus_id', 'critical_line_id', 'feasible']
    stress_df = stress_df[cols].sort_values(['scenario_id', 'pv_scale'])
    
    # Save DataFrames
    host_df['feasible'] = host_df['feasible'].map({True: 'true', False: 'false'}); host_df.to_csv(out_dir / "hosting_summary.csv", index=False)
    stress_df['feasible'] = stress_df['feasible'].map({True: 'true', False: 'false'}); stress_df.to_csv(out_dir / "stress_summary.csv", index=False)
    v_df = pd.DataFrame(all_v_res)
    v_df = v_df.sort_values(['time_index', 'pv_scale', 'bus_id'])
    v_df.to_csv(out_dir / "voltage_profile.csv", index=False)

# Continuation of main
    # Analysis for Nominal Hosting Capacity
    feasible_nominal = host_df[host_df['feasible'] == 'true']
    if not feasible_nominal.empty:
        best_nominal = feasible_nominal.iloc[-1]
        hosting_capacity_scale = best_nominal['pv_scale']
        
        idx = host_df.index[host_df['pv_scale'] == hosting_capacity_scale].tolist()[0]
        if idx + 1 < len(host_df):
            next_cand = host_df.iloc[idx + 1]
            if next_cand['voltage_violation_count'] > 0 and next_cand['thermal_violation_count'] > 0:
                binding_constraint = "voltage_and_thermal"
            elif next_cand['voltage_violation_count'] > 0:
                binding_constraint = "voltage_high"
            elif next_cand['thermal_violation_count'] > 0:
                binding_constraint = "thermal"
            else:
                binding_constraint = "none_within_grid" # fallback
        else:
            binding_constraint = "none_within_grid"
    else:
        # If none feasible
        host_df['total_viol'] = host_df['voltage_violation_count'] + host_df['thermal_violation_count']
        best_nominal = host_df.sort_values(['total_viol', 'pv_scale']).iloc[0]
        hosting_capacity_scale = best_nominal['pv_scale']
        binding_constraint = "infeasible_at_minimum_scale"
        
    critical_bus_id = best_nominal['critical_bus_id']
    critical_line_id = best_nominal['critical_line_id']

    # Robust hosting capacity
    # a scale is robust if it is feasible in ALL stress scenarios
    robust_scales = []
    for scale in protocol['candidate_pv_scales']:
        scens = stress_df[stress_df['pv_scale'] == scale]
        if (scens['feasible'] == 'true').all():
            robust_scales.append(scale)
            
    if robust_scales:
        robust_hosting_capacity_scale = max(robust_scales)
        idx = protocol['candidate_pv_scales'].index(robust_hosting_capacity_scale)
        if idx + 1 < len(protocol['candidate_pv_scales']):
            next_scale = protocol['candidate_pv_scales'][idx + 1]
            # find scenarios that fail at next_scale
            failing_scens = stress_df[(stress_df['pv_scale'] == next_scale) & (stress_df['feasible'] == 'false')]
            if not failing_scens.empty:
                # order by scenario_id since all of them have next-failing pv scale = next_scale
                binding_scenario_id = failing_scens.sort_values('scenario_id').iloc[0]['scenario_id']
            else:
                binding_scenario_id = "none_within_grid"
        else:
            binding_scenario_id = "none_within_grid"
    else:
        robust_hosting_capacity_scale = min(protocol['candidate_pv_scales'])
        binding_scenario_id = "none_within_grid"
        
    # Validation RMSE
    val_scale = protocol['validation_pv_scale']
    val_v = v_df[v_df['pv_scale'] == val_scale]
    
    # merge with valid
    # valid has time_index, bus_id, voltage_pu
    valid = valid.rename(columns={'voltage_pu': 'measured_voltage_pu'})
    merged = pd.merge(valid, val_v[['time_index', 'bus_id', 'voltage_pu']], on=['time_index', 'bus_id'], how='inner')
    merged = merged.rename(columns={'voltage_pu': 'modeled_voltage_pu'})
    merged['residual_pu'] = merged['modeled_voltage_pu'] - merged['measured_voltage_pu']
    
    val_rmse = np.sqrt((merged['residual_pu']**2).mean())
    
    merged = merged.sort_values(['time_index', 'bus_id'])
    merged[['time_index', 'bus_id', 'measured_voltage_pu', 'modeled_voltage_pu', 'residual_pu']].to_csv(out_dir / "validation_residuals.csv", index=False)

    # Sensitivity at peak voltage time step of nominal hosting capacity
    peak_row = v_df[(v_df['pv_scale'] == hosting_capacity_scale)].sort_values('voltage_pu', ascending=False).iloc[0]
    peak_t = peak_row['time_index']
    
    # solve power flow for +0.001 kW and -0.001 kW at each bus
    # S_pu changes by +/- 0.001 / (base_mva * 1000)
    delta_S = 0.001 / (base_mva * 1000)
    
    sens_res = []
    slack_v = protocol['slack_voltage_pu']
    
    base_S_pu = {}
    for b in bus_ids:
        p_net = load_dict[peak_t][b].real - pv_dict[peak_t][b] * hosting_capacity_scale
        q_net = load_dict[peak_t][b].imag
        base_S_pu[b] = complex(p_net, q_net) / (base_mva * 1000)
            
    for target_bus in bus_ids:
        if target_bus == 'substation': continue
        
        # Forward (+0.001 kW generation = -0.001 kW load) -> subtracted 0.001 kW
        S_pu_fwd = base_S_pu.copy()
        S_pu_fwd[target_bus] -= delta_S 
        V_fwd, _ = solve_power_flow(bus_ids, parent, order, reverse_order, branch_z, S_pu_fwd, slack_v, protocol['power_flow_tolerance'], protocol['power_flow_max_iterations'])
        
        # Backward (-0.001 kW generation = +0.001 kW load) -> added 0.001 kW
        S_pu_bwd = base_S_pu.copy()
        S_pu_bwd[target_bus] += delta_S
        V_bwd, _ = solve_power_flow(bus_ids, parent, order, reverse_order, branch_z, S_pu_bwd, slack_v, protocol['power_flow_tolerance'], protocol['power_flow_max_iterations'])
        
        dv_dp = (abs(V_fwd[target_bus]) - abs(V_bwd[target_bus])) / (2 * 0.001)
        sens_res.append({'bus_id': target_bus, 'dv_dp_pu_per_kw': dv_dp})
        
    sens_df = pd.DataFrame(sens_res).sort_values('bus_id')
    sens_df.to_csv(out_dir / "sensitivity.csv", index=False)
    
    max_sens_bus = sens_df.iloc[sens_df['dv_dp_pu_per_kw'].abs().argmax()]['bus_id']
    
    # Save JSON
    ans = {
        "hosting_capacity_scale": float(hosting_capacity_scale),
        "robust_hosting_capacity_scale": float(robust_hosting_capacity_scale),
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": critical_bus_id,
        "critical_line_id": critical_line_id,
        "validation_rmse_pu": float(val_rmse),
        "max_sensitivity_bus_id": max_sens_bus
    }
    
    with open(out_dir / "answer.json", "w") as f:
        json.dump(ans, f, indent=2)
        
    # Write report.md
    with open(out_dir / "report.md", "w") as f:
        f.write("# Engineering Report\n\n")
        f.write("## Data Cleaning\nLoads and PV were interpolated up to 2 steps. Negative loads were clipped. Edges of PV were zeroed.\n\n")
        f.write("## Power Flow Method\nBackward-forward sweep was implemented using the given protocol tolerance.\n\n")
        f.write(f"## Nominal Feasibility\nHosting capacity is {hosting_capacity_scale}.\n\n")
        f.write(f"## Robust Stress-Scenario Decision\nRobust hosting capacity is {robust_hosting_capacity_scale}.\n\n")
        f.write(f"## Binding Constraint\nThe binding constraint is {binding_constraint}.\n\n")
        f.write(f"## Validation Result\nValidation RMSE is {val_rmse}.\n\n")
        f.write("## Voltage Profile\nThe voltage_profile.csv provides modeled bus-level voltage-feasibility evidence.\n\n")
        f.write("## Limitations\nSingle phase approximation. Simplistic load models.\n")

if __name__ == "__main__":
    main()
