#!/usr/bin/env python3

import argparse
import json
import math
import shutil
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from qiskit.quantum_info import SparsePauliOp
from scipy.linalg import expm, schur
from scipy.optimize import linear_sum_assignment


CONNECTIVITY_THRESHOLD = 0.18
FLOAT_FORMAT = "%.12g"


def parse_args():
    parser = argparse.ArgumentParser(description="Finite-size Floquet phase classifier")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def finite_array(array):
    return np.isfinite(array.real).all() and np.isfinite(array.imag).all()


def wrap_phase(angle):
    wrapped = ((angle + np.pi) % (2.0 * np.pi)) - np.pi
    if wrapped <= -np.pi + 1e-12:
        return np.pi
    return wrapped


def circular_phase_difference(a, b):
    return np.abs(np.angle(np.exp(1j * (a - b))))


def build_pauli_label(n_qubits, ops):
    chars = ["I"] * n_qubits
    for qubit, pauli in ops.items():
        chars[n_qubits - 1 - qubit] = pauli
    return "".join(chars)


def sparse_term_matrix(n_qubits, term_list):
    return SparsePauliOp.from_list(term_list).simplify().to_matrix()


def build_hamiltonian_matrices(protocol, drive_scale, twist):
    n_qubits = int(protocol["n_qubits"])
    jzz = float(protocol["jzz"])
    g_base = float(protocol["g_base"])
    x_bond = float(protocol["x_bond"])
    z_fields = protocol["z_fields"]

    hz_terms = []
    for site in range(n_qubits):
        neighbor = (site + 1) % n_qubits
        coeff = -jzz
        if site == n_qubits - 1:
            coeff *= math.cos(twist)
        hz_terms.append((build_pauli_label(n_qubits, {site: "Z", neighbor: "Z"}), coeff))
    for site, field in enumerate(z_fields):
        hz_terms.append((build_pauli_label(n_qubits, {site: "Z"}), float(field)))
    chiral = 0.19 * math.sin(twist)
    hz_terms.append((build_pauli_label(n_qubits, {n_qubits - 1: "X", 0: "Y"}), -chiral))
    hz_terms.append((build_pauli_label(n_qubits, {n_qubits - 1: "Y", 0: "X"}), chiral))

    hx_terms = []
    transverse = -g_base * drive_scale
    for site in range(n_qubits):
        hx_terms.append((build_pauli_label(n_qubits, {site: "X"}), transverse))
    for site in range(n_qubits):
        neighbor = (site + 1) % n_qubits
        coeff = x_bond * (1.0 + 0.12 * math.cos(twist + site))
        hx_terms.append((build_pauli_label(n_qubits, {site: "X", neighbor: "X"}), coeff))

    hz_matrix = sparse_term_matrix(n_qubits, hz_terms)
    hx_matrix = sparse_term_matrix(n_qubits, hx_terms)
    return hz_matrix, hx_matrix


def validate_hamiltonian(name, matrix):
    require(finite_array(matrix), f"{name} contains non-finite values")
    require(
        np.allclose(matrix, matrix.conj().T, rtol=1e-10, atol=1e-10),
        f"{name} is not Hermitian",
    )


def validate_unitary(unitary):
    dim = unitary.shape[0]
    ident = np.eye(dim, dtype=complex)
    require(finite_array(unitary), "Floquet unitary contains non-finite values")
    require(
        np.allclose(unitary.conj().T @ unitary, ident, rtol=1e-9, atol=1e-9),
        "Floquet unitary failed unitarity validation",
    )


