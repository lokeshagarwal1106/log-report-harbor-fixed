import json
import numpy as np
import spglib
from scipy.optimize import linear_sum_assignment
import itertools
import networkx as nx
import copy
import sys
import os
import csv

def generate_signed_permutations():
    P_mats = []
    for p in itertools.permutations([0,1,2]):
        for signs in itertools.product([-1,1], repeat=3):
            mat = np.zeros((3,3))
            for i, j in enumerate(p):
                mat[i, j] = signs[i]
            if np.linalg.det(mat) > 0:
                P_mats.append(mat)
    return P_mats

P_MATS = generate_signed_permutations()

def apply_overrides(base_structures, base_protocol, scenario=None):
    structs = copy.deepcopy(base_structures)
    proto = copy.deepcopy(base_protocol)
    if scenario is None:
        return structs, proto
    
    if "structure_overrides" in scenario:
        for phase_id, overrides in scenario["structure_overrides"].items():
            for s in structs:
                if s["id"] == phase_id:
                    s.update(overrides)
    if "edge_limits" in scenario:
        proto["edge_limits"].update(scenario["edge_limits"])
    if "edge_cost" in scenario:
        proto["edge_cost"].update(scenario["edge_cost"])
    if "maximum_edges" in scenario:
        proto["maximum_edges"] = scenario["maximum_edges"]
    return structs, proto

def process_symmetry(struct, proto):
    cell = (
        np.array(struct["lattice"]),
        np.array(struct["fractional_positions"]),
        np.array(struct["numbers"])
    )
    grid = proto["symprec_grid_angstrom"]
    ang_tol = proto.get("angle_tolerance_degrees", -1.0)
    
    profile = []
    sg_counts = {}
    for symprec in grid:
        dataset = spglib.get_symmetry_dataset(cell, symprec=symprec, angle_tolerance=ang_tol)
        if dataset is None:
            continue
        sg = dataset.number
        ops = len(dataset.rotations)
        international = dataset.international
        
        profile.append({
            "symprec": symprec,
            "number": sg,
            "international": international,
            "operations": ops
        })
        if sg not in sg_counts:
            sg_counts[sg] = 0
        sg_counts[sg] += 1
        
    min_pers = proto["minimum_persistence"]
    valid_sgs = {sg: count for sg, count in sg_counts.items() if count >= min_pers}
    
    if not valid_sgs:
        raise ValueError(f"No persistent symmetry for {struct['id']}")
        
    # select sg with greatest count, tie break by larger sg number
    selected_sg = max(valid_sgs.keys(), key=lambda sg: (valid_sgs[sg], sg))
    
    # find the smallest symprec giving this sg
    selected_symprec = None
    selected_ops = None
    selected_international = None
    for p in profile:
        if p["number"] == selected_sg:
            selected_symprec = p["symprec"]
            selected_ops = p["operations"]
            selected_international = p["international"]
            break
            
    # standardize
    prim_cell = spglib.standardize_cell(cell, to_primitive=True, no_idealize=False, symprec=selected_symprec, angle_tolerance=ang_tol)
    if prim_cell is None:
        raise ValueError(f"Standardize failed for {struct['id']}")
        
    return {
        "id": struct["id"],
        "energy": struct["energy_meV_atom"],
        "profile": profile,
        "spacegroup_number": selected_sg,
        "symbol": selected_international,
        "operations": selected_ops,
        "selected_symprec": selected_symprec,
        "primitive_lattice": prim_cell[0],
        "primitive_positions": prim_cell[1],
        "primitive_numbers": prim_cell[2]
    }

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
    
    G_p = p_lat @ p_lat.T
    G_c = c_lat @ c_lat.T
    det_G_p = abs(np.linalg.det(G_p))
    det_G_c = abs(np.linalg.det(G_c))
    G_p_norm = G_p / (det_G_p**(1/3))
    G_c_norm = G_c / (det_G_c**(1/3))
    
    best_misfit = np.inf
    best_rms = np.inf
    best_P = None
    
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
        "volume_log_strain": float(vol_strain) if not np.isinf(vol_strain) else 0.0,
        "metric_misfit": float(best_misfit),
        "site_rms_fractional": float(best_rms),
        "energy_uphill_meV_atom": float(energy_uphill),
        "cost": float(cost),
        "admissible": admissible,
        "orientation": best_P
    }

