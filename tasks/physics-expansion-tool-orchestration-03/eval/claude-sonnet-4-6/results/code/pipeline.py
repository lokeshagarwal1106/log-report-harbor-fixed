#!/usr/bin/env python3
"""
Twisted kicked-spin-ring Floquet phase classification pipeline.

Usage:
    python pipeline.py --data-dir /home/agent/data --output-dir DIR
"""

import argparse
import json
import math
import os
import sys

import networkx as nx
import numpy as np
import pandas as pd
from qiskit.quantum_info import SparsePauliOp
from scipy.linalg import expm
from scipy.optimize import linear_sum_assignment


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(description="Floquet phase classification pipeline")
    p.add_argument("--data-dir", required=True, help="Directory containing input data")
    p.add_argument("--output-dir", required=True, help="Directory for output artifacts")
    return p.parse_args()


# ---------------------------------------------------------------------------
# Input loading and validation
# ---------------------------------------------------------------------------

REQUIRED_OBSERVABLES = frozenset([
    "pi_fraction", "winding", "low_entropy_fraction",
    "imbalance_fraction", "connectivity_penalty"
])

SPEC_COLS = [
    "drive_scale", "twist", "state_index", "quasienergy_rad",
    "parity_x", "staggered_z", "half_chain_entropy"
]
TRACK_COLS = [
    "drive_scale", "track_id", "twist_start", "twist_stop",
    "mean_overlap", "phase_winding", "pi_member_count",
    "low_entropy_count", "imbalance_count", "connected"
]
SCORE_COLS = [
    "drive_scale", "phase_id", "pi_fraction", "winding_index",
    "low_entropy_fraction", "imbalance_fraction", "connectivity_penalty",
    "composite_score", "score_margin", "selected"
]
SENS_COLS = [
    "scenario_id", "scenario", "pi_window_rad", "entropy_cut", "imbalance_cut",
    "selected_phase_id", "selected_drive_scale", "selected_score",
    "runner_up_phase_id", "score_margin"
]
AUDIT_COLS = [
    "drive_scale", "twist", "ordered_phase_span", "reversed_phase_span",
    "ordering_phase_rms", "unitary_fro_misfit", "commutator_fro_norm"
]


def load_inputs(data_dir):
    with open(os.path.join(data_dir, "protocol.json")) as f:
        proto = json.load(f)

    rules = pd.read_csv(os.path.join(data_dir, "candidate_phase_rules.csv"))
    obs_w = pd.read_csv(os.path.join(data_dir, "observable_weights.csv"))

    # Stage 4 contract: validate observable weights before any computation
    found = set(obs_w["observable"].tolist())
    if found != REQUIRED_OBSERVABLES:
        sys.exit(
            f"FATAL: observable_weights.csv has wrong observables.\n"
            f"  Required: {sorted(REQUIRED_OBSERVABLES)}\n"
            f"  Found:    {sorted(found)}"
        )
    for _, row in obs_w.iterrows():
        if not math.isfinite(float(row["weight"])):
            sys.exit(
                f"FATAL: observable '{row['observable']}' has non-finite weight {row['weight']}"
            )

    return proto, rules, obs_w


# ---------------------------------------------------------------------------
# Pauli string helpers  (Qiskit convention: qubit 0 at rightmost char position)
# ---------------------------------------------------------------------------

def make_pauli_str(n, ops):
    """
    Build n-qubit Pauli string.
    ops: {qubit_index: 'X'|'Y'|'Z'}  — identity elsewhere.
    Qubit 0 maps to the rightmost character (index n-1 from left).
    """
    chars = ["I"] * n
    for q, p in ops.items():
        chars[n - 1 - q] = p
    return "".join(chars)


# ---------------------------------------------------------------------------
# Hamiltonian builders (Stage 1: Qiskit Pauli operators)
# ---------------------------------------------------------------------------

