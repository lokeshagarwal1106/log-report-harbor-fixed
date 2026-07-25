import argparse
import json
import os
import numpy as np
import scipy.linalg as la
from qiskit.quantum_info import SparsePauliOp
from scipy.optimize import linear_sum_assignment
import pandas as pd

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    return parser.parse_args()

def run():
    args = parse_args()
    data_dir = args.data_dir
    out_dir = args.output_dir
    os.makedirs(os.path.join(out_dir, 'code'), exist_ok=True)
    os.makedirs(os.path.join(out_dir, 'intermediate'), exist_ok=True)
    
    # Read inputs
    with open(os.path.join(data_dir, 'protocol.json')) as f:
        config = json.load(f)
    candidates_df = pd.read_csv(os.path.join(data_dir, 'candidate_phase_rules.csv'))
    candidates = candidates_df.to_dict('records')
    
    n = config['n_qubits']
    jzz, g_base, x_bond = config['jzz'], config['g_base'], config['x_bond']
    z_fields, tau_x, tau_z = config['z_fields'], config['tau_x'], config['tau_z']
    
    # Operators
    parity_op = SparsePauliOp("X" * n).to_matrix()
    z_labels, z_coeffs = [], []
    for i in range(n):
        s = ['I'] * n; s[i] = 'Z'
        z_labels.append("".join(s)[::-1]); z_coeffs.append(((-1)**i) / n)
    stag_z_op = SparsePauliOp(z_labels, z_coeffs).to_matrix()
    
    def get_entropy(psi):
        psi = psi / la.norm(psi)
        dim = int(np.sqrt(len(psi)))
        s = la.svd(psi.reshape(dim, dim), compute_uv=False)
        p = s**2; p = p[p > 1e-12]
        return -np.sum(p * np.log(p)) / np.log(dim)
    
    def get_U(drive_scale, twist):
        labels_z, coeffs_z = [], []
        for i in range(n):
            s = ['I'] * n
            s[i] = 'Z'; s[(i+1)%n] = 'Z'
            coeffs_z.append(-jzz * np.cos(twist) if i == n-1 else -jzz)
            labels_z.append("".join(s)[::-1])
        for i in range(n):
            s = ['I'] * n; s[i] = 'Z'
            labels_z.append("".join(s)[::-1]); coeffs_z.append(z_fields[i])
        s1 = ['I'] * n; s1[n-1] = 'X'; s1[0] = 'Y'
        labels_z.append("".join(s1)[::-1]); coeffs_z.append(-0.19 * np.sin(twist))
        s2 = ['I'] * n; s2[n-1] = 'Y'; s2[0] = 'X'
        labels_z.append("".join(s2)[::-1]); coeffs_z.append(0.19 * np.sin(twist))
        H_z = SparsePauliOp(labels_z, coeffs_z).to_matrix()
        
        labels_x, coeffs_x = [], []
        for i in range(n):
            s = ['I'] * n; s[i] = 'X'
            labels_x.append("".join(s)[::-1]); coeffs_x.append(-g_base * drive_scale)
        for i in range(n):
            s = ['I'] * n; s[i] = 'X'; s[(i+1)%n] = 'X'
            labels_x.append("".join(s)[::-1]); coeffs_x.append(x_bond * (1 + 0.12 * np.cos(twist + i)))
        H_x = SparsePauliOp(labels_x, coeffs_x).to_matrix()
        return la.expm(-1j * tau_x * H_x) @ la.expm(-1j * tau_z * H_z)

    print("Computing spectrum...")
    spectrum_records = []
    state_cache = {}
    for drive in config['drive_scales']:
        for twist in config['twists']:
            U = get_U(drive, twist)
            evals, evecs = la.eig(U)
            phases = np.angle(evals)
            idx = np.argsort(phases)
            phases = phases[idx]
            evecs = evecs[:, idx]
            
            step_states = []
            for k in range(2**n):
                psi = evecs[:, k]
                px = np.real(np.vdot(psi, parity_op @ psi))
                sz = np.real(np.vdot(psi, stag_z_op @ psi))
                ent = get_entropy(psi)
                step_states.append({'phase': phases[k], 'vec': psi, 'px': px, 'sz': sz, 'ent': ent})
                spectrum_records.append({
                    'drive_scale': drive, 'twist': twist, 'state_index': k,
                    'quasienergy_rad': phases[k], 'parity_x': px, 'staggered_z': sz, 'half_chain_entropy': ent
                })
            state_cache[(drive, twist)] = step_states
            
    pd.DataFrame(spectrum_records).to_csv(os.path.join(out_dir, 'intermediate', 'state_spectrum.csv'), index=False)
    
    def compute_scores(pi_win, ent_cut, imb_cut):
        all_tracks = []
        scores = []
        for drive in config['drive_scales']:
            states = [state_cache[(drive, tw)] for tw in config['twists']]
            tracks = {i: [i] for i in range(2**n)}
            
            for t_idx in range(len(config['twists']) - 1):
                cost = np.zeros((2**n, 2**n))
                for i in range(2**n):
                    s1 = states[t_idx][i]
                    for j in range(2**n):
                        s2 = states[t_idx+1][j]
                        ov = np.abs(np.vdot(s1['vec'], s2['vec']))
                        diff = (s1['phase'] - s2['phase'] + np.pi) % (2*np.pi) - np.pi
                        pd_diff = abs(diff) / np.pi
                        sz_diff = abs(s1['sz'] - s2['sz'])
                        cost[i, j] = config['assignment_weights']['overlap']*(1 - ov) + \
                                     config['assignment_weights']['phase']*pd_diff + \
                                     config['assignment_weights']['imbalance']*sz_diff
                row_ind, col_ind = linear_sum_assignment(cost)
                new_tracks = {}
                for r, c in zip(row_ind, col_ind):
                    for t_id, path in tracks.items():
                        if path[-1] == r:
                            new_tracks[t_id] = path + [c]
                            break
                tracks = new_tracks
                
            drive_tracks = []
            for t_id in range(2**n):
                path = tracks[t_id]
                phases = [states[i][path[i]]['phase'] for i in range(len(config['twists']))]
                szs = [states[i][path[i]]['sz'] for i in range(len(config['twists']))]
                ents = [states[i][path[i]]['ent'] for i in range(len(config['twists']))]
                
                connected = True
                mean_overlap = 0.0
                for i in range(len(config['twists']) - 1):
                    ov = np.abs(np.vdot(states[i][path[i]]['vec'], states[i+1][path[i+1]]['vec']))
                    mean_overlap += ov
                    if ov < config['connectivity_overlap_threshold']:
                        connected = False
                mean_overlap /= (len(config['twists']) - 1)
                
                unwrapped = np.unwrap(phases)
                phase_winding = (unwrapped[-1] - unwrapped[0]) / (2*np.pi)
                
                pi_count, le_count, imb_count = 0, 0, 0
                for p, s, e in zip(phases, szs, ents):
                    if (np.pi - abs(p)) < pi_win:
                        pi_count += 1
                        if e < ent_cut:
                            le_count += 1
                        if abs(s) > imb_cut:
                            imb_count += 1
                
                drive_tracks.append({
                    'drive_scale': drive, 'track_id': t_id,
                    'twist_start': config['twists'][0], 'twist_stop': config['twists'][-1],
                    'mean_overlap': mean_overlap, 'phase_winding': phase_winding,
                    'pi_member_count': pi_count, 'low_entropy_count': le_count,
                    'imbalance_count': imb_count, 'connected': str(connected).lower(),
                    '_is_pi': pi_count > 0,
                    '_has_le': le_count > 0,
                    '_has_imb': imb_count > 0,
                    '_connected_bool': connected
                })
            all_tracks.extend(drive_tracks)
            
            # Summarize tracks
            pi_tracks = [t for t in drive_tracks if t['_is_pi']]
            if pi_tracks:
                pi_frac = len(pi_tracks) / (2**n)
                wind_idx = np.mean([abs(t['phase_winding']) for t in pi_tracks])
                le_frac = sum(1 for t in pi_tracks if t['_has_le']) / len(pi_tracks)
                imb_frac = sum(1 for t in pi_tracks if t['_has_imb']) / len(pi_tracks)
                conn_pen = sum(1 for t in pi_tracks if not t['_connected_bool']) / len(pi_tracks)
            else:
                pi_frac, wind_idx, le_frac, imb_frac, conn_pen = 0.0, 0.0, 0.0, 0.0, 1.0
                
            for cand in candidates:
                weights = config['score_weights']
                comp_score = (
                    weights['pi_fraction'] * abs(pi_frac - cand['target_pi_fraction']) +
                    weights['winding'] * abs(wind_idx - cand['target_winding']) +
                    weights['entropy'] * abs(le_frac - cand['target_low_entropy_fraction']) +
                    weights['imbalance'] * abs(imb_frac - cand['target_imbalance_fraction']) +
                    weights['connectivity'] * conn_pen
                )
                scores.append({
                    'drive_scale': drive, 'phase_id': cand['phase_id'],
                    'pi_fraction': pi_frac, 'winding_index': wind_idx,
                    'low_entropy_fraction': le_frac, 'imbalance_fraction': imb_frac,
                    'connectivity_penalty': conn_pen, 'composite_score': comp_score
                })
                
        return all_tracks, scores

    print("Computing nominal scores...")
    nominal_tracks, nominal_scores = compute_scores(config['pi_window_rad'], config['entropy_cut'], config['imbalance_cut'])
    
    # Format nominal tracks
    track_df = pd.DataFrame(nominal_tracks)
    track_df.drop(columns=['_is_pi', '_has_le', '_has_imb', '_connected_bool']).to_csv(
        os.path.join(out_dir, 'intermediate', 'twist_tracks.csv'), index=False)
        
    # Select best
    scores_df = pd.DataFrame(nominal_scores)
    scores_df = scores_df.sort_values(['composite_score', 'drive_scale', 'phase_id'])
    
    selected_idx = scores_df.index[0]
    runner_up_idx = scores_df.index[1] if len(scores_df) > 1 else selected_idx
    
    scores_df['selected'] = 'false'
    scores_df.loc[selected_idx, 'selected'] = 'true'
    
    margin = scores_df.loc[runner_up_idx, 'composite_score'] - scores_df.loc[selected_idx, 'composite_score']
    scores_df['score_margin'] = ''
    scores_df.loc[selected_idx, 'score_margin'] = margin
    
    scores_df = scores_df[['drive_scale', 'phase_id', 'pi_fraction', 'winding_index', 'low_entropy_fraction', 'imbalance_fraction', 'connectivity_penalty', 'composite_score', 'score_margin', 'selected']]
    scores_df.to_csv(os.path.join(out_dir, 'intermediate', 'candidate_scores.csv'), index=False)
    
    ans = {
        "selected_phase_id": str(scores_df.loc[selected_idx, 'phase_id']),
        "selected_drive_scale": float(scores_df.loc[selected_idx, 'drive_scale']),
        "selected_score_margin": float(margin),
        "selected_pi_fraction": float(scores_df.loc[selected_idx, 'pi_fraction']),
        "selected_winding_index": float(scores_df.loc[selected_idx, 'winding_index'])
    }
    with open(os.path.join(out_dir, 'answer.json'), 'w') as f:
        json.dump(ans, f, indent=2)
        
    print("Computing sensitivities...")
    audit_records = []
    for s_idx, scen in enumerate(config['sensitivity_grid']):
        _, sc_scores = compute_scores(scen['pi_window_rad'], scen['entropy_cut'], scen['imbalance_cut'])
        sc_df = pd.DataFrame(sc_scores).sort_values(['composite_score', 'drive_scale', 'phase_id'])
        s_best = sc_df.iloc[0]
        s_runner = sc_df.iloc[1] if len(sc_df) > 1 else s_best
        audit_records.append({
            'scenario_id': s_idx,
            'scenario': scen['scenario'],
            'pi_window_rad': scen['pi_window_rad'],
            'entropy_cut': scen['entropy_cut'],
            'imbalance_cut': scen['imbalance_cut'],
            'selected_phase_id': s_best['phase_id'],
            'selected_drive_scale': s_best['drive_scale'],
            'selected_score': s_best['composite_score'],
            'runner_up_phase_id': s_runner['phase_id'],
            'score_margin': s_runner['composite_score'] - s_best['composite_score']
        })
    pd.DataFrame(audit_records).to_csv(os.path.join(out_dir, 'intermediate', 'sensitivity_audit.csv'), index=False)
    
if __name__ == '__main__':
    run()
