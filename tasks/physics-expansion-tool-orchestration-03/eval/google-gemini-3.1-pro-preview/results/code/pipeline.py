import argparse
import json
import os
import shutil
import pandas as pd
import numpy as np
import scipy.linalg
from qiskit.quantum_info import SparsePauliOp
from scipy.optimize import linear_sum_assignment

def circ_diff(p1, p2):
    diff = np.abs(p1 - p2)
    return np.minimum(diff, 2*np.pi - diff)

def build_hamiltonians(n_qubits, twist, jzz, z_fields, g_base, drive_scale, x_bond):
    paulis = []
    coeffs = []
    for i in range(n_qubits - 1):
        p = ['I'] * n_qubits
        p[i] = 'Z'
        p[i+1] = 'Z'
        paulis.append("".join(p)[::-1])
        coeffs.append(-jzz)
    p = ['I'] * n_qubits
    p[n_qubits-1] = 'Z'
    p[0] = 'Z'
    paulis.append("".join(p)[::-1])
    coeffs.append(-jzz * np.cos(twist))

    for i in range(n_qubits):
        p = ['I'] * n_qubits
        p[i] = 'Z'
        paulis.append("".join(p)[::-1])
        coeffs.append(z_fields[i])

    p1 = ['I'] * n_qubits
    p1[n_qubits-1] = 'X'
    p1[0] = 'Y'
    paulis.append("".join(p1)[::-1])
    coeffs.append(-0.19 * np.sin(twist))

    p2 = ['I'] * n_qubits
    p2[n_qubits-1] = 'Y'
    p2[0] = 'X'
    paulis.append("".join(p2)[::-1])
    coeffs.append(0.19 * np.sin(twist))

    hz = SparsePauliOp(paulis, coeffs).to_matrix()

    paulis_x = []
    coeffs_x = []
    for i in range(n_qubits):
        p = ['I'] * n_qubits
        p[i] = 'X'
        paulis_x.append("".join(p)[::-1])
        coeffs_x.append(-g_base * drive_scale)

    for i in range(n_qubits):
        p = ['I'] * n_qubits
        p[i] = 'X'
        p[(i+1) % n_qubits] = 'X'
        paulis_x.append("".join(p)[::-1])
        coeffs_x.append(x_bond * (1 + 0.12 * np.cos(twist + i)))

    hx = SparsePauliOp(paulis_x, coeffs_x).to_matrix()
    return hz, hx

def get_eigen(U):
    lam, V = np.linalg.eig(U)
    phases = np.angle(lam.conj())
    phases = np.where(phases == -np.pi, np.pi, phases)
    sort_idx = np.argsort(phases)
    phases = phases[sort_idx]
    V = V[:, sort_idx]
    return phases, V

def solve_tracking(phases_list, V_list, sz_list, assignment_weights):
    n_twists = len(phases_list)
    dim = len(phases_list[0])
    tracks = np.zeros((dim, n_twists), dtype=int)
    tracks[:, 0] = np.arange(dim)
    overlaps_along_track = np.zeros((dim, n_twists - 1))
    
    w_ov = assignment_weights['overlap']
    w_ph = assignment_weights['phase']
    w_im = assignment_weights['imbalance']
    
    for i in range(n_twists - 1):
        Va = V_list[i]
        Vb = V_list[i+1]
        pa = phases_list[i]
        pb = phases_list[i+1]
        sza = sz_list[i]
        szb = sz_list[i+1]
        
        overlap_matrix = np.abs(Va.conj().T @ Vb)
        pa_col = pa[:, None]
        pb_row = pb[None, :]
        ph_diff = circ_diff(pa_col, pb_row) / np.pi
        sza_col = sza[:, None]
        szb_row = szb[None, :]
        sz_diff = np.abs(sza_col - szb_row)
        
        cost = w_ov * (1.0 - overlap_matrix) + w_ph * ph_diff + w_im * sz_diff
        row_ind, col_ind = linear_sum_assignment(cost)
        mapping = {r: c for r, c in zip(row_ind, col_ind)}
        
        for t in range(dim):
            curr_state = tracks[t, i]
            next_state = mapping[curr_state]
            tracks[t, i+1] = next_state
            overlaps_along_track[t, i] = overlap_matrix[curr_state, next_state]
            
    return tracks, overlaps_along_track