def build_hz(n, jzz, z_fields, twist):
    """
    H_z: periodic ZZ ring (last bond scaled by cos(twist)),
    on-site Z fields, and boundary chiral XY/YX terms.
    """
    terms = []
    # Interior ZZ bonds i–(i+1) for i=0..n-2
    for i in range(n - 1):
        terms.append((make_pauli_str(n, {i: "Z", i + 1: "Z"}), -jzz))
    # Last bond (n-1)–0 with cos(twist) factor
    terms.append((make_pauli_str(n, {n - 1: "Z", 0: "Z"}), -jzz * math.cos(twist)))
    # On-site Z fields
    for i in range(n):
        terms.append((make_pauli_str(n, {i: "Z"}), float(z_fields[i])))
    # Boundary chiral terms
    terms.append((make_pauli_str(n, {n - 1: "X", 0: "Y"}), -0.19 * math.sin(twist)))
    terms.append((make_pauli_str(n, {n - 1: "Y", 0: "X"}), +0.19 * math.sin(twist)))
    return SparsePauliOp.from_list(terms)


def build_hx(n, g_base, drive_scale, x_bond, twist):
    """
    H_x: uniform transverse X field and nearest-neighbor XX couplings
    (open chain, i=0..n-2; no last-bond XX in H_x).
    """
    terms = []
    # Transverse X on every qubit
    for i in range(n):
        terms.append((make_pauli_str(n, {i: "X"}), -g_base * drive_scale))
    # Open-chain XX bonds
    for i in range(n - 1):
        coeff = x_bond * (1.0 + 0.12 * math.cos(twist + i))
        terms.append((make_pauli_str(n, {i: "X", i + 1: "X"}), coeff))
    return SparsePauliOp.from_list(terms)


# ---------------------------------------------------------------------------
# Observable operator matrices  (built once, reused for all eigenstates)
# ---------------------------------------------------------------------------

def get_observable_matrices(n):
    # X-parity: P_X = X_0 ⊗ X_1 ⊗ … ⊗ X_{n-1}  →  Pauli string all-X
    op_px = SparsePauliOp.from_list([("X" * n, 1.0)])
    # Staggered Z imbalance: sum_i (-1)^i Z_i / n
    stag_terms = [(make_pauli_str(n, {i: "Z"}), ((-1) ** i) / n) for i in range(n)]
    op_stag = SparsePauliOp.from_list(stag_terms)
    return op_px.to_matrix(), op_stag.to_matrix()


# ---------------------------------------------------------------------------
# Entropy helper
# ---------------------------------------------------------------------------

def half_chain_entropy(psi, half):
    """
    Normalized half-chain von Neumann entropy.
    Bipartition: left half = qubits {half, …, n-1} (rows),
                 right half = qubits {0, …, half-1} (cols).
    Normalization by half * ln(2).
    """
    psi_mat = psi.reshape(2 ** half, 2 ** half)
    sv = np.linalg.svd(psi_mat, compute_uv=False)
    sv2 = sv ** 2
    sv2 = sv2[sv2 > 1e-15]
    return float(-np.sum(sv2 * np.log(sv2)) / (half * math.log(2)))


# ---------------------------------------------------------------------------
# Circular distance (vectorized)
# ---------------------------------------------------------------------------

def circ_diff(a, b):
    """Circular distance between angles in [0, pi]; a and b may be arrays."""
    d = np.abs(np.asarray(a, dtype=float) - np.asarray(b, dtype=float))
    return np.where(d > np.pi, 2.0 * np.pi - d, d)


# ---------------------------------------------------------------------------
# Floquet diagonalization
# ---------------------------------------------------------------------------

def diag_floquet(U):
    """Eigenphases in (-pi, pi] and normalized eigvecs sorted by increasing phase."""
    vals, vecs = np.linalg.eig(U)
    # Normalize columns (should be unit for unitary U, but ensure numerical safety)
    vecs /= np.linalg.norm(vecs, axis=0, keepdims=True)
    phases = np.angle(vals)  # in (-pi, pi]
    idx = np.argsort(phases)
    return phases[idx], vecs[:, idx]


# ---------------------------------------------------------------------------
# Stage 1+2: Spectrum computation and order audit
# ---------------------------------------------------------------------------

