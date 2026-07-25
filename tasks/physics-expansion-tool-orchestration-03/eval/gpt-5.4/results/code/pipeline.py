#!/usr/bin/env python3
import os

for _var in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_var, "1")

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
from scipy.linalg import eig, expm
from scipy.optimize import linear_sum_assignment


TWO_PI = 2.0 * math.pi
FLOAT_FORMAT = "%.15g"
UNITARY_RTOL = 1e-9
UNITARY_ATOL = 1e-9
HERMITIAN_RTOL = 1e-9
HERMITIAN_ATOL = 1e-9


@dataclass(frozen=True)
class Scenario:
    scenario_id: int
    scenario: str
    pi_window_rad: float
    entropy_cut: float
    imbalance_cut: float


@dataclass
class EigenstateRecord:
    drive_scale: float
    twist: float
    state_index: int
    quasienergy_rad: float
    parity_x: float
    staggered_z: float
    half_chain_entropy: float
    vector: np.ndarray


@dataclass
class TrackSummary:
    drive_scale: float
    track_id: int
    twist_start: float
    twist_stop: float
    mean_overlap: float
    phase_winding: float
    pi_member_count: int
    low_entropy_count: int
    imbalance_count: int
    connected: bool


@dataclass
class CandidateScore:
    drive_scale: float
    phase_id: str
    pi_fraction: float
    winding_index: float
    low_entropy_fraction: float
    imbalance_fraction: float
    connectivity_penalty: float
    composite_score: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Finite-size Floquet phase classifier")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def finite_scalar(name: str, value: Any) -> float:
    number = float(value)
    require(math.isfinite(number), f"{name} must be finite")
    return number


def wrap_phase(angle: float) -> float:
    wrapped = ((float(angle) + math.pi) % TWO_PI) - math.pi
    if math.isclose(wrapped, -math.pi, abs_tol=1e-12):
        return math.pi
    return wrapped


def circular_phase_difference(phi_a: float, phi_b: float) -> float:
    return abs(wrap_phase(phi_a - phi_b))


def pauli_label(n_qubits: int, pauli_map: dict[int, str]) -> str:
    chars = ["I"] * n_qubits
    for qubit, symbol in pauli_map.items():
        require(0 <= qubit < n_qubits, f"qubit index {qubit} out of range")
        chars[n_qubits - 1 - qubit] = symbol
    return "".join(chars)


def build_sparse_pauli_sum(n_qubits: int, weighted_terms: list[tuple[dict[int, str], float]]) -> np.ndarray:
    pauli_terms = []
    for pauli_map, coeff in weighted_terms:
        coeff = complex(coeff)
        if abs(coeff) < 1e-15:
            continue
        pauli_terms.append((pauli_label(n_qubits, pauli_map), coeff))
    require(pauli_terms, "Hamiltonian must contain at least one nonzero Pauli term")
    operator = SparsePauliOp.from_list(pauli_terms).simplify()
    matrix = np.asarray(operator.to_matrix(), dtype=np.complex128)
    validate_finite_matrix("Hamiltonian", matrix)
    require(
        np.allclose(matrix, matrix.conj().T, rtol=HERMITIAN_RTOL, atol=HERMITIAN_ATOL),
        "Hamiltonian matrix is not Hermitian",
    )
    return matrix


def validate_finite_matrix(name: str, matrix: np.ndarray) -> None:
    require(matrix.ndim == 2, f"{name} must be rank-2")
    require(matrix.shape[0] == matrix.shape[1], f"{name} must be square")
    require(np.all(np.isfinite(matrix)), f"{name} contains non-finite entries")


def validate_unitary(name: str, matrix: np.ndarray) -> None:
    validate_finite_matrix(name, matrix)
    ident = np.eye(matrix.shape[0], dtype=np.complex128)
    require(
        np.allclose(matrix.conj().T @ matrix, ident, rtol=UNITARY_RTOL, atol=UNITARY_ATOL),
        f"{name} is not unitary",
    )