def score_candidates(tracks, overlaps_along_track, phases_list, ent_list, sz_list, 
                     pi_window_rad, entropy_cut, imbalance_cut, connectivity_overlap_threshold,
                     candidate_rules, score_weights):
    dim, n_twists = tracks.shape
    track_stats = []
    pi_tracks = []
    connected_pi_tracks = 0
    
    for t in range(dim):
        mean_ov = np.mean(overlaps_along_track[t]) if n_twists > 1 else 1.0
        conn = bool(np.all(overlaps_along_track[t] >= connectivity_overlap_threshold)) if n_twists > 1 else True
        
        t_phases = [phases_list[i][tracks[t, i]] for i in range(n_twists)]
        t_ents = [ent_list[i][tracks[t, i]] for i in range(n_twists)]
        t_szs = [sz_list[i][tracks[t, i]] for i in range(n_twists)]
        
        unwrapped = np.unwrap(t_phases)
        winding = (unwrapped[-1] - unwrapped[0]) / (2 * np.pi)
        
        in_pi = (np.pi - np.abs(t_phases)) <= pi_window_rad
        pi_count = int(np.sum(in_pi))
        
        ent_cond = np.array(t_ents) < entropy_cut
        sz_cond = np.array(t_szs) > imbalance_cut
        
        low_ent_count = int(np.sum(in_pi & ent_cond))
        imb_count = int(np.sum(in_pi & sz_cond))
        
        stat = {
            'track_id': t,
            'mean_overlap': mean_ov,
            'phase_winding': winding,
            'pi_member_count': pi_count,
            'low_entropy_count': low_ent_count,
            'imbalance_count': imb_count,
            'connected': "true" if conn else "false"
        }
        track_stats.append(stat)
        
        if pi_count > 0:
            pi_tracks.append(stat)
            if conn:
                connected_pi_tracks += 1
                
    n_pi = len(pi_tracks)
    if n_pi > 0:
        pi_fraction = n_pi / dim
        winding_index = np.mean([np.abs(s['phase_winding']) for s in pi_tracks])
        low_ent_frac = sum(1 for s in pi_tracks if s['low_entropy_count'] > 0) / n_pi
        imb_frac = sum(1 for s in pi_tracks if s['imbalance_count'] > 0) / n_pi
        conn_pen = 1.0 - connected_pi_tracks / n_pi
    else:
        pi_fraction = 0.0
        winding_index = 0.0
        low_ent_frac = 0.0
        imb_frac = 0.0
        conn_pen = 1.0
        
    scores = []
    for _, row in candidate_rules.iterrows():
        diff_pi = abs(pi_fraction - row['target_pi_fraction'])
        diff_w = abs(winding_index - row['target_winding'])
        diff_ent = abs(low_ent_frac - row['target_low_entropy_fraction'])
        diff_imb = abs(imb_frac - row['target_imbalance_fraction'])
        
        comp_score = (
            score_weights['pi_fraction'] * diff_pi +
            score_weights['winding'] * diff_w +
            score_weights['low_entropy_fraction'] * diff_ent +
            score_weights['imbalance_fraction'] * diff_imb +
            score_weights['connectivity_penalty'] * conn_pen
        )
        scores.append({
            'phase_id': row['phase_id'],
            'pi_fraction': pi_fraction,
            'winding_index': winding_index,
            'low_entropy_fraction': low_ent_frac,
            'imbalance_fraction': imb_frac,
            'connectivity_penalty': conn_pen,
            'composite_score': comp_score
        })
        
    return track_stats, pd.DataFrame(scores)

def get_observables(V, par_op, stagg_z_op):
    pxs = np.real(np.sum(V.conj() * (par_op @ V), axis=0))
    szs = np.real(np.sum(V.conj() * (stagg_z_op @ V), axis=0))
    ents = []
    dim = V.shape[0]
    n_half = int(np.log2(dim) / 2)
    for k in range(dim):
        M = V[:, k].reshape(2**n_half, 2**n_half)
        rho_left = M @ M.conj().T
        eigvals = np.linalg.eigvalsh(rho_left)
        eigvals = eigvals[eigvals > 1e-15]
        ent = -np.sum(eigvals * np.log2(eigvals)) / n_half
        ents.append(ent)
    return pxs, szs, np.array(ents)

def compute_order_audit(hz, hx, tau_z, tau_x, phases_ord):
    Uz = scipy.linalg.expm(-1j * tau_z * hz)
    Ux = scipy.linalg.expm(-1j * tau_x * hx)
    U_ord = Ux @ Uz
    U_rev = Uz @ Ux
    phases_rev, _ = get_eigen(U_rev)
    span_ord = np.max(phases_ord) - np.min(phases_ord)
    span_rev = np.max(phases_rev) - np.min(phases_rev)
    diffs = circ_diff(phases_ord, phases_rev)
    rms = np.sqrt(np.mean(diffs**2))
    dim = hz.shape[0]
    fro_misfit = np.linalg.norm(U_ord - U_rev, 'fro') / np.sqrt(dim)
    comm_fro = np.linalg.norm(hx @ hz - hz @ hx, 'fro') / dim
    return span_ord, span_rev, rms, fro_misfit, comm_fro