def run_all_spectra(proto, op_px, op_stag):
    """
    For every (drive_scale, twist): build H_z and H_x via Qiskit,
    exponentiate with scipy, diagonalize, compute observables.
    Also compute the order-audit quantities (reversed product).

    Returns
    -------
    all_data  : dict (di, ti) -> {phases, eigvecs, stag_z, entropy}
    spec_rows : list of dicts  →  state_spectrum.csv
    audit_rows: list of dicts  →  order_audit.csv
    """
    n = proto["n_qubits"]
    tau_z, tau_x = proto["tau_z"], proto["tau_x"]
    jzz, g_base = proto["jzz"], proto["g_base"]
    z_fields, x_bond = proto["z_fields"], proto["x_bond"]
    twists, drive_scales = proto["twists"], proto["drive_scales"]
    half = n // 2
    dim = 2 ** n

    all_data = {}
    spec_rows = []
    audit_rows = []

    for di, ds in enumerate(drive_scales):
        for ti, twist in enumerate(twists):
            # ── Stage 1: Qiskit Pauli Hamiltonians ──────────────────────────
            Hz_op = build_hz(n, jzz, z_fields, twist)
            Hx_op = build_hx(n, g_base, ds, x_bond, twist)
            Hz = Hz_op.to_matrix()
            Hx = Hx_op.to_matrix()

            # Validate finite Hamiltonian matrices (Stage 4 contract)
            if not (np.all(np.isfinite(Hz)) and np.all(np.isfinite(Hx))):
                sys.exit(
                    f"FATAL: non-finite Hamiltonian at "
                    f"drive_scale={ds}, twist={twist}"
                )

            # ── Stage 2: scipy matrix exponentiation + diagonalization ──────
            U_z = expm(-1j * tau_z * Hz)  # exp(-i tau_z H_z)
            U_x = expm(-1j * tau_x * Hx)  # exp(-i tau_x H_x)

            # Declared ordered product: U = exp(-i tau_x H_x) exp(-i tau_z H_z)
            U_ord = U_x @ U_z
            # Reversed product for audit only (not used in phase tracking/scoring)
            U_rev = U_z @ U_x

            phases, eigvecs = diag_floquet(U_ord)

            if not np.all(np.isfinite(eigvecs)):
                sys.exit(
                    f"FATAL: non-finite eigenvectors at "
                    f"drive_scale={ds}, twist={twist}"
                )

            # ── Per-eigenstate observables ───────────────────────────────────
            # Vectorized expectation values
            parity_x = np.real(np.diag(eigvecs.conj().T @ op_px @ eigvecs))
            stag_z = np.real(np.diag(eigvecs.conj().T @ op_stag @ eigvecs))
            entropy = np.array([half_chain_entropy(eigvecs[:, s], half)
                                 for s in range(dim)])

            for s in range(dim):
                spec_rows.append({
                    "drive_scale": ds,
                    "twist": twist,
                    "state_index": s,
                    "quasienergy_rad": float(phases[s]),
                    "parity_x": float(parity_x[s]),
                    "staggered_z": float(stag_z[s]),
                    "half_chain_entropy": float(entropy[s]),
                })

            all_data[(di, ti)] = {
                "phases": phases,
                "eigvecs": eigvecs,
                "stag_z": stag_z,
                "entropy": entropy,
            }

            # ── Order audit ──────────────────────────────────────────────────
            phases_rev = np.sort(np.angle(np.linalg.eigvals(U_rev)))
            cd = circ_diff(phases, phases_rev)  # element-wise on sorted lists
            comm = Hx @ Hz - Hz @ Hx           # [H_x, H_z]

            audit_rows.append({
                "drive_scale": ds,
                "twist": twist,
                "ordered_phase_span": float(phases[-1] - phases[0]),
                "reversed_phase_span": float(phases_rev[-1] - phases_rev[0]),
                "ordering_phase_rms": float(np.sqrt(np.mean(cd ** 2))),
                "unitary_fro_misfit": float(
                    np.linalg.norm(U_ord - U_rev, "fro") / np.sqrt(dim)
                ),
                "commutator_fro_norm": float(
                    np.linalg.norm(comm, "fro") / dim
                ),
            })

    return all_data, spec_rows, audit_rows