def load_protocol(data_dir: Path) -> dict[str, Any]:
    protocol_path = data_dir / "protocol.json"
    with protocol_path.open("r", encoding="utf-8") as handle:
        protocol = json.load(handle)

    required_keys = {
        "n_qubits",
        "period",
        "tau_z",
        "tau_x",
        "jzz",
        "g_base",
        "z_fields",
        "x_bond",
        "twists",
        "drive_scales",
        "pi_window_rad",
        "entropy_cut",
        "imbalance_cut",
        "connectivity_overlap_threshold",
        "assignment_weights",
        "score_weights",
        "sensitivity_grid",
    }
    missing = sorted(required_keys.difference(protocol))
    require(not missing, f"protocol missing keys: {missing}")
    require(int(protocol["n_qubits"]) == 6, "This workflow expects a six-qubit ring")
    require(len(protocol["z_fields"]) == protocol["n_qubits"], "z_fields length must match n_qubits")
    require(len(protocol["twists"]) >= 2, "Need at least two twist points for tracking")
    require(len(protocol["drive_scales"]) >= 1, "Need at least one drive scale")

    assignment_keys = {"overlap", "phase", "imbalance"}
    score_keys = {"pi_fraction", "winding", "entropy", "imbalance", "connectivity"}
    require(set(protocol["assignment_weights"]) == assignment_keys, "assignment_weights keys mismatch")
    require(set(protocol["score_weights"]) == score_keys, "score_weights keys mismatch")

    for key in ("tau_z", "tau_x", "jzz", "g_base", "x_bond", "pi_window_rad", "entropy_cut", "imbalance_cut"):
        protocol[key] = finite_scalar(key, protocol[key])
    protocol["twists"] = [finite_scalar("twist", value) for value in protocol["twists"]]
    protocol["drive_scales"] = [finite_scalar("drive_scale", value) for value in protocol["drive_scales"]]
    protocol["z_fields"] = [finite_scalar("z_field", value) for value in protocol["z_fields"]]
    protocol["connectivity_overlap_threshold"] = finite_scalar(
        "connectivity_overlap_threshold",
        protocol["connectivity_overlap_threshold"],
    )
    require(0.0 <= protocol["pi_window_rad"] <= math.pi, "pi_window_rad must lie in [0, pi]")
    require(0.0 <= protocol["entropy_cut"] <= 1.0, "entropy_cut must lie in [0, 1]")
    require(0.0 <= protocol["imbalance_cut"] <= 1.0, "imbalance_cut must lie in [0, 1]")
    require(
        0.0 <= protocol["connectivity_overlap_threshold"] <= 1.0,
        "connectivity_overlap_threshold must lie in [0, 1]",
    )
    protocol["assignment_weights"] = {
        key: finite_scalar(f"assignment_weights.{key}", value)
        for key, value in protocol["assignment_weights"].items()
    }
    protocol["score_weights"] = {
        key: finite_scalar(f"score_weights.{key}", value)
        for key, value in protocol["score_weights"].items()
    }
    require(protocol["period"] == 1.0, "protocol period is expected to be 1.0")
    return protocol


def load_candidate_rules(data_dir: Path) -> pd.DataFrame:
    path = data_dir / "candidate_phase_rules.csv"
    frame = pd.read_csv(path)
    expected = [
        "phase_id",
        "target_pi_fraction",
        "target_winding",
        "target_low_entropy_fraction",
        "target_imbalance_fraction",
        "notes",
    ]
    require(list(frame.columns) == expected, "candidate_phase_rules.csv has unexpected columns")
    require(frame["phase_id"].is_unique, "phase_id values must be unique")
    for column in expected[1:-1]:
        frame[column] = frame[column].map(lambda value: finite_scalar(column, value))
    require(len(frame) > 0, "Need at least one candidate phase rule")
    return frame


def load_observable_weights(data_dir: Path, protocol: dict[str, Any]) -> pd.DataFrame:
    path = data_dir / "observable_weights.csv"
    frame = pd.read_csv(path)
    expected = ["observable", "weight", "description"]
    require(list(frame.columns) == expected, "observable_weights.csv has unexpected columns")
    frame["weight"] = frame["weight"].map(lambda value: finite_scalar("observable weight", value))
    expected_map = {
        "pi_fraction": protocol["score_weights"]["pi_fraction"],
        "winding": protocol["score_weights"]["winding"],
        "low_entropy_fraction": protocol["score_weights"]["entropy"],
        "imbalance_fraction": protocol["score_weights"]["imbalance"],
        "connectivity_penalty": protocol["score_weights"]["connectivity"],
    }
    require(set(frame["observable"]) == set(expected_map), "observable_weights.csv observables mismatch")
    for _, row in frame.iterrows():
        expected_weight = expected_map[row["observable"]]
        require(
            math.isclose(float(row["weight"]), expected_weight, rel_tol=0.0, abs_tol=1e-12),
            f"observable weight mismatch for {row['observable']}",
        )
    return frame


def load_source_url(data_dir: Path) -> str:
    url = (data_dir / "source_url.txt").read_text(encoding="utf-8").strip()
    require(bool(url), "source_url.txt is empty")
    return url