def process(protocol, candidate_rules, score_weights):
    n_qubits = protocol['n_qubits']
    dim = 2**n_qubits
    par_pauli = ['X']*n_qubits
    par_op = SparsePauliOp(["".join(par_pauli)[::-1]], [1.0]).to_matrix()
    sz_paulis = []
    sz_coeffs = []
    for i in range(n_qubits):
        p = ['I']*n_qubits
        p[i] = 'Z'
        sz_paulis.append("".join(p)[::-1])
        sz_coeffs.append( ((-1)**i) / n_qubits )
    stagg_z_op = SparsePauliOp(sz_paulis, sz_coeffs).to_matrix()
    
    state_spectrum = []
    order_audit = []
    
    ds_data = {}
    
    for ds in protocol['drive_scales']:
        phases_list = []
        V_list = []
        ents_list = []
        szs_list = []
        for twist in protocol['twists']:
            hz, hx = build_hamiltonians(n_qubits, twist, protocol['jzz'], protocol['z_fields'], 
                                        protocol['g_base'], ds, protocol['x_bond'])
            Uz = scipy.linalg.expm(-1j * protocol['tau_z'] * hz)
            Ux = scipy.linalg.expm(-1j * protocol['tau_x'] * hx)
            U_ord = Ux @ Uz
            phases, V = get_eigen(U_ord)
            
            pxs, szs, ents = get_observables(V, par_op, stagg_z_op)
            
            for k in range(dim):
                state_spectrum.append({
                    'drive_scale': ds,
                    'twist': twist,
                    'state_index': k,
                    'quasienergy_rad': phases[k],
                    'parity_x': pxs[k],
                    'staggered_z': szs[k],
                    'half_chain_entropy': ents[k]
                })
                
            phases_list.append(phases)
            V_list.append(V)
            ents_list.append(ents)
            szs_list.append(szs)
            
            span_ord, span_rev, rms, fro_misfit, comm_fro = compute_order_audit(hz, hx, protocol['tau_z'], protocol['tau_x'], phases)
            order_audit.append({
                'drive_scale': ds,
                'twist': twist,
                'ordered_phase_span': span_ord,
                'reversed_phase_span': span_rev,
                'ordering_phase_rms': rms,
                'unitary_fro_misfit': fro_misfit,
                'commutator_fro_norm': comm_fro
            })
            
        ds_data[ds] = (phases_list, V_list, ents_list, szs_list)
        
    return state_spectrum, order_audit, ds_data