# ---------------------------------------------------------------------------
# Stage 2: One-to-one state tracking across twist grid
# ---------------------------------------------------------------------------

def assign_tracks(all_data, proto, di):
    """
    Global one-to-one assignment across consecutive twists for drive scale di.
    Uses scipy linear_sum_assignment (Hungarian algorithm).

    Returns list of per-track dicts containing
    phases, stag_z, entropy, and consecutive overlaps as numpy arrays.
    """
    twists = proto["twists"]
    n_twists = len(twists)
    aw = proto["assignment_weights"]
    ov_w, ph_w, iz_w = aw["overlap"], aw["phase"], aw["imbalance"]

    all_phases = [all_data[(di, ti)]["phases"] for ti in range(n_twists)]
    all_eigvecs = [all_data[(di, ti)]["eigvecs"] for ti in range(n_twists)]
    all_stag_z = [all_data[(di, ti)]["stag_z"] for ti in range(n_twists)]
    all_entropy = [all_data[(di, ti)]["entropy"] for ti in range(n_twists)]
    n_states = len(all_phases[0])

    # track_idx[track_id][twist_t] = state index at that twist
    track_idx = [[s] for s in range(n_states)]
    current = list(range(n_states))  # current state index per track

    for t in range(n_twists - 1):
        pa, pb = all_phases[t], all_phases[t + 1]
        va, vb = all_eigvecs[t], all_eigvecs[t + 1]
        za, zb = all_stag_z[t], all_stag_z[t + 1]

        overlaps = np.abs(va.conj().T @ vb)            # (n_states, n_states)
        pd_mat = circ_diff(pa.reshape(-1, 1), pb.reshape(1, -1)) / np.pi
        iz_mat = np.abs(za.reshape(-1, 1) - zb.reshape(1, -1))
        cost = ov_w * (1.0 - overlaps) + ph_w * pd_mat + iz_w * iz_mat

        # Validate one-to-one assignment feasibility
        if cost.shape != (n_states, n_states):
            sys.exit(
                f"FATAL: cost matrix shape {cost.shape} != "
                f"({n_states},{n_states}) at t={t}"
            )

        _, col_ind = linear_sum_assignment(cost)  # global optimal assignment

        new_current = [None] * n_states
        for tid in range(n_states):
            st = current[tid]
            st1 = col_ind[st]
            new_current[tid] = st1
            track_idx[tid].append(st1)
        current = new_current

    # Build per-track data arrays for downstream analysis
    tracks = []
    for tid in range(n_states):
        idx = track_idx[tid]
        phases_seq = np.array([all_phases[t][idx[t]] for t in range(n_twists)])
        stag_seq = np.array([all_stag_z[t][idx[t]] for t in range(n_twists)])
        ent_seq = np.array([all_entropy[t][idx[t]] for t in range(n_twists)])
        ovl_seq = np.array([
            float(abs(np.dot(
                all_eigvecs[t][:, idx[t]].conj(),
                all_eigvecs[t + 1][:, idx[t + 1]]
            )))
            for t in range(n_twists - 1)
        ])
        tracks.append({
            "track_id": tid,
            "phases": phases_seq,
            "stag_z": stag_seq,
            "entropy": ent_seq,
            "overlaps": ovl_seq,
        })
    return tracks


# ---------------------------------------------------------------------------
# Stage 3: Track statistics (NetworkX connectivity check)
# ---------------------------------------------------------------------------

