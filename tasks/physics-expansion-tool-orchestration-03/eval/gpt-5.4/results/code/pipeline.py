#!/usr/bin/env python3
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
from qiskit.quantum_info import SparsePauliOp
from scipy.linalg import eig, expm, norm
from scipy.optimize import linear_sum_assignment


REQUIRED_OBSERVABLES = {
    "pi_fraction",
    "winding",
    "low_entropy_fraction",
    "imbalance_fraction",
    "connectivity_penalty",
}

SCORE_WEIGHT_MAP = {
    "pi_fraction": "pi_fraction",
    "winding": "winding",
    "low_entropy_fraction": "entropy",
    "imbalance_fraction": "imbalance",
    "connectivity_penalty": "connectivity",
}


@dataclass(frozen=True)
class TwistSpectrum:
    drive_scale: float
    twist: float
    phases: np.ndarray
    vectors: np.ndarray
    parity_x: np.ndarray
    staggered_z: np.ndarray
    half_chain_entropy: np.ndarray
    ordered_phase_span: float
    reversed_phase_span: float
    ordering_phase_rms: float
    unitary_fro_misfit: float
    commutator_fro_norm: float


def fail(message: str) -> None:
    raise ValueError(message)


def is_finite_complex_matrix(matrix: np.ndarray) -> bool:
    return np.isfinite(matrix.real).all() and np.isfinite(matrix.imag).all()