def half_chain_entropy(vector, n_qubits):
    dim_half = 2 ** (n_qubits // 2)
    reshaped = vector.reshape(dim_half, dim_half)
    rho_left = reshaped @ reshaped.conj().T
    eigenvalues = np.linalg.eigvalsh(rho_left).real
    eigenvalues = np.clip(eigenvalues, 0.0, 1.0)
    nonzero = eigenvalues[eigenvalues > 1e-15]
    entropy = -np.sum(nonzero * np.log(nonzero))
    return float(entropy / np.log(dim_half))


def build_observable_matrices(n_qubits):
    parity_x = sparse_term_matrix(n_qubits, [(build_pauli_label(n_qubits, {q: "X" for q in range(n_qubits)}), 1.0)])
    imbalance_terms = []
    for site in range(n_qubits):
        coeff = ((-1) ** site) / n_qubits
        imbalance_terms.append((build_pauli_label(n_qubits, {site: "Z"}), coeff))
    staggered_z = sparse_term_matrix(n_qubits, imbalance_terms)
    return parity_x, staggered_z


def diagonalize_floquet(unitary):
    schur_tri, schur_vecs = schur(unitary, output="complex")
    eigenvalues = np.diag(schur_tri)
    offdiag = schur_tri - np.diag(eigenvalues)
    require(
        np.max(np.abs(offdiag)) < 1e-7,
        "Schur form is not sufficiently diagonal for the Floquet unitary",
    )
    residual = np.max(np.abs(unitary @ schur_vecs - schur_vecs * eigenvalues[np.newaxis, :]))
    require(residual < 1e-7, "Floquet eigenvectors failed residual validation")
    norms = np.sum(np.abs(schur_vecs) ** 2, axis=0)
    require(np.allclose(norms, 1.0, rtol=1e-9, atol=1e-9), "Eigenvectors are not normalized")

    phases = np.array([wrap_phase(np.angle(value)) for value in eigenvalues], dtype=float)
    order = np.argsort(phases, kind="mergesort")
    return phases[order], schur_vecs[:, order]


def compute_spectrum(protocol, drive_scale, twist, parity_x_matrix, staggered_z_matrix):
    hz_matrix, hx_matrix = build_hamiltonian_matrices(protocol, drive_scale, twist)
    validate_hamiltonian("H_z", hz_matrix)
    validate_hamiltonian("H_x", hx_matrix)

    tau_z = float(protocol["tau_z"])
    tau_x = float(protocol["tau_x"])
    unitary = expm(-1j * tau_x * hx_matrix) @ expm(-1j * tau_z * hz_matrix)
    validate_unitary(unitary)

    phases, eigenvectors = diagonalize_floquet(unitary)
    n_qubits = int(protocol["n_qubits"])
    parity_values = []
    imbalance_values = []
    entropy_values = []
    for state_index in range(eigenvectors.shape[1]):
        vector = eigenvectors[:, state_index]
        parity = np.vdot(vector, parity_x_matrix @ vector)
        imbalance = np.vdot(vector, staggered_z_matrix @ vector)
        entropy = half_chain_entropy(vector, n_qubits)
        parity_values.append(float(np.real_if_close(parity, tol=1000)))
        imbalance_values.append(float(np.real_if_close(imbalance, tol=1000)))
        entropy_values.append(entropy)

    return {
        "phases": phases,
        "vectors": eigenvectors,
        "parity_x": np.array(parity_values, dtype=float),
        "staggered_z": np.array(imbalance_values, dtype=float),
        "entropy": np.array(entropy_values, dtype=float),
    }


def build_assignment(prev_data, next_data, assignment_weights):
    overlap_matrix = np.abs(prev_data["vectors"].conj().T @ next_data["vectors"])
    phase_diff = circular_phase_difference(
        prev_data["phases"][:, np.newaxis],
        next_data["phases"][np.newaxis, :],
    )
    imbalance_diff = np.abs(
        prev_data["staggered_z"][:, np.newaxis] - next_data["staggered_z"][np.newaxis, :]
    )
    cost_matrix = (
        float(assignment_weights["overlap"]) * (1.0 - overlap_matrix)
        + float(assignment_weights["phase"]) * (phase_diff / np.pi)
        + float(assignment_weights["imbalance"]) * imbalance_diff
    )
    require(finite_array(cost_matrix), "Assignment cost matrix contains non-finite values")
    row_ind, col_ind = linear_sum_assignment(cost_matrix)
    require(np.array_equal(np.sort(row_ind), np.arange(cost_matrix.shape[0])), "Assignment rows are incomplete")
    require(np.array_equal(np.sort(col_ind), np.arange(cost_matrix.shape[1])), "Assignment columns are incomplete")
    permutation = np.empty(cost_matrix.shape[0], dtype=int)
    permutation[row_ind] = col_ind
    return {
        "permutation": permutation,
        "assigned_overlap": overlap_matrix[np.arange(cost_matrix.shape[0]), permutation],
    }


def classify_drive_scale(drive_scale, twists, spectra_by_twist, protocol_window, assignment_weights):
    assignments = []
    for left, right in zip(twists[:-1], twists[1:]):
        assignments.append(build_assignment(spectra_by_twist[left], spectra_by_twist[right], assignment_weights))

    n_states = len(spectra_by_twist[twists[0]]["phases"])
    track_rows = []
    for track_id in range(n_states):
        state_positions = [track_id]
        adjacent_overlaps = []
        current_index = track_id
        graph = nx.Graph()
        graph.add_nodes_from(range(len(twists)))
        for twist_index, assignment in enumerate(assignments):
            overlap = float(assignment["assigned_overlap"][current_index])
            adjacent_overlaps.append(overlap)
            next_index = int(assignment["permutation"][current_index])
            if overlap >= CONNECTIVITY_THRESHOLD:
                graph.add_edge(twist_index, twist_index + 1, weight=overlap)
            state_positions.append(next_index)
            current_index = next_index

        connected = nx.is_connected(graph)
        expected_connected = all(value >= CONNECTIVITY_THRESHOLD for value in adjacent_overlaps)
        require(connected == expected_connected, "NetworkX connectivity does not match the thresholded path graph")

        phases = []
        pi_member_count = 0
        low_entropy_count = 0
        imbalance_count = 0
        for twist, state_index in zip(twists, state_positions):
            state_data = spectra_by_twist[twist]
            phase = float(state_data["phases"][state_index])
            entropy = float(state_data["entropy"][state_index])
            imbalance = float(state_data["staggered_z"][state_index])
            phases.append(phase)
            in_pi_window = circular_phase_difference(phase, np.pi) <= protocol_window["pi_window_rad"] + 1e-12
            if in_pi_window:
                pi_member_count += 1
                if entropy <= protocol_window["entropy_cut"] + 1e-12:
                    low_entropy_count += 1
                if abs(imbalance) >= protocol_window["imbalance_cut"] - 1e-12:
                    imbalance_count += 1

        mean_overlap = float(np.mean(adjacent_overlaps))
        unwrapped_phases = np.unwrap(np.array(phases, dtype=float))
        phase_winding = float((unwrapped_phases[-1] - unwrapped_phases[0]) / (2.0 * np.pi))
        track_rows.append(
            {
                "drive_scale": float(drive_scale),
                "track_id": int(track_id),
                "twist_start": float(twists[0]),
                "twist_stop": float(twists[-1]),
                "mean_overlap": mean_overlap,
                "phase_winding": phase_winding,
                "pi_member_count": int(pi_member_count),
                "low_entropy_count": int(low_entropy_count),
                "imbalance_count": int(imbalance_count),
                "connected_bool": bool(connected),
            }
        )

    track_df = pd.DataFrame(track_rows)
    pi_tracks = track_df[track_df["pi_member_count"] > 0].copy()
    pi_fraction = float(len(pi_tracks) / len(track_df))
    if len(pi_tracks) == 0:
        winding_index = 0.0
        low_entropy_fraction = 0.0
        imbalance_fraction = 0.0
        connectivity_penalty = 1.0
    else:
        winding_index = float(np.mean(np.abs(pi_tracks["phase_winding"].to_numpy(dtype=float))))
        low_entropy_fraction = float(np.mean((pi_tracks["low_entropy_count"] > 0).to_numpy(dtype=float)))
        imbalance_fraction = float(np.mean((pi_tracks["imbalance_count"] > 0).to_numpy(dtype=float)))
        connectivity_penalty = float(np.mean((~pi_tracks["connected_bool"]).to_numpy(dtype=float)))

    return track_df, {
        "drive_scale": float(drive_scale),
        "pi_fraction": pi_fraction,
        "winding_index": winding_index,
        "low_entropy_fraction": low_entropy_fraction,
        "imbalance_fraction": imbalance_fraction,
        "connectivity_penalty": connectivity_penalty,
    }


def score_candidates(summary_df, candidate_rules_df, score_weights):
    merged = summary_df.merge(candidate_rules_df, how="cross")
    merged["composite_score"] = (
        float(score_weights["pi_fraction"]) * (merged["pi_fraction"] - merged["target_pi_fraction"]).abs()
        + float(score_weights["winding"]) * (merged["winding_index"] - merged["target_winding"]).abs()
        + float(score_weights["entropy"]) * (merged["low_entropy_fraction"] - merged["target_low_entropy_fraction"]).abs()
        + float(score_weights["imbalance"]) * (merged["imbalance_fraction"] - merged["target_imbalance_fraction"]).abs()
        + float(score_weights["connectivity"]) * merged["connectivity_penalty"]
    )
    require(np.isfinite(merged["composite_score"]).all(), "Composite scores contain non-finite values")
    merged = merged.sort_values(["composite_score", "drive_scale", "phase_id"], kind="mergesort").reset_index(drop=True)
    require(len(merged) >= 2, "Expected at least two candidate score rows")
    selected_row = merged.iloc[0]
    runner_up_row = merged.iloc[1]
    merged["selected"] = "false"
    merged["score_margin"] = ""
    merged.loc[0, "selected"] = "true"
    merged.loc[0, "score_margin"] = float(runner_up_row["composite_score"] - selected_row["composite_score"])
    return merged, selected_row, runner_up_row


def load_inputs(data_dir):
    protocol = json.loads((data_dir / "protocol.json").read_text())
    candidate_rules = pd.read_csv(data_dir / "candidate_phase_rules.csv")
    observable_weights = pd.read_csv(data_dir / "observable_weights.csv")
    return protocol, candidate_rules, observable_weights


def validate_inputs(protocol, candidate_rules, observable_weights):
    require(int(protocol["n_qubits"]) % 2 == 0, "Half-chain entropy requires an even number of qubits")
    require(len(protocol["z_fields"]) == int(protocol["n_qubits"]), "z_fields length does not match n_qubits")
    require(len(protocol["twists"]) >= 2, "At least two twists are required for tracking")
    require(len(protocol["drive_scales"]) >= 1, "At least one drive scale is required")
    require(candidate_rules["phase_id"].is_unique, "Candidate phase identifiers must be unique")

    weight_aliases = {
        "pi_fraction": "pi_fraction",
        "winding": "winding",
        "entropy": "low_entropy_fraction",
        "imbalance": "imbalance_fraction",
        "connectivity": "connectivity_penalty",
    }
    protocol_weights_df = pd.DataFrame(
        [
            {"observable": weight_aliases[key], "protocol_weight": value}
            for key, value in protocol["score_weights"].items()
        ]
    )
    joined = observable_weights.merge(protocol_weights_df, on="observable", how="inner")
    require(len(joined) == len(observable_weights), "observable_weights.csv is missing protocol score weights")
    for _, row in joined.iterrows():
        require(
            math.isclose(float(row["weight"]), float(row["protocol_weight"]), rel_tol=1e-12, abs_tol=1e-12),
            f"Weight mismatch for observable {row['observable']}",
        )


def write_csv(dataframe, path):
    dataframe.to_csv(path, index=False, float_format=FLOAT_FORMAT, na_rep="")


def ensure_output_layout(output_dir):
    (output_dir / "code").mkdir(parents=True, exist_ok=True)
    (output_dir / "intermediate").mkdir(parents=True, exist_ok=True)


def copy_pipeline(output_dir):
    destination = output_dir / "code" / "pipeline.py"
    source = Path(__file__).resolve()
    if source != destination.resolve():
        shutil.copy2(source, destination)


def main():
    args = parse_args()
    data_dir = args.data_dir.resolve()
    output_dir = args.output_dir.resolve()
    ensure_output_layout(output_dir)

    protocol, candidate_rules_df, observable_weights_df = load_inputs(data_dir)
    validate_inputs(protocol, candidate_rules_df, observable_weights_df)

    n_qubits = int(protocol["n_qubits"])
    twists = [float(value) for value in protocol["twists"]]
    drive_scales = [float(value) for value in protocol["drive_scales"]]
    assignment_weights = protocol["assignment_weights"]
    nominal_window = {
        "pi_window_rad": float(protocol["pi_window_rad"]),
        "entropy_cut": float(protocol["entropy_cut"]),
        "imbalance_cut": float(protocol["imbalance_cut"]),
    }

    parity_x_matrix, staggered_z_matrix = build_observable_matrices(n_qubits)
    state_rows = []
    spectra_by_drive = {}
    for drive_scale in drive_scales:
        spectra_by_twist = {}
        for twist in twists:
            spectrum = compute_spectrum(protocol, drive_scale, twist, parity_x_matrix, staggered_z_matrix)
            spectra_by_twist[twist] = spectrum
            for state_index, phase in enumerate(spectrum["phases"]):
                state_rows.append(
                    {
                        "drive_scale": drive_scale,
                        "twist": twist,
                        "state_index": int(state_index),
                        "quasienergy_rad": float(phase),
                        "parity_x": float(spectrum["parity_x"][state_index]),
                        "staggered_z": float(spectrum["staggered_z"][state_index]),
                        "half_chain_entropy": float(spectrum["entropy"][state_index]),
                    }
                )
        spectra_by_drive[drive_scale] = spectra_by_twist

    state_spectrum_df = pd.DataFrame(state_rows).sort_values(
        ["drive_scale", "twist", "state_index"], kind="mergesort"
    ).reset_index(drop=True)
    expected_rows = len(drive_scales) * len(twists) * (2 ** n_qubits)
    require(len(state_spectrum_df) == expected_rows, "state_spectrum.csv row count is inconsistent")

    track_frames = []
    summary_rows = []
    for drive_scale in drive_scales:
        track_df, summary = classify_drive_scale(
            drive_scale,
            twists,
            spectra_by_drive[drive_scale],
            nominal_window,
            assignment_weights,
        )
        track_frames.append(track_df)
        summary_rows.append(summary)

    twist_tracks_df = pd.concat(track_frames, ignore_index=True).sort_values(
        ["drive_scale", "track_id"], kind="mergesort"
    ).reset_index(drop=True)
    twist_tracks_df["connected"] = np.where(twist_tracks_df["connected_bool"], "true", "false")
    twist_tracks_output = twist_tracks_df[
        [
            "drive_scale",
            "track_id",
            "twist_start",
            "twist_stop",
            "mean_overlap",
            "phase_winding",
            "pi_member_count",
            "low_entropy_count",
            "imbalance_count",
            "connected",
        ]
    ].copy()

    summary_df = pd.DataFrame(summary_rows).sort_values(["drive_scale"], kind="mergesort").reset_index(drop=True)
    scored_candidates_df, selected_row, runner_up_row = score_candidates(
        summary_df,
        candidate_rules_df[["phase_id", "target_pi_fraction", "target_winding", "target_low_entropy_fraction", "target_imbalance_fraction"]],
        protocol["score_weights"],
    )
    require(scored_candidates_df["selected"].eq("true").sum() == 1, "Exactly one candidate must be selected")
    candidate_scores_output = scored_candidates_df[
        [
            "drive_scale",
            "phase_id",
            "pi_fraction",
            "winding_index",
            "low_entropy_fraction",
            "imbalance_fraction",
            "connectivity_penalty",
            "composite_score",
            "score_margin",
            "selected",
        ]
    ].copy()

    selected_output_row = candidate_scores_output[candidate_scores_output["selected"] == "true"].iloc[0]
    require(
        selected_output_row["phase_id"] == selected_row["phase_id"]
        and math.isclose(float(selected_output_row["drive_scale"]), float(selected_row["drive_scale"]), rel_tol=0.0, abs_tol=1e-12),
        "Selected answer does not agree with candidate_scores.csv",
    )

    sensitivity_rows = []
    for scenario_id, scenario in enumerate(protocol["sensitivity_grid"]):
        scenario_window = {
            "pi_window_rad": float(scenario["pi_window_rad"]),
            "entropy_cut": float(scenario["entropy_cut"]),
            "imbalance_cut": float(scenario["imbalance_cut"]),
        }
        scenario_summaries = []
        for drive_scale in drive_scales:
            _, scenario_summary = classify_drive_scale(
                drive_scale,
                twists,
                spectra_by_drive[drive_scale],
                scenario_window,
                assignment_weights,
            )
            scenario_summaries.append(scenario_summary)
        scenario_summary_df = pd.DataFrame(scenario_summaries)
        _, scenario_selected, scenario_runner_up = score_candidates(
            scenario_summary_df,
            candidate_rules_df[["phase_id", "target_pi_fraction", "target_winding", "target_low_entropy_fraction", "target_imbalance_fraction"]],
            protocol["score_weights"],
        )
        sensitivity_rows.append(
            {
                "scenario_id": int(scenario_id),
                "scenario": str(scenario["scenario"]),
                "pi_window_rad": scenario_window["pi_window_rad"],
                "entropy_cut": scenario_window["entropy_cut"],
                "imbalance_cut": scenario_window["imbalance_cut"],
                "selected_phase_id": str(scenario_selected["phase_id"]),
                "selected_drive_scale": float(scenario_selected["drive_scale"]),
                "selected_score": float(scenario_selected["composite_score"]),
                "runner_up_phase_id": str(scenario_runner_up["phase_id"]),
                "score_margin": float(scenario_runner_up["composite_score"] - scenario_selected["composite_score"]),
            }
        )

    sensitivity_audit_df = pd.DataFrame(sensitivity_rows).sort_values(["scenario_id"], kind="mergesort").reset_index(drop=True)
    require(
        np.array_equal(sensitivity_audit_df["scenario_id"].to_numpy(dtype=int), np.arange(len(sensitivity_audit_df))),
        "Sensitivity scenario identifiers are inconsistent",
    )

    answer = {
        "selected_phase_id": str(selected_row["phase_id"]),
        "selected_drive_scale": float(selected_row["drive_scale"]),
        "selected_score_margin": float(runner_up_row["composite_score"] - selected_row["composite_score"]),
        "selected_pi_fraction": float(selected_row["pi_fraction"]),
        "selected_winding_index": float(selected_row["winding_index"]),
    }

    report_lines = [
        "# Floquet Phase Classification",
        "",
        "## Workflow",
        "",
        f"- Qiskit `SparsePauliOp.from_list(...).simplify().to_matrix()` built `H_z` and `H_x` for `n_qubits={n_qubits}`, `tau_z={protocol['tau_z']}`, `tau_x={protocol['tau_x']}`, `jzz={protocol['jzz']}`, `g_base={protocol['g_base']}`, `x_bond={protocol['x_bond']}`, drive scales `{drive_scales}`, and twists `{twists}` with qubit 0 at the rightmost Pauli-string position.",
        "- SciPy `scipy.linalg.expm` formed the dense Floquet unitary `U = exp(-i tau_x H_x) exp(-i tau_z H_z)`, `scipy.linalg.schur(output=\"complex\")` provided sorted quasienergies and orthonormal eigenvectors, and `scipy.optimize.linear_sum_assignment` solved each consecutive-twist global one-to-one tracking problem with the protocol assignment weights.",
        f"- NetworkX `nx.is_connected` evaluated a thresholded track graph with overlap threshold `{CONNECTIVITY_THRESHOLD}` for every tracked state across the twist sweep.",
        "- pandas cross-joined drive-scale summaries with the candidate phase table, computed composite scores from the protocol score weights, and reran the full tracking-plus-scoring selection for each sensitivity scenario rather than copying the nominal result.",
        "",
        "## Scientific Interpretation",
        "",
        "- Quasienergy isolates near-`pi` Floquet structure, global X parity checks a nontrivial symmetry-resolved response, staggered Z imbalance tests finite-size sublattice order, and half-chain entropy distinguishes localized/ordered states from strongly mixed states in this closed-system unitary problem.",
        "- Twist tracking is required because the phase label is defined by how finite-size eigenstates evolve through the boundary twist grid rather than by any single twist point. The winding diagnostic detects spectral flow, while the connectivity check suppresses labels supported only by broken or weak-overlap tracks.",
        "",
        "## Decision",
        "",
        f"- Selected phase: `{selected_row['phase_id']}` at drive scale `{selected_row['drive_scale']:.12g}` with composite score `{selected_row['composite_score']:.12g}` and score margin `{(runner_up_row['composite_score'] - selected_row['composite_score']):.12g}`.",
        f"- Selected summary values: `pi_fraction={selected_row['pi_fraction']:.12g}`, `winding_index={selected_row['winding_index']:.12g}`, `low_entropy_fraction={selected_row['low_entropy_fraction']:.12g}`, `imbalance_fraction={selected_row['imbalance_fraction']:.12g}`, `connectivity_penalty={selected_row['connectivity_penalty']:.12g}`.",
        f"- Nearest alternative: `{runner_up_row['phase_id']}` at drive scale `{runner_up_row['drive_scale']:.12g}` with composite score `{runner_up_row['composite_score']:.12g}`.",
        "",
        "## Sensitivity",
        "",
    ]
    for row in sensitivity_audit_df.itertuples(index=False):
        report_lines.append(
            f"- Scenario `{row.scenario}` (`pi_window_rad={row.pi_window_rad:.12g}`, `entropy_cut={row.entropy_cut:.12g}`, `imbalance_cut={row.imbalance_cut:.12g}`) selected `{row.selected_phase_id}` at drive scale `{row.selected_drive_scale:.12g}` with score `{row.selected_score:.12g}` and margin `{row.score_margin:.12g}` against runner-up `{row.runner_up_phase_id}`."
        )
    report_lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- This conclusion is limited to the mounted six-site spin ring, the supplied twist and drive grids, the specified Hamiltonian coefficients, the candidate-rule targets, and closed-system unitary dynamics without dissipation or larger-system extrapolation.",
        ]
    )

    write_csv(state_spectrum_df, output_dir / "intermediate" / "state_spectrum.csv")
    write_csv(twist_tracks_output, output_dir / "intermediate" / "twist_tracks.csv")
    write_csv(candidate_scores_output, output_dir / "intermediate" / "candidate_scores.csv")
    write_csv(sensitivity_audit_df, output_dir / "intermediate" / "sensitivity_audit.csv")
    (output_dir / "answer.json").write_text(json.dumps(answer, indent=2, sort_keys=False) + "\n")
    (output_dir / "report.md").write_text("\n".join(report_lines) + "\n")
    copy_pipeline(output_dir)


if __name__ == "__main__":
    main()