def compute_track_stats(tracks, twists, proto, ds,
                        pi_window_rad=None, ent_cut=None, imb_cut=None):
    """
    Compute track-level statistics using the given cut parameters.
    Uses NetworkX to validate connected track graphs (Stage 3).

    Returns list of dicts formatted for twist_tracks.csv.
    """
    if pi_window_rad is None:
        pi_window_rad = proto["pi_window_rad"]
    if ent_cut is None:
        ent_cut = proto["entropy_cut"]
    if imb_cut is None:
        imb_cut = proto["imbalance_cut"]
    conn_thresh = proto["connectivity_overlap_threshold"]
    n_twists = len(twists)
    rows = []

    for td in tracks:
        tid = td["track_id"]
        ph = td["phases"]       # (n_twists,)
        sz = td["stag_z"]       # (n_twists,)
        ent = td["entropy"]     # (n_twists,)
        ovl = td["overlaps"]    # (n_twists-1,)

        mean_overlap = float(np.mean(ovl))

        # Phase winding via numpy.unwrap
        unwrapped = np.unwrap(ph)
        phase_winding = float((unwrapped[-1] - unwrapped[0]) / (2.0 * np.pi))

        # Pi-window membership: |eigenphase| > pi - pi_window_rad
        in_pi = np.abs(ph) > (np.pi - pi_window_rad)
        pi_cnt = int(np.sum(in_pi))
        le_cnt = int(np.sum(in_pi & (ent < ent_cut)))
        im_cnt = int(np.sum(in_pi & (np.abs(sz) > imb_cut)))

        # Stage 3: NetworkX connectivity of the track graph
        G = nx.Graph()
        G.add_nodes_from(range(n_twists))
        for t in range(n_twists - 1):
            if ovl[t] > conn_thresh:
                G.add_edge(t, t + 1)
        connected = nx.is_connected(G)

        rows.append({
            "drive_scale": ds,
            "track_id": tid,
            "twist_start": float(twists[0]),
            "twist_stop": float(twists[-1]),
            "mean_overlap": mean_overlap,
            "phase_winding": phase_winding,
            "pi_member_count": pi_cnt,
            "low_entropy_count": le_cnt,
            "imbalance_count": im_cnt,
            "connected": "true" if connected else "false",
        })
    return rows


# ---------------------------------------------------------------------------
# Stage 4: Candidate scoring (pandas rule/weight tables)
# ---------------------------------------------------------------------------

def score_candidates(track_rows, rules_df, proto, ds):
    """
    Compute composite scores for each candidate phase rule for drive scale ds.
    Returns list of dicts formatted for candidate_scores.csv.
    """
    sw = proto["score_weights"]
    ds_tracks = [r for r in track_rows if r["drive_scale"] == ds]
    n_total = len(ds_tracks)
    pi_tracks = [r for r in ds_tracks if r["pi_member_count"] > 0]
    n_pi = len(pi_tracks)

    # Summary observables
    if n_pi == 0:
        pf, wi, lef, imf, cp = 0.0, 0.0, 0.0, 0.0, 1.0
    else:
        pf = n_pi / n_total
        wi = float(np.mean([abs(r["phase_winding"]) for r in pi_tracks]))
        lef = sum(1 for r in pi_tracks if r["low_entropy_count"] > 0) / n_pi
        imf = sum(1 for r in pi_tracks if r["imbalance_count"] > 0) / n_pi
        n_disc = sum(1 for r in pi_tracks if r["connected"] == "false")
        cp = n_disc / n_pi

    rows = []
    for _, rule in rules_df.iterrows():
        score = (
            sw["pi_fraction"]  * abs(pf  - float(rule["target_pi_fraction"])) +
            sw["winding"]      * abs(wi  - float(rule["target_winding"])) +
            sw["entropy"]      * abs(lef - float(rule["target_low_entropy_fraction"])) +
            sw["imbalance"]    * abs(imf - float(rule["target_imbalance_fraction"])) +
            sw["connectivity"] * cp
        )
        # Validate finite composite scores (Stage 4 contract)
        if not math.isfinite(score):
            sys.exit(
                f"FATAL: non-finite composite score for "
                f"drive_scale={ds}, phase_id={rule['phase_id']}"
            )
        rows.append({
            "drive_scale": ds,
            "phase_id": str(rule["phase_id"]),
            "pi_fraction": pf,
            "winding_index": wi,
            "low_entropy_fraction": lef,
            "imbalance_fraction": imf,
            "connectivity_penalty": cp,
            "composite_score": float(score),
            "score_margin": np.nan,
            "selected": "false",
        })
    return rows