def build_hamiltonians(protocol: dict[str, Any], drive_scale: float, twist: float) -> tuple[np.ndarray, np.ndarray]:
    n_qubits = int(protocol["n_qubits"])
    hz_terms: list[tuple[dict[int, str], float]] = []
    hx_terms: list[tuple[dict[int, str], float]] = []

    for i in range(n_qubits - 1):
        hz_terms.append(({i: "Z", i + 1: "Z"}, -protocol["jzz"]))
    hz_terms.append(({n_qubits - 1: "Z", 0: "Z"}, -protocol["jzz"] * math.cos(twist)))

    for i, field in enumerate(protocol["z_fields"]):
        hz_terms.append(({i: "Z"}, field))

    chirality = 0.19 * math.sin(twist)
    hz_terms.append(({n_qubits - 1: "X", 0: "Y"}, -chirality))
    hz_terms.append(({n_qubits - 1: "Y", 0: "X"}, chirality))

    transverse = -protocol["g_base"] * drive_scale
    for i in range(n_qubits):
        hx_terms.append(({i: "X"}, transverse))
    for i in range(n_qubits):
        j = (i + 1) % n_qubits
        coeff = protocol["x_bond"] * (1.0 + 0.12 * math.cos(twist + i))
        hx_terms.append(({i: "X", j: "X"}, coeff))

    hz = build_sparse_pauli_sum(n_qubits, hz_terms)
    hx = build_sparse_pauli_sum(n_qubits, hx_terms)
    return hz, hx


def build_observables(n_qubits: int) -> tuple[np.ndarray, np.ndarray]:
    parity_x = build_sparse_pauli_sum(n_qubits, [({i: "X" for i in range(n_qubits)}, 1.0)])
    imbalance_terms = []
    for i in range(n_qubits):
        imbalance_terms.append(({i: "Z"}, ((-1) ** i) / n_qubits))
    staggered_z = build_sparse_pauli_sum(n_qubits, imbalance_terms)
    return parity_x, staggered_z


def half_chain_entropy(vector: np.ndarray, n_qubits: int) -> float:
    require(vector.ndim == 1, "state vector must be rank-1")
    half = n_qubits // 2
    left_dim = 2**half
    right_dim = 2 ** (n_qubits - half)
    reshaped = np.reshape(vector, (left_dim, right_dim), order="C")
    singular_values = np.linalg.svd(reshaped, compute_uv=False)
    probabilities = np.square(singular_values.real)
    probabilities = probabilities[probabilities > 1e-15]
    entropy = -np.sum(probabilities * np.log(probabilities))
    normalized = entropy / math.log(left_dim)
    require(math.isfinite(float(normalized)), "half-chain entropy is not finite")
    return float(normalized)


def diagonalize_floquet(
    protocol: dict[str, Any],
    drive_scale: float,
    twist: float,
    parity_x_op: np.ndarray,
    staggered_z_op: np.ndarray,
) -> list[EigenstateRecord]:
    hz, hx = build_hamiltonians(protocol, drive_scale, twist)
    uz = expm(-1j * protocol["tau_z"] * hz)
    ux = expm(-1j * protocol["tau_x"] * hx)
    floquet = ux @ uz
    validate_unitary("Floquet unitary", floquet)

    eigenvalues, eigenvectors = eig(floquet)
    require(eigenvectors.shape == floquet.shape, "Eigenvector matrix has incorrect shape")
    phases = np.array([wrap_phase(np.angle(value)) for value in eigenvalues], dtype=float)
    ordering = np.argsort(phases, kind="mergesort")

    records: list[EigenstateRecord] = []
    for state_index, column_index in enumerate(ordering.tolist()):
        vector = np.asarray(eigenvectors[:, column_index], dtype=np.complex128)
        norm = np.linalg.norm(vector)
        require(norm > 0.0, "Encountered zero-norm eigenvector")
        vector = vector / norm
        require(np.all(np.isfinite(vector)), "Eigenvector contains non-finite entries")
        residual = np.linalg.norm(floquet @ vector - eigenvalues[column_index] * vector)
        require(residual < 1e-7, "Eigenvector residual exceeds tolerance")
        parity_x = float(np.real_if_close(np.vdot(vector, parity_x_op @ vector)).real)
        staggered_z = float(np.real_if_close(np.vdot(vector, staggered_z_op @ vector)).real)
        entropy = half_chain_entropy(vector, int(protocol["n_qubits"]))
        records.append(
            EigenstateRecord(
                drive_scale=drive_scale,
                twist=twist,
                state_index=state_index,
                quasienergy_rad=float(phases[column_index]),
                parity_x=parity_x,
                staggered_z=staggered_z,
                half_chain_entropy=entropy,
                vector=vector,
            )
        )
    require(len(records) == floquet.shape[0], "Spectrum did not return all Hilbert-space states")
    return records


def compute_state_spectra(protocol: dict[str, Any]) -> dict[float, dict[float, list[EigenstateRecord]]]:
    n_qubits = int(protocol["n_qubits"])
    hilbert_dim = 2**n_qubits
    parity_x_op, staggered_z_op = build_observables(n_qubits)
    spectra: dict[float, dict[float, list[EigenstateRecord]]] = {}
    for drive_scale in protocol["drive_scales"]:
        spectra[drive_scale] = {}
        for twist in protocol["twists"]:
            records = diagonalize_floquet(protocol, drive_scale, twist, parity_x_op, staggered_z_op)
            require(len(records) == hilbert_dim, "State spectrum size mismatch")
            spectra[drive_scale][twist] = records
    return spectra