def find_best_path(edges, source_id, target_id, max_edges):
    G = nx.DiGraph()
    for e in edges:
        if e["admissible"]:
            G.add_edge(e["parent"], e["child"], cost=e["cost"])
            
    if source_id not in G or target_id not in G:
        return None, []
        
    paths = list(nx.all_simple_paths(G, source_id, target_id, cutoff=max_edges))
    if not paths:
        return None, []
        
    path_info = []
    for p in paths:
        max_cost = -1.0
        tot_cost = 0.0
        bottleneck = None
        for i in range(len(p)-1):
            u = p[i]
            v = p[i+1]
            c = G.edges[u,v]['cost']
            tot_cost += c
            if c > max_cost:
                max_cost = c
                bottleneck = [u, v]
        path_info.append({
            "sequence": p,
            "max_cost": max_cost,
            "tot_cost": tot_cost,
            "num_edges": len(p)-1,
            "bottleneck": bottleneck
        })
        
    path_info.sort(key=lambda x: (x["max_cost"], x["tot_cost"], x["num_edges"], x["sequence"]))
    return path_info[0], path_info

def main():
    if len(sys.argv) < 2:
        print("Usage: pipeline.py <results_dir> [<data_dir>]")
        sys.exit(1)
        
    results_dir = sys.argv[1]
    data_dir = sys.argv[2] if len(sys.argv) > 2 else "/home/agent/data/"
    
    with open(os.path.join(data_dir, "structures.json"), "r") as f:
        base_structures = json.load(f)["structures"]
    with open(os.path.join(data_dir, "route_protocol.json"), "r") as f:
        base_protocol = json.load(f)
        
    if not base_structures:
        raise ValueError("Empty structures list")
        
    source_id = base_protocol["source_id"]
    target_id = base_protocol["target_id"]
    
    ids = [s["id"] for s in base_structures]
    if source_id not in ids or target_id not in ids:
        raise ValueError("Source or target phase absent")
        
    os.makedirs(os.path.join(results_dir, "intermediate"), exist_ok=True)
    
    decimals = base_protocol["numeric_round_decimals"]
    
    # -----------------------------
    # BASE SCENARIO
    # -----------------------------
    structs, proto = apply_overrides(base_structures, base_protocol)
    processed = []
    for s in structs:
        processed.append(process_symmetry(s, proto))
        
    # Write intermediate/symmetry_profile.json
    sym_output = []
    for p in processed:
        sym_output.append({
            "id": p["id"],
            "energy": p["energy"],
            "profile": p["profile"],
            "spacegroup_number": p["spacegroup_number"],
            "symbol": p["symbol"],
            "operations": p["operations"],
            "selected_symprec": p["selected_symprec"]
        })
    with open(os.path.join(results_dir, "intermediate", "symmetry_profile.json"), "w") as f:
        json.dump(sym_output, f, indent=2)
        
    edges = []
    for p1 in processed:
        for p2 in processed:
            if p1["id"] == p2["id"]:
                continue
            edges.append(evaluate_edge(p1, p2, proto))
            
    # Write intermediate/edge_audit.csv
    with open(os.path.join(results_dir, "intermediate", "edge_audit.csv"), "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["parent","child","symmetry_ok","volume_log_strain","metric_misfit","site_rms_fractional","energy_uphill_meV_atom","cost","admissible","orientation"])
        for e in edges:
            orientation_str = ""
            if e["orientation"] is not None:
                orientation_str = " ".join(map(str, map(int, e["orientation"].flatten())))
            writer.writerow([
                e["parent"], e["child"], str(e["symmetry_ok"]),
                round(e["volume_log_strain"], decimals),
                round(e["metric_misfit"], decimals),
                round(e["site_rms_fractional"], decimals),
                round(e["energy_uphill_meV_atom"], decimals),
                round(e["cost"], decimals),
                str(e["admissible"]),
                orientation_str
            ])
            
    best_path, all_paths = find_best_path(edges, source_id, target_id, proto["maximum_edges"])
    if not best_path:
        raise ValueError("No admissible source-to-target route in base graph")
        
    # endpoint_relation
    source_proc = next(p for p in processed if p["id"] == source_id)
    target_proc = next(p for p in processed if p["id"] == target_id)
    endpoint_relation = {
        "source_spacegroup": source_proc["spacegroup_number"],
        "target_spacegroup": target_proc["spacegroup_number"],
        "operation_index": source_proc["operations"] // target_proc["operations"]
    }
    
    # -----------------------------
    # ROBUSTNESS SCENARIOS
    # -----------------------------
    scenario_audit = {}
    valid_in_all = {}
    
    for scenario in proto.get("robustness_scenarios", []):
        s_id = scenario["id"]
        s_structs, s_proto = apply_overrides(base_structures, base_protocol, scenario)
        
        s_processed = []
        for s in s_structs:
            s_processed.append(process_symmetry(s, s_proto))
            
        s_edges = []
        for p1 in s_processed:
            for p2 in s_processed:
                if p1["id"] == p2["id"]:
                    continue
                s_edges.append(evaluate_edge(p1, p2, s_proto))
                
        s_best_path, s_all_paths = find_best_path(s_edges, source_id, target_id, s_proto["maximum_edges"])
        if s_best_path:
            scenario_audit[s_id] = {
                "recommended_route": s_best_path["sequence"],
                "bottleneck_edge": s_best_path["bottleneck"],
                "bottleneck_cost": round(s_best_path["max_cost"], decimals),
                "total_route_cost": round(s_best_path["tot_cost"], decimals)
            }
        else:
            scenario_audit[s_id] = None
            
        for p in s_all_paths:
            seq_tuple = tuple(p["sequence"])
            if seq_tuple not in valid_in_all:
                valid_in_all[seq_tuple] = {}
            valid_in_all[seq_tuple][s_id] = p
            
    with open(os.path.join(results_dir, "intermediate", "scenario_route_audit.json"), "w") as f:
        # filter out None
        valid_audit = {k: v for k, v in scenario_audit.items() if v is not None}
        json.dump(valid_audit, f, indent=2)
        
    # Rank robust routes
    robust_candidates = []
    num_scenarios = len(proto.get("robustness_scenarios", []))
    for seq, scenario_results in valid_in_all.items():
        if len(scenario_results) == num_scenarios:
            largest_bottleneck = -1.0
            worst_scenario = None
            sum_tot_cost = 0.0
            
            # Record the first scenario in lexical scenario-ID order that attains the largest bottleneck
            for s_id in sorted(scenario_results.keys()):
                p = scenario_results[s_id]
                sum_tot_cost += p["tot_cost"]
                if p["max_cost"] > largest_bottleneck:
                    largest_bottleneck = p["max_cost"]
                    worst_scenario = s_id
            
            robust_candidates.append({
                "sequence": list(seq),
                "worst_scenario": worst_scenario,
                "largest_bottleneck": largest_bottleneck,
                "sum_tot_cost": sum_tot_cost,
                "num_edges": len(seq) - 1
            })
            
    # Rank by (largest scenario bottleneck, sum of scenario total costs, number_of_edges, node_id_sequence)
    robust_candidates.sort(key=lambda x: (x["largest_bottleneck"], x["sum_tot_cost"], x["num_edges"], x["sequence"]))
    
    robust_recommendation = None
    if robust_candidates:
        top_robust = robust_candidates[0]
        robust_recommendation = {
            "route": top_robust["sequence"],
            "worst_scenario": top_robust["worst_scenario"],
            "worst_bottleneck_cost": round(top_robust["largest_bottleneck"], decimals),
            "sum_scenario_total_costs": round(top_robust["sum_tot_cost"], decimals)
        }
        
    answer = {
        "recommended_route": best_path["sequence"],
        "bottleneck_edge": best_path["bottleneck"],
        "bottleneck_cost": round(best_path["max_cost"], decimals),
        "total_route_cost": round(best_path["tot_cost"], decimals),
        "endpoint_relation": endpoint_relation,
        "robust_recommendation": robust_recommendation
    }
    
    with open(os.path.join(results_dir, "answer.json"), "w") as f:
        json.dump(answer, f, indent=2)

if __name__ == "__main__":
    main()