def select_best(all_score_rows):
    """
    Find the globally best (drive_scale, phase_id) by smallest composite score.
    Tie-break: smaller drive_scale, then lexicographic phase_id.
    Returns updated DataFrame, best row, and score margin.
    """
    df = pd.DataFrame(all_score_rows, columns=SCORE_COLS)
    df_sorted = df.sort_values(
        ["composite_score", "drive_scale", "phase_id"], ascending=True
    ).reset_index(drop=True)

    best = df_sorted.iloc[0]
    runner_up = df_sorted.iloc[1]
    margin = float(runner_up["composite_score"]) - float(best["composite_score"])

    # Mark selected row and set score_margin in the original DataFrame
    mask = (
        (df["drive_scale"] == best["drive_scale"]) &
        (df["phase_id"] == best["phase_id"])
    )
    df.loc[mask, "selected"] = "true"
    df.loc[mask, "score_margin"] = margin

    # Validate agreement between answer and candidate_scores (Stage 4 contract)
    sel_rows = df[df["selected"] == "true"]
    if len(sel_rows) != 1:
        sys.exit(f"FATAL: expected exactly 1 selected row, got {len(sel_rows)}")

    df_out = df.sort_values(
        ["composite_score", "drive_scale", "phase_id"]
    )[SCORE_COLS]
    return df_out, best, margin


# ---------------------------------------------------------------------------
# Sensitivity scenarios
# ---------------------------------------------------------------------------