def build_assignment_cost(
    left_states: list[EigenstateRecord],
    right_states: list[EigenstateRecord],
    assignment_weights: dict[str, float],
) -> np.ndarray:
    dim = len(left_states)
    require(dim == len(right_states), "Assignment requires equal state counts")
    cost = np.empty((dim, dim), dtype=float)
    for i, state_a in enumerate(left_states):
        for j, state_b in enumerate(right_states):
            overlap = abs(np.vdot(state_a.vector, state_b.vector))
            phase_gap = circular_phase_difference(state_a.quasienergy_rad, state_b.quasienergy_rad) / math.pi
            imbalance_gap = abs(state_a.staggered_z - state_b.staggered_z)
            value = (
                assignment_weights["overlap"] * (1.0 - overlap)
                + assignment_weights["phase"] * phase_gap
                + assignment_weights["imbalance"] * imbalance_gap
            )
            cost[i, j] = float(value)
    require(np.all(np.isfinite(cost)), "Assignment cost matrix contains non-finite values")
    return cost


def track_states_for_scenario(
    protocol: dict[str, Any],
    spectra: dict[float, dict[float, list[EigenstateRecord]]],
    scenario: Scenario,
) -> dict[float, list[TrackSummary]]:
    twists = protocol["twists"]
    assignment_weights = protocol["assignment_weights"]
    threshold = protocol["connectivity_overlap_threshold"]
    by_drive_scale: dict[float, list[TrackSummary]] = {}

    for drive_scale in protocol["drive_scales"]:
        twist_records = [spectra[drive_scale][twist] for twist in twists]
        hilbert_dim = len(twist_records[0])
        current_state_by_track = list(range(hilbert_dim))
        track_state_indices = [[index] for index in range(hilbert_dim)]

        for step in range(len(twists) - 1):
            left_states = twist_records[step]
            right_states = twist_records[step + 1]
            cost = build_assignment_cost(left_states, right_states, assignment_weights)
            rows, cols = linear_sum_assignment(cost)
            require(len(rows) == hilbert_dim, "Assignment did not cover all source states")
            require(len(set(rows.tolist())) == hilbert_dim, "Assignment rows are not one-to-one")
            require(len(set(cols.tolist())) == hilbert_dim, "Assignment columns are not one-to-one")
            assignment = {int(row): int(col) for row, col in zip(rows.tolist(), cols.tolist(), strict=True)}
            for track_id in range(hilbert_dim):
                previous_index = current_state_by_track[track_id]
                next_index = assignment[previous_index]
                track_state_indices[track_id].append(next_index)
                current_state_by_track[track_id] = next_index

        summaries: list[TrackSummary] = []
        for track_id, state_indices in enumerate(track_state_indices):
            tracked_states = [
                twist_records[position][state_index]
                for position, state_index in enumerate(state_indices)
            ]
            phase_series = np.array([state.quasienergy_rad for state in tracked_states], dtype=float)
            unwrapped = np.unwrap(phase_series)
            winding = float((unwrapped[-1] - unwrapped[0]) / TWO_PI)

            adjacent_overlaps = [
                float(abs(np.vdot(tracked_states[i].vector, tracked_states[i + 1].vector)))
                for i in range(len(tracked_states) - 1)
            ]
            mean_overlap = float(np.mean(adjacent_overlaps)) if adjacent_overlaps else 1.0

            pi_member_count = 0
            low_entropy_count = 0
            imbalance_count = 0
            graph = nx.Graph()
            graph.add_nodes_from(range(len(tracked_states)))
            for node_i in range(len(tracked_states)):
                phase_distance = circular_phase_difference(tracked_states[node_i].quasienergy_rad, math.pi)
                if phase_distance <= scenario.pi_window_rad:
                    pi_member_count += 1
                    if tracked_states[node_i].half_chain_entropy < scenario.entropy_cut:
                        low_entropy_count += 1
                    if abs(tracked_states[node_i].staggered_z) > scenario.imbalance_cut:
                        imbalance_count += 1
                for node_j in range(node_i + 1, len(tracked_states)):
                    overlap = abs(np.vdot(tracked_states[node_i].vector, tracked_states[node_j].vector))
                    if overlap >= threshold:
                        graph.add_edge(node_i, node_j)
            connected = nx.is_connected(graph)
            summaries.append(
                TrackSummary(
                    drive_scale=drive_scale,
                    track_id=track_id,
                    twist_start=twists[0],
                    twist_stop=twists[-1],
                    mean_overlap=mean_overlap,
                    phase_winding=winding,
                    pi_member_count=pi_member_count,
                    low_entropy_count=low_entropy_count,
                    imbalance_count=imbalance_count,
                    connected=connected,
                )
            )
        by_drive_scale[drive_scale] = summaries
    return by_drive_scale


