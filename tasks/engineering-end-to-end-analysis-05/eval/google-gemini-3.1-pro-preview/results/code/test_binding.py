def get_binding(results):
    # results is list of dicts with 'pv_scale', 'feasible', 'v_viol', 't_viol'
    # return selected_scale, binding_constraint
    
    feasible_scales = [r for r in results if r['feasible']]
    if not feasible_scales:
        # "If no candidate is feasible, select the candidate with the fewest total violations... break ties by smallest scale... set binding_constraint to infeasible_at_minimum_scale"
        # Wait, let's look at prompt exactly.
        return None, "infeasible_at_minimum_scale"
    
    selected_scale = feasible_scales[-1]['pv_scale'] # actually, "largest feasible candidate PV scale"
    # Wait, does the rule say "largest feasible candidate PV scale"?
    # "Select the largest feasible candidate PV scale from the protocol candidate_pv_scales grid."
    return selected_scale, None
