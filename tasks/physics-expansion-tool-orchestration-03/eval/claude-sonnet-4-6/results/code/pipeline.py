#!/usr/bin/env python3
"""
Floquet phase classification pipeline for a twisted kicked spin ring.

Usage:
    python pipeline.py --data-dir /home/agent/data --output-dir /home/agent/results
"""
import argparse
import json
import os
import sys
import numpy as np
import pandas as pd
import scipy.linalg as sla
from scipy.optimize import linear_sum_assignment
import networkx as nx
from qiskit.quantum_info import SparsePauliOp, Operator


# ── Pauli string helpers ──────────────────────────────────────────────────────

def _ps(n, ops):
    """n-qubit Pauli string; qubit q is at position (n-1-q) from the left."""
    ch = list('I' * n)
    for q, p in ops:
        ch[n - 1 - q] = p
    return ''.join(ch)


# ── Hamiltonian construction ──────────────────────────────────────────────────

def hz_matrix(n, jzz, z_fields, twist):
    """
    H_z = -jzz * sum_{i=0}^{n-2} Z_i Z_{i+1}
          - jzz*cos(twist) * Z_{n-1} Z_0
          + sum_i z_fields[i] * Z_i
          - 0.19*sin(twist) * X_{n-1} Y_0
          + 0.19*sin(twist) * Y_{n-1} X_0
    Qubit 0 at the rightmost Pauli-string position.
    """
    terms = []
    # Bulk ZZ bonds
    for i in range(n - 1):
        terms.append((_ps(n, [(i, 'Z'), (i + 1, 'Z')]), -jzz))
    # Last periodic bond with twist modulation
    terms.append((_ps(n, [(n - 1, 'Z'), (0, 'Z')]), -jzz * np.cos(twist)))
    # On-site Z fields
    for i, h in enumerate(z_fields):
        terms.append((_ps(n, [(i, 'Z')]), float(h)))
    # Boundary chiral terms
    st = np.sin(twist)
    terms.append((_ps(n, [(n - 1, 'X'), (0, 'Y')]), -0.19 * st))
    terms.append((_ps(n, [(n - 1, 'Y'), (0, 'X')]),  0.19 * st))
    H = Operator(SparsePauliOp.from_list(terms)).data
    if not np.all(np.isfinite(H)):
        raise ValueError("H_z contains non-finite entries")
    if not np.allclose(H, H.conj().T, atol=1e-10):
        raise ValueError(f"H_z is not Hermitian (max dev {np.max(np.abs(H - H.conj().T))})")
    return H


def hx_matrix(n, g_base, ds, x_bond, twist):
    """
    H_x = -g_base*ds * sum_i X_i
          + sum_{i=0}^{n-1} x_bond*(1+0.12*cos(twist+i)) * X_i X_{(i+1)%n}
    """
    terms = []
    coeff_x = -g_base * ds
    for i in range(n):
        terms.append((_ps(n, [(i, 'X')]), coeff_x))
    for i in range(n):
        j = (i + 1) % n
        coeff_xx = x_bond * (1.0 + 0.12 * np.cos(twist + i))
        terms.append((_ps(n, [(i, 'X'), (j, 'X')]), coeff_xx))
    H = Operator(SparsePauliOp.from_list(terms)).data
    if not np.all(np.isfinite(H)):
        raise ValueError("H_x contains non-finite entries")
    if not np.allclose(H, H.conj().T, atol=1e-10):
        raise ValueError(f"H_x is not Hermitian (max dev {np.max(np.abs(H - H.conj().T))})")
    return H


def floquet_unitary(Hz, Hx, tau_z, tau_x):
    """U = exp(-i tau_x H_x) exp(-i tau_z H_z)."""
    Uz = sla.expm(-1j * tau_z * Hz)
    Ux = sla.expm(-1j * tau_x * Hx)
    U = Ux @ Uz
    dim = U.shape[0]
    dev = np.max(np.abs(U @ U.conj().T - np.eye(dim)))
    if dev > 1e-7:
        raise ValueError(f"Floquet operator not unitary (max dev {dev:.2e})")
    return U


# ── Spectrum ──────────────────────────────────────────────────────────────────