def summarize_candidates_for_tracks(
    protocol: dict[str, Any],
    candidates: pd.DataFrame,
    tracked: dict[float, list[TrackSummary]],
) -> tuple[list[CandidateScore], CandidateScore, CandidateScore]:
    scores: list[CandidateScore] = []
    for drive_scale in protocol["drive_scales"]:
        summaries = tracked[drive_scale]
        total_tracks = len(summaries)
        pi_tracks = [track for track in summaries if track.pi_member_count > 0]
        if pi_tracks:
            pi_fraction = len(pi_tracks) / total_tracks
            winding_index = float(np.mean([abs(track.phase_winding) for track in pi_tracks]))
            low_entropy_fraction = sum(track.low_entropy_count > 0 for track in pi_tracks) / len(pi_tracks)
            imbalance_fraction = sum(track.imbalance_count > 0 for track in pi_tracks) / len(pi_tracks)
            connectivity_penalty = sum(not track.connected for track in pi_tracks) / len(pi_tracks)
        else:
            pi_fraction = 0.0
            winding_index = 0.0
            low_entropy_fraction = 0.0
            imbalance_fraction = 0.0
            connectivity_penalty = 1.0

        for _, candidate in candidates.iterrows():
            composite_score = (
                protocol["score_weights"]["pi_fraction"] * abs(pi_fraction - candidate["target_pi_fraction"])
                + protocol["score_weights"]["winding"] * abs(winding_index - candidate["target_winding"])
                + protocol["score_weights"]["entropy"]
                * abs(low_entropy_fraction - candidate["target_low_entropy_fraction"])
                + protocol["score_weights"]["imbalance"]
                * abs(imbalance_fraction - candidate["target_imbalance_fraction"])
                + protocol["score_weights"]["connectivity"] * connectivity_penalty
            )
            require(math.isfinite(composite_score), "Composite score must be finite")
            scores.append(
                CandidateScore(
                    drive_scale=drive_scale,
                    phase_id=str(candidate["phase_id"]),
                    pi_fraction=float(pi_fraction),
                    winding_index=float(winding_index),
                    low_entropy_fraction=float(low_entropy_fraction),
                    imbalance_fraction=float(imbalance_fraction),
                    connectivity_penalty=float(connectivity_penalty),
                    composite_score=float(composite_score),
                )
            )

    ordered = sorted(scores, key=lambda row: (row.composite_score, row.drive_scale, row.phase_id))
    require(len(ordered) >= 2, "Need at least two candidate score rows to define a margin")
    selected = ordered[0]
    runner_up = ordered[1]
    return ordered, selected, runner_up


def validate_answer_alignment(
    candidate_scores: list[CandidateScore],
    selected: CandidateScore,
    runner_up: CandidateScore,
    answer: dict[str, Any],
) -> None:
    require(candidate_scores[0] == selected, "Selected candidate must lead the sorted score table")
    require(selected.phase_id == answer["selected_phase_id"], "answer.json phase id mismatch")
    require(math.isclose(selected.drive_scale, answer["selected_drive_scale"], abs_tol=1e-12), "drive scale mismatch")
    expected_margin = runner_up.composite_score - selected.composite_score
    require(
        math.isclose(expected_margin, answer["selected_score_margin"], rel_tol=0.0, abs_tol=1e-12),
        "score margin mismatch",
    )
    require(
        math.isclose(selected.pi_fraction, answer["selected_pi_fraction"], rel_tol=0.0, abs_tol=1e-12),
        "pi fraction mismatch",
    )
    require(
        math.isclose(selected.winding_index, answer["selected_winding_index"], rel_tol=0.0, abs_tol=1e-12),
        "winding index mismatch",
    )