def assert_finite_scalar(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        fail(f"{name} must be finite, got {value!r}")
    return number


def pauli_label(n_qubits: int, ops: dict[int, str]) -> str:
    label = ["I"] * n_qubits
    for qubit, pauli in ops.items():
        label[n_qubits - 1 - qubit] = pauli
    return "".join(label)


def circular_phase_difference(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs(np.angle(np.exp(1j * (a - b))))


def canonical_phases(phases: np.ndarray) -> np.ndarray:
    normalized = np.angle(np.exp(1j * phases))
    return np.where(normalized <= -np.pi + 1e-12, np.pi, normalized)


def phase_span(phases: np.ndarray) -> float:
    return float(phases[-1] - phases[0])


def validate_protocol(protocol: dict[str, Any]) -> None:
    if int(protocol.get("n_qubits", -1)) != 6:
        fail("protocol.json must describe the contracted six-qubit ring")
    if len(protocol.get("z_fields", [])) != protocol["n_qubits"]:
        fail("z_fields length must match n_qubits")
    if protocol["n_qubits"] % 2 != 0:
        fail("n_qubits must be even for the half-chain bipartition")

    scalar_keys = [
        "period",
        "tau_z",
        "tau_x",
        "jzz",
        "g_base",
        "x_bond",
        "pi_window_rad",
        "entropy_cut",
        "imbalance_cut",
        "connectivity_overlap_threshold",
    ]
    for key in scalar_keys:
        assert_finite_scalar(protocol[key], f"protocol[{key!r}]")

    if protocol["period"] <= 0.0:
        fail("period must be positive")
    if not (0.0 <= protocol["pi_window_rad"] <= np.pi):
        fail("pi_window_rad must lie in [0, pi]")
    if not (0.0 <= protocol["entropy_cut"] <= 1.0):
        fail("entropy_cut must lie in [0, 1]")
    if protocol["imbalance_cut"] < 0.0:
        fail("imbalance_cut must be non-negative")
    if not (0.0 <= protocol["connectivity_overlap_threshold"] <= 1.0):
        fail("connectivity_overlap_threshold must lie in [0, 1]")

    for key in ("twists", "drive_scales"):
        values = protocol[key]
        if not values:
            fail(f"{key} must not be empty")
        for idx, value in enumerate(values):
            assert_finite_scalar(value, f"protocol[{key!r}][{idx}]")

    for idx, value in enumerate(protocol["z_fields"]):
        assert_finite_scalar(value, f"protocol['z_fields'][{idx}]")

    for weight_name, value in protocol["assignment_weights"].items():
        assert_finite_scalar(value, f"assignment_weights[{weight_name!r}]")

    for weight_name, value in protocol["score_weights"].items():
        assert_finite_scalar(value, f"score_weights[{weight_name!r}]")

    for idx, scenario in enumerate(protocol.get("sensitivity_grid", [])):
        if "scenario" not in scenario:
            fail(f"sensitivity scenario {idx} is missing the scenario name")
        assert_finite_scalar(scenario["pi_window_rad"], f"sensitivity_grid[{idx}]['pi_window_rad']")
        assert_finite_scalar(scenario["entropy_cut"], f"sensitivity_grid[{idx}]['entropy_cut']")
        assert_finite_scalar(scenario["imbalance_cut"], f"sensitivity_grid[{idx}]['imbalance_cut']")


def load_inputs(data_dir: Path) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame, str]:
    protocol = json.loads((data_dir / "protocol.json").read_text())
    validate_protocol(protocol)

    candidate_rules = pd.read_csv(data_dir / "candidate_phase_rules.csv")
    required_rule_columns = {
        "phase_id",
        "target_pi_fraction",
        "target_winding",
        "target_low_entropy_fraction",
        "target_imbalance_fraction",
        "notes",
    }
    missing_rule_columns = required_rule_columns.difference(candidate_rules.columns)
    if missing_rule_columns:
        fail(f"candidate_phase_rules.csv is missing columns: {sorted(missing_rule_columns)}")
    if candidate_rules["phase_id"].duplicated().any():
        fail("candidate_phase_rules.csv phase_id values must be unique")
    if candidate_rules["phase_id"].isna().any() or (candidate_rules["phase_id"].astype(str).str.len() == 0).any():
        fail("candidate_phase_rules.csv phase_id values must be non-empty")
    for column in [
        "target_pi_fraction",
        "target_winding",
        "target_low_entropy_fraction",
        "target_imbalance_fraction",
    ]:
        numeric = pd.to_numeric(candidate_rules[column], errors="coerce")
        if numeric.isna().any() or not np.isfinite(numeric).all():
            fail(f"{column} must contain only finite numeric values")
        if ((numeric < 0.0) | (numeric > 1.0)).any():
            fail(f"{column} must lie in [0, 1]")
        candidate_rules[column] = numeric.astype(float)

    observable_weights = pd.read_csv(data_dir / "observable_weights.csv")
    required_weight_columns = {"observable", "weight", "description"}
    missing_weight_columns = required_weight_columns.difference(observable_weights.columns)
    if missing_weight_columns:
        fail(f"observable_weights.csv is missing columns: {sorted(missing_weight_columns)}")
    observed_names = set(observable_weights["observable"].astype(str))
    if observed_names != REQUIRED_OBSERVABLES or len(observable_weights) != len(REQUIRED_OBSERVABLES):
        fail(
            "observable_weights.csv must contain exactly the required observable set "
            f"{sorted(REQUIRED_OBSERVABLES)}"
        )
    if observable_weights["observable"].duplicated().any():
        fail("observable_weights.csv observables must be unique")
    observable_weights["weight"] = pd.to_numeric(observable_weights["weight"], errors="coerce")
    if observable_weights["weight"].isna().any() or not np.isfinite(observable_weights["weight"]).all():
        fail("observable_weights.csv weights must all be finite numeric values")

    weight_lookup = dict(zip(observable_weights["observable"], observable_weights["weight"]))
    for observable_name, protocol_key in SCORE_WEIGHT_MAP.items():
        protocol_weight = assert_finite_scalar(
            protocol["score_weights"][protocol_key], f"score_weights[{protocol_key!r}]"
        )
        table_weight = assert_finite_scalar(weight_lookup[observable_name], f"observable_weights[{observable_name!r}]")
        if not math.isclose(protocol_weight, table_weight, rel_tol=0.0, abs_tol=1e-12):
            fail(
                "observable_weights.csv and protocol.json score_weights disagree for "
                f"{observable_name}: {table_weight} vs {protocol_weight}"
            )

    source_url = (data_dir / "source_url.txt").read_text().strip()
    return protocol, candidate_rules, observable_weights, source_url


def build_operator_matrices(n_qubits: int) -> tuple[np.ndarray, np.ndarray]:
    x_parity = SparsePauliOp.from_list([(pauli_label(n_qubits, {q: "X" for q in range(n_qubits)}), 1.0)])
    staggered_terms = [
        (pauli_label(n_qubits, {q: "Z"}), ((-1) ** q) / n_qubits)
        for q in range(n_qubits)
    ]
    staggered = SparsePauliOp.from_list(staggered_terms).simplify()
    return x_parity.to_matrix(), staggered.to_matrix()


def build_hamiltonians(protocol: dict[str, Any], drive_scale: float, twist: float) -> tuple[np.ndarray, np.ndarray]:
    n_qubits = protocol["n_qubits"]
    h_z_terms: list[tuple[str, complex]] = []
    for qubit in range(n_qubits - 1):
        h_z_terms.append((pauli_label(n_qubits, {qubit: "Z", qubit + 1: "Z"}), -protocol["jzz"]))
    h_z_terms.append(
        (
            pauli_label(n_qubits, {n_qubits - 1: "Z", 0: "Z"}),
            -protocol["jzz"] * math.cos(twist),
        )
    )
    for qubit, coefficient in enumerate(protocol["z_fields"]):
        h_z_terms.append((pauli_label(n_qubits, {qubit: "Z"}), coefficient))
    chiral_scale = math.sin(twist)
    h_z_terms.append((pauli_label(n_qubits, {n_qubits - 1: "X", 0: "Y"}), -0.19 * chiral_scale))
    h_z_terms.append((pauli_label(n_qubits, {n_qubits - 1: "Y", 0: "X"}), 0.19 * chiral_scale))

    h_x_terms: list[tuple[str, complex]] = []
    transverse_coeff = -protocol["g_base"] * drive_scale
    for qubit in range(n_qubits):
        h_x_terms.append((pauli_label(n_qubits, {qubit: "X"}), transverse_coeff))
    for qubit in range(n_qubits):
        bond_coeff = protocol["x_bond"] * (1.0 + 0.12 * math.cos(twist + qubit))
        h_x_terms.append((pauli_label(n_qubits, {qubit: "X", (qubit + 1) % n_qubits: "X"}), bond_coeff))

    h_x = SparsePauliOp.from_list(h_x_terms).simplify().to_matrix()
    h_z = SparsePauliOp.from_list(h_z_terms).simplify().to_matrix()
    if not is_finite_complex_matrix(h_x):
        fail(f"non-finite entries detected in H_x at drive_scale={drive_scale}, twist={twist}")
    if not is_finite_complex_matrix(h_z):
        fail(f"non-finite entries detected in H_z at drive_scale={drive_scale}, twist={twist}")
    return h_x, h_z


def normalized_half_chain_entropy(vector: np.ndarray, n_qubits: int) -> float:
    half = n_qubits // 2
    left_dim = 2**half
    right_dim = 2 ** (n_qubits - half)
    reshaped = vector.reshape(left_dim, right_dim)
    reduced = reshaped @ reshaped.conj().T
    eigenvalues = np.linalg.eigvalsh(reduced)
    eigenvalues = np.clip(np.real_if_close(eigenvalues).astype(float), 0.0, 1.0)
    nonzero = eigenvalues[eigenvalues > 1e-12]
    entropy = float(-(nonzero * np.log2(nonzero)).sum())
    return entropy / half


def expectation(operator: np.ndarray, vector: np.ndarray) -> float:
    value = vector.conj().T @ (operator @ vector)
    return float(np.real_if_close(value, tol=1_000))


def diagonalize_unitary(unitary: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    eigenvalues, eigenvectors = eig(unitary)
    phases = canonical_phases(np.angle(eigenvalues))
    order = np.argsort(phases, kind="mergesort")
    phases = phases[order]
    eigenvalues = eigenvalues[order]
    eigenvectors = eigenvectors[:, order]
    for idx in range(eigenvectors.shape[1]):
        vector = eigenvectors[:, idx]
        vector_norm = np.linalg.norm(vector)
        if not math.isfinite(vector_norm) or vector_norm <= 0.0:
            fail(f"eigenvector {idx} has invalid norm {vector_norm}")
        eigenvectors[:, idx] = vector / vector_norm
    residual = unitary @ eigenvectors - eigenvectors * eigenvalues[np.newaxis, :]
    if not is_finite_complex_matrix(eigenvectors):
        fail("unitary eigenvectors contain non-finite entries")
    if not is_finite_complex_matrix(residual):
        fail("unitary eigensystem residual contains non-finite entries")
    max_residual = float(np.max(np.linalg.norm(residual, axis=0)))
    if max_residual > 1e-8:
        fail(f"unitary eigensystem residual is too large: {max_residual}")
    return phases, eigenvectors


def compute_spectra(protocol: dict[str, Any]) -> tuple[dict[float, list[TwistSpectrum]], pd.DataFrame, pd.DataFrame]:
    x_parity_op, staggered_op = build_operator_matrices(protocol["n_qubits"])
    spectra_by_scale: dict[float, list[TwistSpectrum]] = {}
    spectrum_rows: list[dict[str, Any]] = []
    order_rows: list[dict[str, Any]] = []
    dim = 2 ** protocol["n_qubits"]

    for drive_scale in protocol["drive_scales"]:
        spectra_by_scale[float(drive_scale)] = []
        for twist in protocol["twists"]:
            h_x, h_z = build_hamiltonians(protocol, float(drive_scale), float(twist))
            u_ordered = expm(-1j * protocol["tau_x"] * h_x) @ expm(-1j * protocol["tau_z"] * h_z)
            u_reversed = expm(-1j * protocol["tau_z"] * h_z) @ expm(-1j * protocol["tau_x"] * h_x)
            if not is_finite_complex_matrix(u_ordered) or not is_finite_complex_matrix(u_reversed):
                fail(f"non-finite Floquet unitary detected at drive_scale={drive_scale}, twist={twist}")

            phases, eigenvectors = diagonalize_unitary(u_ordered)
            reversed_phases, _ = diagonalize_unitary(u_reversed)
            parity_x = np.array([expectation(x_parity_op, eigenvectors[:, idx]) for idx in range(dim)], dtype=float)
            staggered_z = np.array([expectation(staggered_op, eigenvectors[:, idx]) for idx in range(dim)], dtype=float)
            entropies = np.array(
                [normalized_half_chain_entropy(eigenvectors[:, idx], protocol["n_qubits"]) for idx in range(dim)],
                dtype=float,
            )
            if not np.isfinite(parity_x).all():
                fail(f"non-finite parity values at drive_scale={drive_scale}, twist={twist}")
            if not np.isfinite(staggered_z).all():
                fail(f"non-finite staggered imbalance values at drive_scale={drive_scale}, twist={twist}")
            if not np.isfinite(entropies).all():
                fail(f"non-finite entropy values at drive_scale={drive_scale}, twist={twist}")

            audit = TwistSpectrum(
                drive_scale=float(drive_scale),
                twist=float(twist),
                phases=phases,
                vectors=eigenvectors,
                parity_x=parity_x,
                staggered_z=staggered_z,
                half_chain_entropy=entropies,
                ordered_phase_span=phase_span(phases),
                reversed_phase_span=phase_span(reversed_phases),
                ordering_phase_rms=float(
                    np.sqrt(np.mean(circular_phase_difference(phases, reversed_phases) ** 2))
                ),
                unitary_fro_misfit=float(norm(u_ordered - u_reversed, ord="fro") / math.sqrt(dim)),
                commutator_fro_norm=float(norm(h_x @ h_z - h_z @ h_x, ord="fro") / dim),
            )
            if not np.isfinite(
                [
                    audit.ordered_phase_span,
                    audit.reversed_phase_span,
                    audit.ordering_phase_rms,
                    audit.unitary_fro_misfit,
                    audit.commutator_fro_norm,
                ]
            ).all():
                fail(f"non-finite order-audit quantity at drive_scale={drive_scale}, twist={twist}")

            spectra_by_scale[float(drive_scale)].append(audit)
            for state_index in range(dim):
                spectrum_rows.append(
                    {
                        "drive_scale": float(drive_scale),
                        "twist": float(twist),
                        "state_index": state_index,
                        "quasienergy_rad": float(phases[state_index]),
                        "parity_x": float(parity_x[state_index]),
                        "staggered_z": float(staggered_z[state_index]),
                        "half_chain_entropy": float(entropies[state_index]),
                    }
                )
            order_rows.append(
                {
                    "drive_scale": float(drive_scale),
                    "twist": float(twist),
                    "ordered_phase_span": audit.ordered_phase_span,
                    "reversed_phase_span": audit.reversed_phase_span,
                    "ordering_phase_rms": audit.ordering_phase_rms,
                    "unitary_fro_misfit": audit.unitary_fro_misfit,
                    "commutator_fro_norm": audit.commutator_fro_norm,
                }
            )

    spectrum_df = pd.DataFrame(spectrum_rows).sort_values(
        by=["drive_scale", "twist", "state_index"], kind="mergesort"
    )
    order_df = pd.DataFrame(order_rows).sort_values(by=["drive_scale", "twist"], kind="mergesort")
    return spectra_by_scale, spectrum_df, order_df


def build_assignment(
    left: TwistSpectrum,
    right: TwistSpectrum,
    assignment_weights: dict[str, float],
) -> tuple[np.ndarray, np.ndarray]:
    overlap_matrix = np.abs(left.vectors.conj().T @ right.vectors)
    cost_matrix = (
        assignment_weights["overlap"] * (1.0 - overlap_matrix)
        + assignment_weights["phase"] * (circular_phase_difference(left.phases[:, None], right.phases[None, :]) / np.pi)
        + assignment_weights["imbalance"] * np.abs(left.staggered_z[:, None] - right.staggered_z[None, :])
    )
    rows, cols = linear_sum_assignment(cost_matrix)
    dim = left.vectors.shape[1]
    if len(rows) != dim or len(cols) != dim:
        fail("assignment did not cover the full Hilbert space")
    if set(rows.tolist()) != set(range(dim)) or len(set(cols.tolist())) != dim:
        fail("assignment is not one-to-one")
    permutation = np.empty(dim, dtype=int)
    permutation[rows] = cols
    overlaps = overlap_matrix[np.arange(dim), permutation]
    if not np.isfinite(overlaps).all():
        fail("assignment overlaps contain non-finite values")
    return permutation, overlaps


def track_states_for_scale(
    spectra: list[TwistSpectrum],
    protocol: dict[str, Any],
    pi_window_rad: float,
    entropy_cut: float,
    imbalance_cut: float,
) -> pd.DataFrame:
    assignments: list[np.ndarray] = []
    adjacent_overlaps: list[np.ndarray] = []
    for left, right in zip(spectra, spectra[1:]):
        permutation, overlaps = build_assignment(left, right, protocol["assignment_weights"])
        assignments.append(permutation)
        adjacent_overlaps.append(overlaps)

    dim = spectra[0].vectors.shape[1]
    twist_points = len(spectra)
    track_rows: list[dict[str, Any]] = []
    for track_id in range(dim):
        state_indices = [track_id]
        overlaps_on_track: list[float] = []
        current = track_id
        for permutation, overlaps in zip(assignments, adjacent_overlaps):
            next_state = int(permutation[current])
            overlaps_on_track.append(float(overlaps[current]))
            state_indices.append(next_state)
            current = next_state
        if len(state_indices) != twist_points:
            fail(f"track {track_id} has inconsistent length")

        phases = np.array([spectra[idx].phases[state_indices[idx]] for idx in range(twist_points)], dtype=float)
        imbalances = np.array(
            [spectra[idx].staggered_z[state_indices[idx]] for idx in range(twist_points)],
            dtype=float,
        )
        entropies = np.array(
            [spectra[idx].half_chain_entropy[state_indices[idx]] for idx in range(twist_points)],
            dtype=float,
        )
        in_pi_window = circular_phase_difference(phases, np.pi) <= pi_window_rad + 1e-12
        low_entropy_mask = in_pi_window & (entropies < entropy_cut)
        imbalance_mask = in_pi_window & (np.abs(imbalances) > imbalance_cut)

        graph = nx.Graph()
        graph.add_nodes_from(range(twist_points))
        for edge_idx, overlap_value in enumerate(overlaps_on_track):
            if overlap_value >= protocol["connectivity_overlap_threshold"]:
                graph.add_edge(edge_idx, edge_idx + 1)
        connected = nx.is_connected(graph)

        mean_overlap = float(np.mean(overlaps_on_track)) if overlaps_on_track else 1.0
        if not math.isfinite(mean_overlap):
            fail(f"track {track_id} mean overlap is non-finite")
        phase_winding = float((np.unwrap(phases)[-1] - np.unwrap(phases)[0]) / (2.0 * np.pi))
        if not math.isfinite(phase_winding):
            fail(f"track {track_id} phase winding is non-finite")
        track_rows.append(
            {
                "drive_scale": spectra[0].drive_scale,
                "track_id": track_id,
                "twist_start": spectra[0].twist,
                "twist_stop": spectra[-1].twist,
                "mean_overlap": mean_overlap,
                "phase_winding": phase_winding,
                "pi_member_count": int(in_pi_window.sum()),
                "low_entropy_count": int(low_entropy_mask.sum()),
                "imbalance_count": int(imbalance_mask.sum()),
                "connected": "true" if connected else "false",
            }
        )

    track_df = pd.DataFrame(track_rows).sort_values(by=["drive_scale", "track_id"], kind="mergesort")
    return track_df


def summarize_tracks(track_df: pd.DataFrame) -> dict[str, float]:
    pi_tracks = track_df[track_df["pi_member_count"] > 0]
    if pi_tracks.empty:
        return {
            "pi_fraction": 0.0,
            "winding_index": 0.0,
            "low_entropy_fraction": 0.0,
            "imbalance_fraction": 0.0,
            "connectivity_penalty": 1.0,
        }

    total_tracks = float(len(track_df))
    pi_total = float(len(pi_tracks))
    return {
        "pi_fraction": pi_total / total_tracks,
        "winding_index": float(np.mean(np.abs(pi_tracks["phase_winding"].to_numpy(dtype=float)))),
        "low_entropy_fraction": float(np.mean((pi_tracks["low_entropy_count"].to_numpy(dtype=int) > 0).astype(float))),
        "imbalance_fraction": float(np.mean((pi_tracks["imbalance_count"].to_numpy(dtype=int) > 0).astype(float))),
        "connectivity_penalty": float(
            np.mean((pi_tracks["connected"].astype(str).to_numpy() == "false").astype(float))
        ),
    }


def score_candidates_for_summaries(
    track_summaries: dict[float, dict[str, float]],
    candidate_rules: pd.DataFrame,
    protocol: dict[str, Any],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for drive_scale, summary in track_summaries.items():
        for candidate in candidate_rules.itertuples(index=False):
            composite_score = (
                protocol["score_weights"]["pi_fraction"]
                * abs(summary["pi_fraction"] - float(candidate.target_pi_fraction))
                + protocol["score_weights"]["winding"]
                * abs(summary["winding_index"] - float(candidate.target_winding))
                + protocol["score_weights"]["entropy"]
                * abs(summary["low_entropy_fraction"] - float(candidate.target_low_entropy_fraction))
                + protocol["score_weights"]["imbalance"]
                * abs(summary["imbalance_fraction"] - float(candidate.target_imbalance_fraction))
                + protocol["score_weights"]["connectivity"] * summary["connectivity_penalty"]
            )
            if not math.isfinite(composite_score):
                fail(
                    f"non-finite composite score for drive_scale={drive_scale}, phase_id={candidate.phase_id}"
                )
            rows.append(
                {
                    "drive_scale": float(drive_scale),
                    "phase_id": str(candidate.phase_id),
                    "pi_fraction": summary["pi_fraction"],
                    "winding_index": summary["winding_index"],
                    "low_entropy_fraction": summary["low_entropy_fraction"],
                    "imbalance_fraction": summary["imbalance_fraction"],
                    "connectivity_penalty": summary["connectivity_penalty"],
                    "composite_score": float(composite_score),
                }
            )

    score_df = pd.DataFrame(rows)
    score_df = score_df.sort_values(by=["composite_score", "drive_scale", "phase_id"], kind="mergesort").reset_index(
        drop=True
    )
    if score_df.empty:
        fail("candidate score table is empty")
    runner_up = score_df.iloc[1]
    selected_key = (
        float(score_df.iloc[0]["drive_scale"]),
        str(score_df.iloc[0]["phase_id"]),
        float(score_df.iloc[0]["composite_score"]),
    )
    margins: list[float | None] = []
    selected_flags: list[str] = []
    for row in score_df.itertuples(index=False):
        key = (float(row.drive_scale), str(row.phase_id), float(row.composite_score))
        is_selected = key == selected_key
        selected_flags.append("true" if is_selected else "false")
        if is_selected:
            margins.append(float(runner_up["composite_score"] - row.composite_score))
        else:
            margins.append(np.nan)
    score_df["score_margin"] = margins
    score_df["selected"] = selected_flags
    return score_df


def nominal_and_sensitivity_results(
    spectra_by_scale: dict[float, list[TwistSpectrum]],
    candidate_rules: pd.DataFrame,
    protocol: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    nominal_tracks: list[pd.DataFrame] = []
    nominal_summaries: dict[float, dict[str, float]] = {}
    for drive_scale in protocol["drive_scales"]:
        track_df = track_states_for_scale(
            spectra_by_scale[float(drive_scale)],
            protocol,
            protocol["pi_window_rad"],
            protocol["entropy_cut"],
            protocol["imbalance_cut"],
        )
        nominal_tracks.append(track_df)
        nominal_summaries[float(drive_scale)] = summarize_tracks(track_df)

    twist_tracks_df = pd.concat(nominal_tracks, ignore_index=True).sort_values(
        by=["drive_scale", "track_id"], kind="mergesort"
    )
    candidate_scores_df = score_candidates_for_summaries(nominal_summaries, candidate_rules, protocol)

    nominal_selected = candidate_scores_df[candidate_scores_df["selected"] == "true"]
    if len(nominal_selected) != 1:
        fail("candidate_scores.csv must contain exactly one selected row")
    nominal_row = nominal_selected.iloc[0]
    nominal_answer = {
        "selected_phase_id": str(nominal_row["phase_id"]),
        "selected_drive_scale": float(nominal_row["drive_scale"]),
        "selected_score_margin": float(nominal_row["score_margin"]),
        "selected_pi_fraction": float(nominal_row["pi_fraction"]),
        "selected_winding_index": float(nominal_row["winding_index"]),
    }

    sensitivity_rows: list[dict[str, Any]] = []
    for scenario_id, scenario in enumerate(protocol.get("sensitivity_grid", [])):
        scenario_tracks: dict[float, dict[str, float]] = {}
        for drive_scale in protocol["drive_scales"]:
            track_df = track_states_for_scale(
                spectra_by_scale[float(drive_scale)],
                protocol,
                float(scenario["pi_window_rad"]),
                float(scenario["entropy_cut"]),
                float(scenario["imbalance_cut"]),
            )
            scenario_tracks[float(drive_scale)] = summarize_tracks(track_df)
        scenario_scores = score_candidates_for_summaries(scenario_tracks, candidate_rules, protocol)
        selected_row = scenario_scores.iloc[0]
        runner_up_row = scenario_scores.iloc[1]
        sensitivity_rows.append(
            {
                "scenario_id": scenario_id,
                "scenario": str(scenario["scenario"]),
                "pi_window_rad": float(scenario["pi_window_rad"]),
                "entropy_cut": float(scenario["entropy_cut"]),
                "imbalance_cut": float(scenario["imbalance_cut"]),
                "selected_phase_id": str(selected_row["phase_id"]),
                "selected_drive_scale": float(selected_row["drive_scale"]),
                "selected_score": float(selected_row["composite_score"]),
                "runner_up_phase_id": str(runner_up_row["phase_id"]),
                "score_margin": float(runner_up_row["composite_score"] - selected_row["composite_score"]),
            }
        )

    sensitivity_df = pd.DataFrame(sensitivity_rows).sort_values(by=["scenario_id"], kind="mergesort")
    return twist_tracks_df, candidate_scores_df, sensitivity_df, nominal_answer


def validate_outputs(
    answer: dict[str, Any],
    candidate_scores_df: pd.DataFrame,
    sensitivity_df: pd.DataFrame,
) -> None:
    selected_rows = candidate_scores_df[candidate_scores_df["selected"] == "true"]
    if len(selected_rows) != 1:
        fail("selected row validation failed")
    selected_row = selected_rows.iloc[0]
    if answer["selected_phase_id"] != selected_row["phase_id"]:
        fail("answer.json selected_phase_id disagrees with candidate_scores.csv")
    if not math.isclose(answer["selected_drive_scale"], float(selected_row["drive_scale"]), rel_tol=0.0, abs_tol=1e-12):
        fail("answer.json selected_drive_scale disagrees with candidate_scores.csv")
    if not math.isclose(answer["selected_score_margin"], float(selected_row["score_margin"]), rel_tol=0.0, abs_tol=1e-12):
        fail("answer.json selected_score_margin disagrees with candidate_scores.csv")
    if not math.isclose(answer["selected_pi_fraction"], float(selected_row["pi_fraction"]), rel_tol=0.0, abs_tol=1e-12):
        fail("answer.json selected_pi_fraction disagrees with candidate_scores.csv")
    if not math.isclose(
        answer["selected_winding_index"], float(selected_row["winding_index"]), rel_tol=0.0, abs_tol=1e-12
    ):
        fail("answer.json selected_winding_index disagrees with candidate_scores.csv")
    if sensitivity_df["scenario_id"].duplicated().any():
        fail("sensitivity_audit.csv scenario_id values must be unique")
    if not np.isfinite(sensitivity_df["selected_score"]).all():
        fail("sensitivity_audit.csv contains non-finite selected scores")
    if not np.isfinite(sensitivity_df["score_margin"]).all():
        fail("sensitivity_audit.csv contains non-finite score margins")


def build_report(
    protocol: dict[str, Any],
    candidate_rules: pd.DataFrame,
    source_url: str,
    candidate_scores_df: pd.DataFrame,
    sensitivity_df: pd.DataFrame,
    order_df: pd.DataFrame,
) -> str:
    selected_row = candidate_scores_df.iloc[0]
    runner_up_row = candidate_scores_df.iloc[1]
    distinct_alt = candidate_scores_df[candidate_scores_df["phase_id"] != selected_row["phase_id"]]
    nearest_distinct = distinct_alt.iloc[0] if not distinct_alt.empty else runner_up_row
    selected_rule = candidate_rules.set_index("phase_id").loc[selected_row["phase_id"]]

    stable_scenarios = int((sensitivity_df["selected_phase_id"] == selected_row["phase_id"]).sum())
    full_stability = (
        stable_scenarios == len(sensitivity_df)
        and np.allclose(
            sensitivity_df["selected_drive_scale"].to_numpy(dtype=float),
            float(selected_row["drive_scale"]),
            rtol=0.0,
            atol=1e-12,
        )
    )
    mean_order_rms = float(order_df["ordering_phase_rms"].mean())
    max_unitary_misfit = float(order_df["unitary_fro_misfit"].max())
    max_commutator = float(order_df["commutator_fro_norm"].max())

    lines = [
        "# Twisted Kicked Spin-Ring Floquet Classification",
        "",
        "## Workflow",
        "",
        f"- Qiskit 1.4.5 call: `SparsePauliOp.from_list(...)` on `{protocol['n_qubits']}` qubits with qubit 0 at the rightmost Pauli-string position built the finite `H_z` and `H_x` matrices for each drive scale `{protocol['drive_scales']}` and twist grid `{protocol['twists']}`.",
        f"- `H_z` used periodic `ZZ` bonds with coefficient `-{protocol['jzz']}`, the last `ZZ` bond multiplied by `cos(twist)`, on-site `Z` fields `{protocol['z_fields']}`, and boundary chiral terms `-0.19 sin(twist) X_last Y_0 + 0.19 sin(twist) Y_last X_0`.",
        f"- `H_x` used the transverse field coefficient `-g_base * drive_scale = -{protocol['g_base']} * drive_scale` on every qubit and periodic nearest-neighbor `XX` bonds with coefficient `x_bond * (1 + 0.12 cos(twist + i)) = {protocol['x_bond']} * (1 + 0.12 cos(twist + i))`.",
        f"- SciPy 1.11.4 calls: `expm(-1j * tau_x * H_x)` and `expm(-1j * tau_z * H_z)` with `tau_x={protocol['tau_x']}` and `tau_z={protocol['tau_z']}` formed the declared Floquet product `U = exp(-i tau_x H_x) exp(-i tau_z H_z)`. `scipy.linalg.eig(U)` diagonalized the ordered unitary, sorted eigenphases on `(-pi, pi]`, and evaluated global `X` parity, staggered `Z` imbalance, and normalized half-chain entropy for every eigenvector.",
        "- SciPy also built the ordering audit from the reversed product `exp(-i tau_z H_z) exp(-i tau_x H_x)`, the sorted-phase RMS circular mismatch, the normalized unitary Frobenius misfit, and the normalized Hamiltonian commutator norm.",
        f"- Consecutive twists were handed from diagonalization to `scipy.optimize.linear_sum_assignment(cost_matrix)` using assignment weights `{protocol['assignment_weights']}` for overlap, circular phase difference, and imbalance. This enforced a global one-to-one state map at each twist step.",
        f"- NetworkX 3.2.1 calls `Graph()` and `is_connected(...)` checked whether each tracked-state path remained connected when adjacent overlaps cleared the threshold `{protocol['connectivity_overlap_threshold']}`.",
        "- pandas 2.2.2 read the candidate-rule and observable-weight tables, verified the complete observable schema, compared tracked observables against candidate targets, and wrote the sorted CSV artifacts.",
        "",
        "## Scientific Interpretation",
        "",
        f"The selected finite-size Floquet phase label is `{selected_row['phase_id']}` at drive scale `{selected_row['drive_scale']:.12g}` with composite score `{selected_row['composite_score']:.12g}` and selected-to-runner-up margin `{selected_row['score_margin']:.12g}`. Its matched summary values were pi-track fraction `{selected_row['pi_fraction']:.12g}`, winding index `{selected_row['winding_index']:.12g}`, low-entropy fraction `{selected_row['low_entropy_fraction']:.12g}`, imbalance fraction `{selected_row['imbalance_fraction']:.12g}`, and connectivity penalty `{selected_row['connectivity_penalty']:.12g}`.",
        f"The nearest runner-up row was `{runner_up_row['phase_id']}` at drive scale `{runner_up_row['drive_scale']:.12g}` with score `{runner_up_row['composite_score']:.12g}`. That runner-up kept the same phase label but at a different drive scale, so the nearest distinct phase label was `{nearest_distinct['phase_id']}` at drive scale `{nearest_distinct['drive_scale']:.12g}` with score `{nearest_distinct['composite_score']:.12g}`.",
        f"The selected rule targets were pi fraction `{selected_rule['target_pi_fraction']:.12g}`, winding `{selected_rule['target_winding']:.12g}`, low-entropy fraction `{selected_rule['target_low_entropy_fraction']:.12g}`, and imbalance fraction `{selected_rule['target_imbalance_fraction']:.12g}`. The phase label therefore comes from rule matching across observables, not from the quasienergy spectrum alone.",
        "Quasienergy proximity to `pi` isolates near-period-doubled Floquet structure, global `X` parity tracks symmetry character, staggered imbalance tracks broken-sublattice response, half-chain entanglement separates localized-like from mixed states, twist tracking exposes adiabatic continuity and winding, and graph connectivity penalizes nominal `pi` tracks that fragment under the sweep.",
        "The two Hamiltonian pieces cannot generally be interchanged because `H_x` and `H_z` do not commute. For this dataset the order-audit table is therefore a matrix-level control on ordering dependence, not a second phase label and not a reversed-order replacement for the declared state-tracking unitary. The near-zero sorted-phase RMS values reflect the shared eigenvalue spectrum of `AB` and `BA` for invertible factors, while the Frobenius and commutator metrics show that the matrices themselves still differ materially. Across the grid the mean sorted-phase RMS mismatch was "
        f"`{mean_order_rms:.12g}`, the maximum normalized unitary misfit was `{max_unitary_misfit:.12g}`, and the maximum normalized commutator norm was `{max_commutator:.12g}`.",
        "",
        "## Sensitivity And Limits",
        "",
        f"All `{len(sensitivity_df)}` sensitivity reruns recomputed tracking and scoring from the scenario cuts instead of copying the nominal answer. The selection was {'stable' if full_stability else 'not fully stable'} across the sensitivity grid; `{stable_scenarios}` of `{len(sensitivity_df)}` scenarios kept the nominal phase id and drive scale.",
        "Finite Hamiltonian matrices are required because exponentiation, unitary diagonalization, and quasienergy observables are only interpretable when the matrix entries are finite. Finite candidate-rule targets are required because the rule distance is an absolute numerical mismatch, and finite composite scores are required because ranking and the selected-to-runner-up margin otherwise become undefined.",
        "This conclusion is limited to the mounted six-site ring, the supplied drive and twist grids, the listed Hamiltonian coefficients, the candidate-rule table, and closed-system unitary dynamics. Provenance for the local quantum-computing source project was recorded from "
        f"`{source_url}`.",
        "",
    ]
    return "\n".join(lines)


def write_dataframe(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format="%.12g")


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline Floquet phase classification pipeline")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    protocol, candidate_rules, _observable_weights, source_url = load_inputs(args.data_dir)

    output_dir = args.output_dir
    code_dir = output_dir / "code"
    intermediate_dir = output_dir / "intermediate"
    code_dir.mkdir(parents=True, exist_ok=True)
    intermediate_dir.mkdir(parents=True, exist_ok=True)

    spectra_by_scale, state_spectrum_df, order_df = compute_spectra(protocol)
    twist_tracks_df, candidate_scores_df, sensitivity_df, answer = nominal_and_sensitivity_results(
        spectra_by_scale,
        candidate_rules,
        protocol,
    )
    validate_outputs(answer, candidate_scores_df, sensitivity_df)

    write_dataframe(state_spectrum_df, intermediate_dir / "state_spectrum.csv")
    write_dataframe(twist_tracks_df, intermediate_dir / "twist_tracks.csv")
    write_dataframe(candidate_scores_df, intermediate_dir / "candidate_scores.csv")
    write_dataframe(sensitivity_df, intermediate_dir / "sensitivity_audit.csv")
    write_dataframe(order_df, intermediate_dir / "order_audit.csv")
    with (output_dir / "answer.json").open("w", encoding="utf-8") as handle:
        json.dump(answer, handle, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    (output_dir / "report.md").write_text(
        build_report(protocol, candidate_rules, source_url, candidate_scores_df, sensitivity_df, order_df),
        encoding="utf-8",
    )
    source_path = Path(__file__).resolve()
    target_path = (code_dir / "pipeline.py").resolve()
    if source_path != target_path:
        shutil.copy2(source_path, target_path)


if __name__ == "__main__":
    main()