def diagonalize(U):
    """
    Eigendecompose unitary U.
    Returns (phases, eigvecs) sorted by increasing eigenphase in (-pi, pi].
    """
    eigvals, eigvecs = np.linalg.eig(U)
    # Normalize columns
    norms = np.linalg.norm(eigvecs, axis=0)
    eigvecs = eigvecs / norms[None, :]
    # Validate
    max_dev = np.max(np.abs(np.sum(np.abs(eigvecs) ** 2, axis=0) - 1.0))
    if max_dev > 1e-8:
        raise ValueError(f"Eigenvectors not normalized (max dev {max_dev:.2e})")
    phases = np.angle(eigvals)  # in (-pi, pi]
    idx = np.argsort(phases)
    return phases[idx], eigvecs[:, idx]


def observables(psis, n_qubits):
    """
    For each eigenvector (column of psis):
      - global X-parity: <psi| prod_i X_i |psi>
      - staggered Z: <psi| sum_i (-1)^i Z_i / n |psi>
      - normalized half-chain von Neumann entropy (left qubits 0..n//2-1)
    Returns arrays (parity_x, staggered_z, entropy).
    """
    n = n_qubits
    ns = psis.shape[1]
    n_half = n // 2
    dh = 2 ** n_half
    log_dh = np.log(float(dh))

    Px_op = Operator(SparsePauliOp.from_list([('X' * n, 1.0)])).data
    sz_terms = [(_ps(n, [(i, 'Z')]), (-1.0) ** i / n) for i in range(n)]
    Sz_op = Operator(SparsePauliOp.from_list(sz_terms)).data

    # Batch matrix-vector products
    Px_psis = Px_op @ psis   # (dim, ns)
    Sz_psis = Sz_op @ psis   # (dim, ns)

    px_arr = np.real(np.einsum('ik,ik->k', psis.conj(), Px_psis))
    sz_arr = np.real(np.einsum('ik,ik->k', psis.conj(), Sz_psis))
    ent_arr = np.zeros(ns)

    dim = psis.shape[0]
    # Reshape: state index = right_half * dh + left_half
    # Left half = qubits 0..n//2-1 (least significant bits)
    for k in range(ns):
        pm = psis[:, k].reshape(dh, dh)   # (right_half_idx, left_half_idx)
        rho_L = pm.conj().T @ pm           # (dh, dh), density matrix of left half
        eigs = np.real(np.linalg.eigvalsh(rho_L))
        eigs = eigs[eigs > 1e-15]
        ent_arr[k] = -np.sum(eigs * np.log(eigs)) / log_dh

    return px_arr, sz_arr, ent_arr


# ── State tracking (assignment) ───────────────────────────────────────────────

def assign_states(phases_a, psis_a, stag_a, phases_b, psis_b, stag_b, w):
    """
    Global 1-1 assignment from states at twist t to states at twist t+1.
    Cost = overlap_w*(1-|<a|b>|) + phase_w*circ_diff/pi + imbalance_w*|sz_a - sz_b|
    Returns (assignment[k] = j means state k in a -> state j in b, overlap_matrix).
    """
    ov = np.abs(psis_a.conj().T @ psis_b)  # (n, n), ov[i,j] = |<a_i|b_j>|

    # Circular phase difference (vectorized)
    d = phases_b[None, :] - phases_a[:, None]
    d = (d + np.pi) % (2 * np.pi) - np.pi
    phase_diff = np.abs(d)  # (n, n)

    sz_diff = np.abs(stag_a[:, None] - stag_b[None, :])  # (n, n)

    cost = (w['overlap'] * (1.0 - ov) +
            w['phase'] * phase_diff / np.pi +
            w['imbalance'] * sz_diff)

    _, col = linear_sum_assignment(cost)
    return col, ov


# ── Track building ────────────────────────────────────────────────────────────

