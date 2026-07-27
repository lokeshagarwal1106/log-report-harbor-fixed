def evaluate_edge(parent, child, proto):
    p_lat = parent["primitive_lattice"]
    p_pos = parent["primitive_positions"]
    p_num = parent["primitive_numbers"]
    
    c_lat = child["primitive_lattice"]
    c_pos = child["primitive_positions"]
    c_num = child["primitive_numbers"]
    
    p_ops = parent["operations"]
    c_ops = child["operations"]
    
    sym_ok = (p_ops >= c_ops) and (p_ops % c_ops == 0)
    
    vol_strain = abs(np.log(abs(np.linalg.det(c_lat)) / abs(np.linalg.det(p_lat))))
    
    energy_uphill = max(0.0, child["energy"] - parent["energy"])
    
    # metrics and RMS
    G_p = p_lat @ p_lat.T
    G_c = c_lat @ c_lat.T
    det_G_p = abs(np.linalg.det(G_p))
    det_G_c = abs(np.linalg.det(G_c))
    G_p_norm = G_p / (det_G_p**(1/3))
    G_c_norm = G_c / (det_G_c**(1/3))
    
    best_misfit = np.inf
    best_rms = np.inf
    best_P = None
    
    # Check if number of atoms per species matches
    species_match = True
    for z in set(p_num).union(set(c_num)):
        if np.sum(p_num == z) != np.sum(c_num == z):
            species_match = False
            break
            
    if species_match:
        for P in P_MATS:
            G_c_new = P @ G_c_norm @ P.T
            misfit = np.linalg.norm(G_p_norm - G_c_new, ord='fro')
            
            c_pos_new = c_pos @ P.T
            sum_sq = 0.0
            for z in np.unique(p_num):
                pz = p_pos[p_num == z]
                cz = c_pos_new[c_num == z]
                Nz = len(pz)
                cost_mat = np.zeros((Nz, Nz))
                for i in range(Nz):
                    for j in range(Nz):
                        diff = pz[i] - cz[j]
                        diff = (diff + 0.5) % 1.0 - 0.5
                        cost_mat[i, j] = np.sum(diff**2)
                row_ind, col_ind = linear_sum_assignment(cost_mat)
                sum_sq += cost_mat[row_ind, col_ind].sum()
                
            rms = np.sqrt(sum_sq / len(p_num))
            if (misfit, rms) < (best_misfit, best_rms):
                best_misfit = misfit
                best_rms = rms
                best_P = P
                
    lims = proto["edge_limits"]
    geom_ok = (vol_strain <= lims["volume_log_strain_max"]) and \
              (best_misfit <= lims["metric_misfit_max"]) and \
              (best_rms <= lims["site_rms_fractional_max"])
    
    energy_ok = (energy_uphill <= lims["energy_uphill_max_meV_atom"])
    
    admissible = bool(sym_ok and geom_ok and energy_ok and species_match)
    
    cost_weights = proto["edge_cost"]
    cost = 0.0
    if admissible:
        cost = (cost_weights["energy_uphill"] * energy_uphill +
                cost_weights["volume_log_strain"] * vol_strain +
                cost_weights["metric_misfit"] * best_misfit +
                cost_weights["site_rms_fractional"] * best_rms)
                
    return {
        "parent": parent["id"],
        "child": child["id"],
        "symmetry_ok": bool(sym_ok),
        "volume_log_strain": float(vol_strain),
        "metric_misfit": float(best_misfit),
        "site_rms_fractional": float(best_rms),
        "energy_uphill_meV_atom": float(energy_uphill),
        "cost": float(cost),
        "admissible": admissible,
        "orientation": best_P
    }
