import numpy as np

def select_hc(results):
    feasible_results = [r for r in results if r['feasible']]
    if not feasible_results:
        best_cand = min(results, key=lambda x: (x['v_viol'] + x['t_viol'], x['scale']))
        return best_cand['scale'], 'infeasible_at_minimum_scale'
        
    largest_feasible = max(feasible_results, key=lambda x: x['scale'])
    idx = [r['scale'] for r in results].index(largest_feasible['scale'])
    
    if idx == len(results) - 1:
        return largest_feasible['scale'], 'none_within_grid'
        
    next_cand = results[idx + 1]
    v_fails = next_cand['v_viol'] > 0
    t_fails = next_cand['t_viol'] > 0
    
    if v_fails and t_fails:
        return largest_feasible['scale'], 'voltage_and_thermal'
    elif t_fails:
        return largest_feasible['scale'], 'thermal'
    else:
        return largest_feasible['scale'], 'voltage_high'