def build_tracks(dim, n_twists, twists, spectrum, w,
                 pi_window_rad, entropy_cut, imbalance_cut):
    """
    Build tracks across the twist grid for one drive scale.

    spectrum: list of (phases, psis, stag_z, parity_x, entropy) per twist index.

    Returns list of track dicts (one per initial state index = track_id).
    """
    # Compute assignments between consecutive twists
    assignments = []   # assignments[t][k] = j  (state k at t -> state j at t+1)
    ov_mats = []       # ov_mats[t] shape (dim, dim)
    for t in range(n_twists - 1):
        ph_a, ps_a, sz_a, _, _ = spectrum[t]
        ph_b, ps_b, sz_b, _, _ = spectrum[t + 1]
        asgn, ov = assign_states(ph_a, ps_a, sz_a, ph_b, ps_b, sz_b, w)
        assignments.append(asgn)
        ov_mats.append(ov)

    tracks = []
    for k in range(dim):
        # Follow the track
        path = [k]
        cur = k
        for t in range(n_twists - 1):
            cur = assignments[t][cur]
            path.append(cur)

        # Adjacent overlaps along the track
        adj_ov = [float(ov_mats[t][path[t], path[t + 1]])
                  for t in range(n_twists - 1)]
        mean_ov = float(np.mean(adj_ov))

        # Phase winding via unwrapping
        track_ph = np.array([spectrum[t][0][path[t]] for t in range(n_twists)])
        unwrapped = np.unwrap(track_ph)
        winding = float((unwrapped[-1] - unwrapped[0]) / (2 * np.pi))

        # Pi-window membership and derived counts
        pi_cnt = low_e_cnt = imb_cnt = 0
        for t in range(n_twists):
            ph = spectrum[t][0][path[t]]
            en = spectrum[t][4][path[t]]
            sz = spectrum[t][2][path[t]]
            if abs(abs(ph) - np.pi) < pi_window_rad:
                pi_cnt += 1
                if en < entropy_cut:
                    low_e_cnt += 1
                if abs(sz) > imbalance_cut:
                    imb_cnt += 1

        # Track graph connectivity via NetworkX (overlap threshold 0.18)
        G = nx.Graph()
        G.add_nodes_from(range(n_twists))
        for t in range(n_twists - 1):
            if adj_ov[t] >= 0.18:
                G.add_edge(t, t + 1)
        connected = nx.is_connected(G)

        tracks.append({
            'track_id': k,
            'twist_start': float(twists[0]),
            'twist_stop': float(twists[-1]),
            'mean_overlap': mean_ov,
            'phase_winding': winding,
            'pi_member_count': pi_cnt,
            'low_entropy_count': low_e_cnt,
            'imbalance_count': imb_cnt,
            'connected': connected,
        })

    return tracks


# ── Scoring ───────────────────────────────────────────────────────────────────

def score_tracks(tracks, candidates, sw, n_twists):
    """
    Compute composite scores against each candidate phase rule.

    A track is a 'pi track' if pi_member_count == n_twists (all twist points in window).
    Summary values:
      pi_fraction           = n_pi / n_total
      winding_index         = mean |winding| over pi tracks
      low_entropy_fraction  = fraction of pi tracks where all points are low-entropy
      imbalance_fraction    = fraction of pi tracks where all points are high-imbalance
      connectivity_penalty  = fraction of pi tracks that are disconnected
    """
    n_total = len(tracks)
    pi_tracks = [t for t in tracks if t['pi_member_count'] == n_twists]
    n_pi = len(pi_tracks)

    if n_pi == 0:
        pf = mw = lef = imbf = 0.0
        cp = 1.0
    else:
        pf = n_pi / n_total
        mw = float(np.mean([abs(t['phase_winding']) for t in pi_tracks]))
        lef = sum(1 for t in pi_tracks if t['low_entropy_count'] == n_twists) / n_pi
        imbf = sum(1 for t in pi_tracks if t['imbalance_count'] == n_twists) / n_pi
        n_disc = sum(1 for t in pi_tracks if not t['connected'])
        cp = n_disc / n_pi

    rows = []
    for _, cand in candidates.iterrows():
        comp = (sw['pi_fraction'] * abs(pf  - cand['target_pi_fraction']) +
                sw['winding']     * abs(mw  - cand['target_winding']) +
                sw['entropy']     * abs(lef - cand['target_low_entropy_fraction']) +
                sw['imbalance']   * abs(imbf - cand['target_imbalance_fraction']) +
                sw['connectivity'] * cp)
        if not np.isfinite(comp):
            raise ValueError(f"Non-finite composite score for {cand['phase_id']}")
        rows.append({
            'phase_id': cand['phase_id'],
            'pi_fraction': pf,
            'winding_index': mw,
            'low_entropy_fraction': lef,
            'imbalance_fraction': imbf,
            'connectivity_penalty': cp,
            'composite_score': comp,
        })
    return rows


# ── Main pipeline ─────────────────────────────────────────────────────────────