def select_best(candidate_scores_df):
    df = candidate_scores_df.copy()
    df = df.sort_values(by=['composite_score', 'drive_scale', 'phase_id'], ascending=[True, True, True]).reset_index(drop=True)
    best_row = df.iloc[0]
    runner_up = df.iloc[1]
    margin = runner_up['composite_score'] - best_row['composite_score']
    
    df['score_margin'] = np.nan
    df['selected'] = 'false'
    df.loc[0, 'score_margin'] = margin
    df.loc[0, 'selected'] = 'true'
    return df, best_row, runner_up, margin

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    os.makedirs(os.path.join(args.output_dir, 'code'), exist_ok=True)
    os.makedirs(os.path.join(args.output_dir, 'intermediate'), exist_ok=True)
    
    with open(os.path.join(args.data_dir, 'protocol.json')) as f:
        protocol = json.load(f)
        
    candidate_rules = pd.read_csv(os.path.join(args.data_dir, 'candidate_phase_rules.csv'))
    obs_weights_df = pd.read_csv(os.path.join(args.data_dir, 'observable_weights.csv'))
    
    expected_obs = {'pi_fraction', 'winding', 'low_entropy_fraction', 'imbalance_fraction', 'connectivity_penalty'}
    if set(obs_weights_df['observable']) != expected_obs:
        raise ValueError("observable_weights.csv does not contain the exact expected observables.")
    if obs_weights_df['weight'].isna().any() or not np.all(np.isfinite(obs_weights_df['weight'])):
        raise ValueError("observable_weights.csv contains non-finite weights.")
        
    score_weights = dict(zip(obs_weights_df['observable'], obs_weights_df['weight']))
    
    state_spectrum, order_audit, ds_data = process(protocol, candidate_rules, score_weights)
    
    # Process nominal scoring
    twist_tracks_all = []
    candidate_scores_all = []
    
    for ds in protocol['drive_scales']:
        phases_list, V_list, ents_list, szs_list = ds_data[ds]
        tracks, overlaps_along_track = solve_tracking(phases_list, V_list, szs_list, protocol['assignment_weights'])
        
        track_stats, scores_df = score_candidates(
            tracks, overlaps_along_track, phases_list, ents_list, szs_list,
            protocol['pi_window_rad'], protocol['entropy_cut'], protocol['imbalance_cut'],
            protocol['connectivity_overlap_threshold'], candidate_rules, score_weights
        )
        
        for stat in track_stats:
            stat['drive_scale'] = ds
            stat['twist_start'] = protocol['twists'][0]
            stat['twist_stop'] = protocol['twists'][-1]
            twist_tracks_all.append(stat)
            
        scores_df['drive_scale'] = ds
        candidate_scores_all.append(scores_df)
        
    cand_scores_df = pd.concat(candidate_scores_all, ignore_index=True)
    cand_scores_df, best_row, runner_up, margin = select_best(cand_scores_df)
    
    # Process sensitivity
    sensitivity_audit = []
    for i, sen in enumerate(protocol['sensitivity_grid']):
        sen_scores_all = []
        for ds in protocol['drive_scales']:
            phases_list, V_list, ents_list, szs_list = ds_data[ds]
            # Tracking depends on assignment_weights only, not the cuts
            tracks, overlaps_along_track = solve_tracking(phases_list, V_list, szs_list, protocol['assignment_weights'])
            _, scores_df = score_candidates(
                tracks, overlaps_along_track, phases_list, ents_list, szs_list,
                sen['pi_window_rad'], sen['entropy_cut'], sen['imbalance_cut'],
                protocol['connectivity_overlap_threshold'], candidate_rules, score_weights
            )
            scores_df['drive_scale'] = ds
            sen_scores_all.append(scores_df)
            
        sen_df = pd.concat(sen_scores_all, ignore_index=True)
        _, sen_best, sen_runner, sen_margin = select_best(sen_df)
        
        sensitivity_audit.append({
            'scenario_id': i,
            'scenario': sen['scenario'],
            'pi_window_rad': sen['pi_window_rad'],
            'entropy_cut': sen['entropy_cut'],
            'imbalance_cut': sen['imbalance_cut'],
            'selected_phase_id': sen_best['phase_id'],
            'selected_drive_scale': sen_best['drive_scale'],
            'selected_score': sen_best['composite_score'],
            'runner_up_phase_id': sen_runner['phase_id'],
            'score_margin': sen_margin
        })
        
    # Formatting and saving
    pd.DataFrame(state_spectrum).to_csv(os.path.join(args.output_dir, 'intermediate', 'state_spectrum.csv'), index=False, float_format='%.15g')
    
    twist_tracks_df = pd.DataFrame(twist_tracks_all)
    cols = ['drive_scale','track_id','twist_start','twist_stop','mean_overlap','phase_winding','pi_member_count','low_entropy_count','imbalance_count','connected']
    twist_tracks_df[cols].to_csv(os.path.join(args.output_dir, 'intermediate', 'twist_tracks.csv'), index=False, float_format='%.15g')
    
    score_cols = ['drive_scale','phase_id','pi_fraction','winding_index','low_entropy_fraction','imbalance_fraction','connectivity_penalty','composite_score','score_margin','selected']
    cand_scores_df[score_cols].to_csv(os.path.join(args.output_dir, 'intermediate', 'candidate_scores.csv'), index=False, float_format='%.15g')
    
    pd.DataFrame(sensitivity_audit).to_csv(os.path.join(args.output_dir, 'intermediate', 'sensitivity_audit.csv'), index=False, float_format='%.15g')
    pd.DataFrame(order_audit).to_csv(os.path.join(args.output_dir, 'intermediate', 'order_audit.csv'), index=False, float_format='%.15g')
    
    answer = {
        'selected_phase_id': str(best_row['phase_id']),
        'selected_drive_scale': float(best_row['drive_scale']),
        'selected_score_margin': float(margin),
        'selected_pi_fraction': float(best_row['pi_fraction']),
        'selected_winding_index': float(best_row['winding_index'])
    }
    with open(os.path.join(args.output_dir, 'answer.json'), 'w') as f:
        json.dump(answer, f, indent=2)
        
    target = os.path.join(args.output_dir, 'code', 'pipeline.py')
    if os.path.abspath(__file__) != os.path.abspath(target):
        shutil.copy(__file__, target)

if __name__ == '__main__':
    main()