def run_sensitivity(cached_tracks, proto, rules_df, drive_scales, twists):
    """
    Recompute track statistics, phase scoring, and final selection for each
    sensitivity scenario. Track assignments are unchanged (they depend only
    on assignment_weights, which sensitivity scenarios do not modify).

    Returns list of dicts formatted for sensitivity_audit.csv.
    """
    rows = []
    for sc_id, scenario in enumerate(proto["sensitivity_grid"]):
        sc_pi = float(scenario["pi_window_rad"])
        sc_ent = float(scenario["entropy_cut"])
        sc_imb = float(scenario["imbalance_cut"])

        sc_score_rows = []
        for di, ds in enumerate(drive_scales):
            tr = compute_track_stats(
                cached_tracks[di], twists, proto, ds, sc_pi, sc_ent, sc_imb
            )
            sc_score_rows.extend(score_candidates(tr, rules_df, proto, ds))

        sc_df = pd.DataFrame(sc_score_rows).sort_values(
            ["composite_score", "drive_scale", "phase_id"]
        ).reset_index(drop=True)

        sc_best = sc_df.iloc[0]
        sc_ru = sc_df.iloc[1]
        sc_margin = float(sc_ru["composite_score"]) - float(sc_best["composite_score"])

        rows.append({
            "scenario_id": sc_id,
            "scenario": str(scenario["scenario"]),
            "pi_window_rad": sc_pi,
            "entropy_cut": sc_ent,
            "imbalance_cut": sc_imb,
            "selected_phase_id": str(sc_best["phase_id"]),
            "selected_drive_scale": float(sc_best["drive_scale"]),
            "selected_score": float(sc_best["composite_score"]),
            "runner_up_phase_id": str(sc_ru["phase_id"]),
            "score_margin": sc_margin,
        })
    return rows


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main():
    args = parse_args()
    data_dir = args.data_dir
    output_dir = args.output_dir

    os.makedirs(os.path.join(output_dir, "intermediate"), exist_ok=True)
    os.makedirs(os.path.join(output_dir, "code"), exist_ok=True)

    # ── Load and validate inputs ─────────────────────────────────────────────
    print("Loading inputs...")
    proto, rules_df, obs_w = load_inputs(data_dir)
    n = proto["n_qubits"]
    drive_scales = proto["drive_scales"]
    twists = proto["twists"]

    # ── Stage 1: Build observable operator matrices ──────────────────────────
    print("Building observable matrices...")
    op_px, op_stag = get_observable_matrices(n)

    # ── Stages 1+2: Compute spectra and order audit ──────────────────────────
    print(f"Computing spectra ({len(drive_scales)} drive scales × {len(twists)} twists)...")
    all_data, spec_rows, audit_rows = run_all_spectra(proto, op_px, op_stag)

    # Validate completeness of spectrum data
    expected_spec = len(drive_scales) * len(twists) * (2 ** n)
    if len(spec_rows) != expected_spec:
        sys.exit(f"FATAL: expected {expected_spec} spectrum rows, got {len(spec_rows)}")

    # Write state_spectrum.csv
    spec_df = pd.DataFrame(spec_rows, columns=SPEC_COLS).sort_values(
        ["drive_scale", "twist", "state_index"]
    )
    spec_df.to_csv(
        os.path.join(output_dir, "intermediate", "state_spectrum.csv"),
        index=False, float_format="%.15g"
    )
    print(f"  Written state_spectrum.csv  ({len(spec_df)} rows)")

    # Write order_audit.csv
    audit_df = pd.DataFrame(audit_rows, columns=AUDIT_COLS).sort_values(
        ["drive_scale", "twist"]
    )
    audit_df.to_csv(
        os.path.join(output_dir, "intermediate", "order_audit.csv"),
        index=False, float_format="%.15g"
    )
    print(f"  Written order_audit.csv      ({len(audit_df)} rows)")

    # ── Stage 2: State tracking  +  Stage 3: Connectivity  ──────────────────
    print("Tracking eigenstates across twist grid...")
    all_track_rows = []
    all_score_rows = []
    cached_tracks = {}

    for di, ds in enumerate(drive_scales):
        tracks = assign_tracks(all_data, proto, di)
        cached_tracks[di] = tracks
        tr = compute_track_stats(tracks, twists, proto, ds)
        all_track_rows.extend(tr)
        sr = score_candidates(tr, rules_df, proto, ds)
        all_score_rows.extend(sr)

    # Write twist_tracks.csv
    track_df = pd.DataFrame(all_track_rows, columns=TRACK_COLS).sort_values(
        ["drive_scale", "track_id"]
    )
    track_df.to_csv(
        os.path.join(output_dir, "intermediate", "twist_tracks.csv"),
        index=False, float_format="%.15g"
    )
    print(f"  Written twist_tracks.csv     ({len(track_df)} rows)")

    # ── Stage 4: Candidate scoring and global selection ──────────────────────
    score_df, best_row, margin = select_best(all_score_rows)
    score_df.to_csv(
        os.path.join(output_dir, "intermediate", "candidate_scores.csv"),
        index=False, float_format="%.15g"
    )
    print(f"  Written candidate_scores.csv ({len(score_df)} rows)")

    # Write answer.json
    answer = {
        "selected_phase_id": str(best_row["phase_id"]),
        "selected_drive_scale": float(best_row["drive_scale"]),
        "selected_score_margin": float(margin),
        "selected_pi_fraction": float(best_row["pi_fraction"]),
        "selected_winding_index": float(best_row["winding_index"]),
    }
    with open(os.path.join(output_dir, "answer.json"), "w") as f:
        json.dump(answer, f, indent=2)
    print(f"  Written answer.json")
    print(f"    selected_phase_id    : {answer['selected_phase_id']}")
    print(f"    selected_drive_scale : {answer['selected_drive_scale']}")
    print(f"    selected_score_margin: {answer['selected_score_margin']:.8f}")
    print(f"    selected_pi_fraction : {answer['selected_pi_fraction']:.8f}")
    print(f"    selected_winding_index: {answer['selected_winding_index']:.8f}")

    # ── Stage 4: Sensitivity audit ───────────────────────────────────────────
    print("Running sensitivity scenarios...")
    sens_rows = run_sensitivity(cached_tracks, proto, rules_df, drive_scales, twists)
    sens_df = pd.DataFrame(sens_rows, columns=SENS_COLS).sort_values("scenario_id")
    sens_df.to_csv(
        os.path.join(output_dir, "intermediate", "sensitivity_audit.csv"),
        index=False, float_format="%.15g"
    )
    print(f"  Written sensitivity_audit.csv ({len(sens_df)} rows)")

    print("\nPipeline complete.")
    return answer


if __name__ == "__main__":
    main()