def run(data_dir, output_dir):
    os.makedirs(os.path.join(output_dir, 'intermediate'), exist_ok=True)
    os.makedirs(os.path.join(output_dir, 'code'), exist_ok=True)

    # Load inputs
    with open(os.path.join(data_dir, 'protocol.json')) as f:
        P = json.load(f)
    candidates = pd.read_csv(os.path.join(data_dir, 'candidate_phase_rules.csv'))

    n          = int(P['n_qubits'])
    dim        = 2 ** n
    twists     = P['twists']
    dscales    = P['drive_scales']
    n_twists   = len(twists)
    w          = P['assignment_weights']
    sw         = P['score_weights']
    pw0        = float(P['pi_window_rad'])
    ec0        = float(P['entropy_cut'])
    ic0        = float(P['imbalance_cut'])

    # ── Stage 1: Build spectrum ───────────────────────────────────────────────
    print("Stage 1: Building Floquet spectrum …")
    spectrum_rows = []
    all_spec = {}   # ds -> [tuple per twist]

    for ds in dscales:
        all_spec[ds] = []
        for ti, twist in enumerate(twists):
            Hz = hz_matrix(n, P['jzz'], P['z_fields'], twist)
            Hx = hx_matrix(n, P['g_base'], ds, P['x_bond'], twist)
            U  = floquet_unitary(Hz, Hx, P['tau_z'], P['tau_x'])
            phases, psis = diagonalize(U)
            parity_x, stag_z, entropy = observables(psis, n)
            all_spec[ds].append((phases, psis, stag_z, parity_x, entropy))
            for si in range(dim):
                spectrum_rows.append({
                    'drive_scale':       ds,
                    'twist':             twist,
                    'state_index':       si,
                    'quasienergy_rad':   phases[si],
                    'parity_x':          parity_x[si],
                    'staggered_z':       stag_z[si],
                    'half_chain_entropy': entropy[si],
                })

    spec_df = (pd.DataFrame(spectrum_rows)
               .sort_values(['drive_scale', 'twist', 'state_index'])
               .reset_index(drop=True))
    spec_path = os.path.join(output_dir, 'intermediate', 'state_spectrum.csv')
    spec_df.to_csv(spec_path, index=False, float_format='%.15g')
    print(f"  Wrote {spec_path}  ({len(spec_df)} rows)")

    # ── Stage 2: Track states (nominal cuts) ──────────────────────────────────
    print("Stage 2: Tracking states across twist grid …")
    track_rows = []
    all_score_rows = []

    for ds in dscales:
        spec = all_spec[ds]
        tracks = build_tracks(dim, n_twists, twists, spec, w, pw0, ec0, ic0)
        score_list = score_tracks(tracks, candidates, sw, n_twists)
        for t in tracks:
            track_rows.append({
                'drive_scale':      ds,
                'track_id':         t['track_id'],
                'twist_start':      t['twist_start'],
                'twist_stop':       t['twist_stop'],
                'mean_overlap':     t['mean_overlap'],
                'phase_winding':    t['phase_winding'],
                'pi_member_count':  t['pi_member_count'],
                'low_entropy_count': t['low_entropy_count'],
                'imbalance_count':  t['imbalance_count'],
                'connected':        'true' if t['connected'] else 'false',
            })
        for s in score_list:
            all_score_rows.append({'drive_scale': ds, **s})

    tracks_df = (pd.DataFrame(track_rows)
                 .sort_values(['drive_scale', 'track_id'])
                 .reset_index(drop=True))
    track_path = os.path.join(output_dir, 'intermediate', 'twist_tracks.csv')
    tracks_df.to_csv(track_path, index=False, float_format='%.15g')
    print(f"  Wrote {track_path}  ({len(tracks_df)} rows)")

    # ── Stage 3: Score candidates and select ──────────────────────────────────
    print("Stage 3: Scoring against candidate phase rules …")
    scores_df = pd.DataFrame(all_score_rows)

    # Global selection: smallest composite score, then smaller drive_scale, then lex phase_id
    sorted_scores = scores_df.sort_values(
        ['composite_score', 'drive_scale', 'phase_id']).reset_index(drop=True)
    sel_row   = sorted_scores.iloc[0]
    rup_row   = sorted_scores.iloc[1]
    sel_ds    = sel_row['drive_scale']
    sel_pid   = sel_row['phase_id']
    sel_score = float(sel_row['composite_score'])
    rup_score = float(rup_row['composite_score'])
    score_margin = rup_score - sel_score

    # Validate agreement
    assert score_margin >= -1e-12, f"Negative score margin {score_margin}"

    # Annotate
    scores_df['selected'] = 'false'
    sel_mask = ((scores_df['drive_scale'] == sel_ds) &
                (scores_df['phase_id']    == sel_pid))
    scores_df.loc[sel_mask, 'selected'] = 'true'
    scores_df['score_margin'] = np.nan
    scores_df.loc[sel_mask, 'score_margin'] = score_margin

    scores_df = scores_df.sort_values(
        ['composite_score', 'drive_scale', 'phase_id']).reset_index(drop=True)

    # Reorder columns to spec
    col_order = ['drive_scale', 'phase_id', 'pi_fraction', 'winding_index',
                 'low_entropy_fraction', 'imbalance_fraction',
                 'connectivity_penalty', 'composite_score', 'score_margin', 'selected']
    scores_df = scores_df[col_order]
    scores_path = os.path.join(output_dir, 'intermediate', 'candidate_scores.csv')
    scores_df.to_csv(scores_path, index=False, float_format='%.15g')
    print(f"  Wrote {scores_path}  ({len(scores_df)} rows)")
    print(f"  Selected: {sel_pid} @ drive_scale={sel_ds} (score={sel_score:.6f}, margin={score_margin:.6f})")

    # ── Stage 4: Sensitivity audit ────────────────────────────────────────────
    print("Stage 4: Sensitivity audit …")
    sens_rows = []
    for si, scen in enumerate(P['sensitivity_grid']):
        pw = float(scen['pi_window_rad'])
        ec = float(scen['entropy_cut'])
        ic = float(scen['imbalance_cut'])

        sc_all = []
        for ds in dscales:
            spec = all_spec[ds]
            # Recompute tracks with scenario cuts (same spectrum / assignments logic)
            sc_tracks = build_tracks(dim, n_twists, twists, spec, w, pw, ec, ic)
            sc_scores = score_tracks(sc_tracks, candidates, sw, n_twists)
            for s in sc_scores:
                sc_all.append({'drive_scale': ds, **s})

        sc_df = (pd.DataFrame(sc_all)
                 .sort_values(['composite_score', 'drive_scale', 'phase_id'])
                 .reset_index(drop=True))
        sc_sel = sc_df.iloc[0]
        sc_rup = sc_df.iloc[1]
        sc_margin = float(sc_rup['composite_score']) - float(sc_sel['composite_score'])

        sens_rows.append({
            'scenario_id':         si,
            'scenario':            scen['scenario'],
            'pi_window_rad':       pw,
            'entropy_cut':         ec,
            'imbalance_cut':       ic,
            'selected_phase_id':   sc_sel['phase_id'],
            'selected_drive_scale': float(sc_sel['drive_scale']),
            'selected_score':      float(sc_sel['composite_score']),
            'runner_up_phase_id':  sc_rup['phase_id'],
            'score_margin':        sc_margin,
        })

    sens_df = (pd.DataFrame(sens_rows)
               .sort_values('scenario_id')
               .reset_index(drop=True))
    sens_path = os.path.join(output_dir, 'intermediate', 'sensitivity_audit.csv')
    sens_df.to_csv(sens_path, index=False, float_format='%.15g')
    print(f"  Wrote {sens_path}  ({len(sens_df)} rows)")

    # ── Answer ────────────────────────────────────────────────────────────────
    sel_full = scores_df[scores_df['selected'] == 'true'].iloc[0]

    # Cross-validate: answer fields must agree with candidate_scores.csv
    assert str(sel_full['phase_id']) == sel_pid
    assert float(sel_full['drive_scale']) == float(sel_ds)

    answer = {
        'selected_phase_id':    str(sel_full['phase_id']),
        'selected_drive_scale': float(sel_full['drive_scale']),
        'selected_score_margin': float(score_margin),
        'selected_pi_fraction':  float(sel_full['pi_fraction']),
        'selected_winding_index': float(sel_full['winding_index']),
    }
    ans_path = os.path.join(output_dir, 'answer.json')
    with open(ans_path, 'w') as f:
        json.dump(answer, f, indent=2)
    print(f"  Wrote {ans_path}")
    print(f"\nFinal answer: {json.dumps(answer, indent=2)}")
    return answer


def main():
    parser = argparse.ArgumentParser(
        description='Floquet phase classification for a twisted kicked spin ring')
    parser.add_argument('--data-dir',   required=True,
                        help='Directory containing protocol.json, candidate_phase_rules.csv, etc.')
    parser.add_argument('--output-dir', required=True,
                        help='Directory where all artifacts will be written')
    args = parser.parse_args()
    run(args.data_dir, args.output_dir)


if __name__ == '__main__':
    main()