def write_state_spectrum(output_dir: Path, spectra: dict[float, dict[float, list[EigenstateRecord]]], protocol: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for drive_scale in protocol["drive_scales"]:
        for twist in protocol["twists"]:
            for record in spectra[drive_scale][twist]:
                rows.append(
                    {
                        "drive_scale": record.drive_scale,
                        "twist": record.twist,
                        "state_index": record.state_index,
                        "quasienergy_rad": record.quasienergy_rad,
                        "parity_x": record.parity_x,
                        "staggered_z": record.staggered_z,
                        "half_chain_entropy": record.half_chain_entropy,
                    }
                )
    frame = pd.DataFrame(rows)
    frame = frame.sort_values(["drive_scale", "twist", "state_index"], kind="mergesort").reset_index(drop=True)
    expected_rows = len(protocol["drive_scales"]) * len(protocol["twists"]) * (2 ** int(protocol["n_qubits"]))
    require(len(frame) == expected_rows, "state_spectrum.csv row count mismatch")
    path = output_dir / "intermediate" / "state_spectrum.csv"
    frame.to_csv(path, index=False, float_format=FLOAT_FORMAT)
    return frame


def write_twist_tracks(output_dir: Path, tracked: dict[float, list[TrackSummary]], protocol: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for drive_scale in protocol["drive_scales"]:
        for summary in tracked[drive_scale]:
            rows.append(
                {
                    "drive_scale": summary.drive_scale,
                    "track_id": summary.track_id,
                    "twist_start": summary.twist_start,
                    "twist_stop": summary.twist_stop,
                    "mean_overlap": summary.mean_overlap,
                    "phase_winding": summary.phase_winding,
                    "pi_member_count": summary.pi_member_count,
                    "low_entropy_count": summary.low_entropy_count,
                    "imbalance_count": summary.imbalance_count,
                    "connected": "true" if summary.connected else "false",
                }
            )
    frame = pd.DataFrame(rows)
    frame = frame.sort_values(["drive_scale", "track_id"], kind="mergesort").reset_index(drop=True)
    expected_rows = len(protocol["drive_scales"]) * (2 ** int(protocol["n_qubits"]))
    require(len(frame) == expected_rows, "twist_tracks.csv row count mismatch")
    path = output_dir / "intermediate" / "twist_tracks.csv"
    frame.to_csv(path, index=False, float_format=FLOAT_FORMAT)
    return frame


def write_candidate_scores(
    output_dir: Path,
    ordered_scores: list[CandidateScore],
    selected: CandidateScore,
    runner_up: CandidateScore,
) -> pd.DataFrame:
    margin = runner_up.composite_score - selected.composite_score
    rows = []
    for score in ordered_scores:
        rows.append(
            {
                "drive_scale": score.drive_scale,
                "phase_id": score.phase_id,
                "pi_fraction": score.pi_fraction,
                "winding_index": score.winding_index,
                "low_entropy_fraction": score.low_entropy_fraction,
                "imbalance_fraction": score.imbalance_fraction,
                "connectivity_penalty": score.connectivity_penalty,
                "composite_score": score.composite_score,
                "score_margin": margin if score == selected else None,
                "selected": "true" if score == selected else "false",
            }
        )
    frame = pd.DataFrame(rows)
    frame = frame.sort_values(["composite_score", "drive_scale", "phase_id"], kind="mergesort").reset_index(drop=True)
    require(frame.iloc[0]["selected"] == "true", "Selected candidate must be the first sorted candidate score row")
    path = output_dir / "intermediate" / "candidate_scores.csv"
    frame.to_csv(path, index=False, float_format=FLOAT_FORMAT, na_rep="")
    return frame


def write_sensitivity_audit(
    output_dir: Path,
    sensitivity_rows: list[dict[str, Any]],
) -> pd.DataFrame:
    frame = pd.DataFrame(sensitivity_rows)
    frame = frame.sort_values(["scenario_id"], kind="mergesort").reset_index(drop=True)
    path = output_dir / "intermediate" / "sensitivity_audit.csv"
    frame.to_csv(path, index=False, float_format=FLOAT_FORMAT)
    return frame


def write_answer(output_dir: Path, selected: CandidateScore, runner_up: CandidateScore) -> dict[str, Any]:
    answer = {
        "selected_phase_id": selected.phase_id,
        "selected_drive_scale": float(selected.drive_scale),
        "selected_score_margin": float(runner_up.composite_score - selected.composite_score),
        "selected_pi_fraction": float(selected.pi_fraction),
        "selected_winding_index": float(selected.winding_index),
    }
    path = output_dir / "answer.json"
    path.write_text(json.dumps(answer, indent=2, sort_keys=False), encoding="utf-8")
    return answer


def write_report(
    output_dir: Path,
    protocol: dict[str, Any],
    candidates: pd.DataFrame,
    selected: CandidateScore,
    runner_up: CandidateScore,
    sensitivity_rows: list[dict[str, Any]],
    source_url: str,
) -> None:
    selected_rule = candidates.loc[candidates["phase_id"] == selected.phase_id].iloc[0]
    runner_rule = candidates.loc[candidates["phase_id"] == runner_up.phase_id].iloc[0]
    stability_matches = sum(
        row["selected_phase_id"] == selected.phase_id and math.isclose(row["selected_drive_scale"], selected.drive_scale, abs_tol=1e-12)
        for row in sensitivity_rows
    )
    report = f"""# Floquet Phase Classification Report

## Workflow
The pipeline used Qiskit `SparsePauliOp.from_list(...).simplify().to_matrix()` to assemble finite 64x64 Hamiltonian matrices for each `drive_scale` in {protocol["drive_scales"]} and `twist` in {protocol["twists"]}, with qubit 0 encoded at the rightmost Pauli-string position. The ordered Floquet product was `U = exp(-i*tau_x*H_x) exp(-i*tau_z*H_z)` with `tau_x={protocol["tau_x"]}` and `tau_z={protocol["tau_z"]}`. `H_z` contained periodic `ZZ` bonds at `-jzz={-protocol["jzz"]}`, the boundary `ZZ` bond scaled by `cos(twist)`, on-site `Z` fields `{protocol["z_fields"]}`, and chiral boundary terms `-0.19*sin(twist) X_last Y_0 + 0.19*sin(twist) Y_last X_0`. `H_x` contained a uniform transverse field `-g_base*drive_scale` with `g_base={protocol["g_base"]}` and periodic `XX` bonds `x_bond*(1+0.12*cos(twist+i))` with `x_bond={protocol["x_bond"]}`.

SciPy handled the handoff from Hamiltonians to dynamics with `scipy.linalg.expm` for both kicks, `scipy.linalg.eig` for Floquet eigenpairs, and `scipy.optimize.linear_sum_assignment` for global one-to-one tracking costs built from overlap, circular quasienergy distance, and staggered-imbalance differences using assignment weights {protocol["assignment_weights"]}. NetworkX validated each tracked-state graph with nodes at all sampled twists and edges added when pairwise state overlap exceeded `connectivity_overlap_threshold={protocol["connectivity_overlap_threshold"]}`. pandas loaded the candidate-rule and observable-weight tables, wrote the evidence CSVs, and compared track summaries against the finite target rows before ranking composite scores.

`H_z` and `H_x` cannot generally be interchanged in the Floquet product because they do not commute: the `Z`, `ZZ`, and chiral `XY/YX` terms fail to commute with the transverse `X` field and the `XX` bonds, so reversing the ordered kicks changes `U`, its eigenvectors, and its quasienergies. Finite Hamiltonian matrices are required here because the Floquet unitary, its eigendecomposition, and the quasienergy observables are only numerically interpretable after the model is reduced to explicit finite-dimensional matrices. Finite candidate-rule targets are likewise required because the classification is a distance-to-rule comparison, not a spectrum-only lookup. Finite composite scores are then required to rank candidates and interpret the selected-to-runner-up margin quantitatively.

## Evidence
For every eigenstate the pipeline computed quasienergy on `(-pi, pi]`, global `X`-parity expectation, signed staggered `Z` imbalance, and normalized half-chain von Neumann entropy across the left half of the computational-basis bipartition. These observables matter because a finite-size Floquet phase label is not determined by level positions alone: quasienergy proximity to `pi`, parity structure, staggered order, entanglement content, and twist continuity together distinguish edge-like, pumped, trivial, or resonant responses. Twist tracking and the connectedness audit matter because candidate labels are meant to describe coherent finite families of states across the twist sweep rather than isolated eigenstates at one parameter point.

The selected label was `{selected.phase_id}` at `drive_scale={selected.drive_scale}` with composite score `{selected.composite_score:.12g}` and runner-up margin `{runner_up.composite_score - selected.composite_score:.12g}`. Its summary metrics were `pi_fraction={selected.pi_fraction:.12g}`, `winding_index={selected.winding_index:.12g}`, `low_entropy_fraction={selected.low_entropy_fraction:.12g}`, `imbalance_fraction={selected.imbalance_fraction:.12g}`, and `connectivity_penalty={selected.connectivity_penalty:.12g}`. The nearest alternative was `{runner_up.phase_id}` at `drive_scale={runner_up.drive_scale}` with score `{runner_up.composite_score:.12g}`. Relative to the selected rule targets (`pi_fraction={selected_rule["target_pi_fraction"]}`, `winding={selected_rule["target_winding"]}`, `low_entropy_fraction={selected_rule["target_low_entropy_fraction"]}`, `imbalance_fraction={selected_rule["target_imbalance_fraction"]}`), the selected row beat the runner-up rule targets (`pi_fraction={runner_rule["target_pi_fraction"]}`, `winding={runner_rule["target_winding"]}`, `low_entropy_fraction={runner_rule["target_low_entropy_fraction"]}`, `imbalance_fraction={runner_rule["target_imbalance_fraction"]}`) by the stated finite score margin after the same connectivity penalty term was included.

## Sensitivity And Limits
The sensitivity audit reran tracking, scoring, and selection for all {len(sensitivity_rows)} scenarios in `protocol.json`, changing only the `pi` window and entropy or imbalance cuts. The nominal selection matched the scenario winner in {stability_matches} of {len(sensitivity_rows)} scenarios. This stability check is relevant because the finite-size phase label depends on thresholded counts over tracked states; rerunning the full comparison under nearby cuts tests whether the rule match is robust or threshold-fragile.

The conclusion is limited to this mounted six-qubit periodic ring, the supplied drive and twist grids, the listed Hamiltonian coefficients, the finite candidate-rule table, and closed-system unitary Floquet dynamics. It does not establish a thermodynamic phase, open-system behavior, or validity beyond the supplied parameterization. Provenance link: {source_url}
"""
    (output_dir / "report.md").write_text(report, encoding="utf-8")


def copy_pipeline(output_dir: Path) -> None:
    destination = output_dir / "code" / "pipeline.py"
    source = Path(__file__).resolve()
    if source == destination.resolve():
        return
    shutil.copyfile(source, destination)


def main() -> None:
    args = parse_args()
    data_dir = args.data_dir.resolve()
    output_dir = args.output_dir.resolve()
    (output_dir / "intermediate").mkdir(parents=True, exist_ok=True)
    (output_dir / "code").mkdir(parents=True, exist_ok=True)

    protocol = load_protocol(data_dir)
    candidates = load_candidate_rules(data_dir)
    load_observable_weights(data_dir, protocol)
    source_url = load_source_url(data_dir)
    spectra = compute_state_spectra(protocol)

    nominal_scenario = Scenario(
        scenario_id=-1,
        scenario="nominal",
        pi_window_rad=protocol["pi_window_rad"],
        entropy_cut=protocol["entropy_cut"],
        imbalance_cut=protocol["imbalance_cut"],
    )
    tracked_nominal = track_states_for_scenario(protocol, spectra, nominal_scenario)
    ordered_scores, selected, runner_up = summarize_candidates_for_tracks(protocol, candidates, tracked_nominal)

    state_frame = write_state_spectrum(output_dir, spectra, protocol)
    track_frame = write_twist_tracks(output_dir, tracked_nominal, protocol)
    score_frame = write_candidate_scores(output_dir, ordered_scores, selected, runner_up)
    answer = write_answer(output_dir, selected, runner_up)

    sensitivity_rows = []
    nominal_signature = (
        selected.phase_id,
        selected.drive_scale,
        selected.composite_score,
        runner_up.phase_id,
        runner_up.composite_score - selected.composite_score,
    )
    for scenario_id, row in enumerate(protocol["sensitivity_grid"]):
        scenario = Scenario(
            scenario_id=scenario_id,
            scenario=str(row["scenario"]),
            pi_window_rad=finite_scalar("scenario.pi_window_rad", row["pi_window_rad"]),
            entropy_cut=finite_scalar("scenario.entropy_cut", row["entropy_cut"]),
            imbalance_cut=finite_scalar("scenario.imbalance_cut", row["imbalance_cut"]),
        )
        tracked = track_states_for_scenario(protocol, spectra, scenario)
        _, scenario_selected, scenario_runner_up = summarize_candidates_for_tracks(protocol, candidates, tracked)
        sensitivity_rows.append(
            {
                "scenario_id": scenario.scenario_id,
                "scenario": scenario.scenario,
                "pi_window_rad": scenario.pi_window_rad,
                "entropy_cut": scenario.entropy_cut,
                "imbalance_cut": scenario.imbalance_cut,
                "selected_phase_id": scenario_selected.phase_id,
                "selected_drive_scale": scenario_selected.drive_scale,
                "selected_score": scenario_selected.composite_score,
                "runner_up_phase_id": scenario_runner_up.phase_id,
                "score_margin": scenario_runner_up.composite_score - scenario_selected.composite_score,
            }
        )

    sensitivity_frame = write_sensitivity_audit(output_dir, sensitivity_rows)
    validate_answer_alignment(ordered_scores, selected, runner_up, answer)
    require(score_frame["selected"].eq("true").sum() == 1, "candidate_scores.csv must have exactly one selected row")
    require(track_frame["connected"].isin(["true", "false"]).all(), "connected values must be lowercase strings")
    require(state_frame.shape[0] > 0 and sensitivity_frame.shape[0] == len(protocol["sensitivity_grid"]), "artifact row count mismatch")
    if protocol["sensitivity_grid"]:
        varied = any(
            (
                row["selected_phase_id"],
                row["selected_drive_scale"],
                row["selected_score"],
                row["runner_up_phase_id"],
                row["score_margin"],
            )
            != nominal_signature
            or row["scenario"] != "nominal"
            for row in sensitivity_rows
        )
        require(varied, "Sensitivity audit must be recomputed from scenario parameters")
    copy_pipeline(output_dir)
    write_report(output_dir, protocol, candidates, selected, runner_up, sensitivity_rows, source_url)


if __name__ == "__main__":
    main()
