import argparse
import csv
import json
import math
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from qiskit.quantum_info import SparsePauliOp
from scipy.linalg import eig, expm
from scipy.optimize import linear_sum_assignment


ANSWER_KEYS = ["selected_phase_id", "selected_drive_scale", "selected_score_margin", "selected_pi_fraction", "selected_winding_index"]
STATE_COLUMNS = ["drive_scale", "twist", "state_index", "quasienergy_rad", "parity_x", "staggered_z", "half_chain_entropy"]
TRACK_COLUMNS = ["drive_scale", "track_id", "twist_start", "twist_stop", "mean_overlap", "phase_winding", "pi_member_count", "low_entropy_count", "imbalance_count", "connected"]
SCORE_COLUMNS = ["drive_scale", "phase_id", "pi_fraction", "winding_index", "low_entropy_fraction", "imbalance_fraction", "connectivity_penalty", "composite_score", "score_margin", "selected"]
SENS_COLUMNS = ["scenario_id", "scenario", "pi_window_rad", "entropy_cut", "imbalance_cut", "selected_phase_id", "selected_drive_scale", "selected_score", "runner_up_phase_id", "score_margin"]
ORDER_COLUMNS = ["drive_scale", "twist", "ordered_phase_span", "reversed_phase_span", "ordering_phase_rms", "unitary_fro_misfit", "commutator_fro_norm"]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def pauli_label(n, ops):
    chars = ["I"] * n
    for index, op in ops.items():
        chars[n - 1 - int(index)] = op
    return "".join(chars)


def sparse_op(n, terms):
    return SparsePauliOp.from_list([(pauli_label(n, ops), complex(coeff)) for ops, coeff in terms]).to_matrix(sparse=False)


def build_operators(protocol, drive_scale, twist):
    n = int(protocol["n_qubits"])
    z_terms = []
    x_terms = []
    fields = [float(v) for v in protocol["z_fields"]]
    for i in range(n):
        j = (i + 1) % n
        boundary = i == n - 1
        z_terms.append(({i: "Z", j: "Z"}, -float(protocol["jzz"]) * (math.cos(twist) if boundary else 1.0)))
        if boundary:
            z_terms.append(({i: "X", j: "Y"}, -0.19 * math.sin(twist)))
            z_terms.append(({i: "Y", j: "X"}, 0.19 * math.sin(twist)))
        z_terms.append(({i: "Z"}, fields[i]))
        x_terms.append(({i: "X"}, -float(protocol["g_base"]) * float(drive_scale)))
        x_terms.append(({i: "X", j: "X"}, float(protocol["x_bond"]) * (1.0 + 0.12 * math.cos(twist + i))))
    hz = sparse_op(n, z_terms)
    hx = sparse_op(n, x_terms)
    if not np.all(np.isfinite(hz)) or not np.all(np.isfinite(hx)):
        raise ValueError("non-finite Hamiltonian matrix")
    return hz, hx


def parity_x_operator(n):
    return sparse_op(n, [({i: "X" for i in range(n)}, 1.0)])


def staggered_z_operator(n):
    return sparse_op(n, [({i: "Z"}, ((-1.0) ** i) / n) for i in range(n)])


def half_entropy(vec, n):
    left = 2 ** (n // 2)
    right = 2 ** (n - n // 2)
    psi = np.asarray(vec).reshape((left, right))
    rho = psi @ psi.conj().T
    vals = np.linalg.eigvalsh((rho + rho.conj().T) / 2.0)
    vals = vals[vals > 1e-13]
    return float(-np.sum(vals * np.log(vals)) / math.log(left))


def floquet_states(protocol, drive_scale, twist):
    n = int(protocol["n_qubits"])
    hz, hx = build_operators(protocol, drive_scale, twist)
    unitary = expm(-1j * float(protocol["tau_x"]) * hx) @ expm(-1j * float(protocol["tau_z"]) * hz)
    vals, vecs = eig(unitary)
    phases = np.angle(vals)
    order = np.lexsort((np.arange(len(phases)), phases))
    phases = phases[order]
    vecs = vecs[:, order]
    px = parity_x_operator(n)
    sz = staggered_z_operator(n)
    rows = []
    for state_index, phase in enumerate(phases):
        vec = vecs[:, state_index] / np.linalg.norm(vecs[:, state_index])
        rows.append({
            "drive_scale": float(drive_scale),
            "twist": float(twist),
            "state_index": int(state_index),
            "quasienergy_rad": float(phase),
            "parity_x": float(np.real(np.vdot(vec, px @ vec))),
            "staggered_z": float(np.real(np.vdot(vec, sz @ vec))),
            "half_chain_entropy": half_entropy(vec, n),
            "_vec": vec,
        })
    return rows


def circular_phase_diff(a, b):
    return abs(math.atan2(math.sin(a - b), math.cos(a - b)))


def ordering_audit(protocol):
    rows = []
    dim = float(2 ** int(protocol["n_qubits"]))
    for drive_scale in protocol["drive_scales"]:
        for twist in protocol["twists"]:
            hz, hx = build_operators(protocol, float(drive_scale), float(twist))
            uz = expm(-1j * float(protocol["tau_z"]) * hz)
            ux = expm(-1j * float(protocol["tau_x"]) * hx)
            ordered = ux @ uz
            reversed_unitary = uz @ ux
            ordered_phases = np.sort(np.angle(eig(ordered)[0]))
            reversed_phases = np.sort(np.angle(eig(reversed_unitary)[0]))
            phase_diffs = [
                circular_phase_diff(float(a), float(b))
                for a, b in zip(ordered_phases, reversed_phases)
            ]
            commutator = hx @ hz - hz @ hx
            rows.append({
                "drive_scale": float(drive_scale),
                "twist": float(twist),
                "ordered_phase_span": float(np.max(ordered_phases) - np.min(ordered_phases)),
                "reversed_phase_span": float(np.max(reversed_phases) - np.min(reversed_phases)),
                "ordering_phase_rms": float(math.sqrt(np.mean(np.square(phase_diffs)))),
                "unitary_fro_misfit": float(np.linalg.norm(ordered - reversed_unitary, ord="fro") / math.sqrt(dim)),
                "commutator_fro_norm": float(np.linalg.norm(commutator, ord="fro") / dim),
            })
    return rows


def track_drive(protocol, drive_scale, cuts):
    twists = [float(x) for x in protocol["twists"]]
    states_by_twist = [floquet_states(protocol, drive_scale, twist) for twist in twists]
    tracks = [[row] for row in states_by_twist[0]]
    overlaps = [[] for _ in tracks]
    weights = protocol["assignment_weights"]
    current_order = list(range(len(tracks)))
    for step in range(len(twists) - 1):
        left = [tracks[index][-1] for index in current_order]
        right = states_by_twist[step + 1]
        cost = np.zeros((len(left), len(right)), dtype=float)
        for i, a in enumerate(left):
            for j, b in enumerate(right):
                overlap = abs(np.vdot(a["_vec"], b["_vec"]))
                cost[i, j] = (
                    float(weights["overlap"]) * (1.0 - overlap)
                    + float(weights["phase"]) * circular_phase_diff(a["quasienergy_rad"], b["quasienergy_rad"]) / math.pi
                    + float(weights["imbalance"]) * abs(a["staggered_z"] - b["staggered_z"])
                )
        left_index, right_index = linear_sum_assignment(cost)
        if len(left_index) != len(left) or len(set(map(int, right_index))) != len(right_index):
            raise ValueError("state tracking assignment failed")
        next_order = []
        for i, j in zip(left_index, right_index):
            track_index = current_order[int(i)]
            tracks[track_index].append(right[int(j)])
            overlaps[track_index].append(float(abs(np.vdot(left[int(i)]["_vec"], right[int(j)]["_vec"]))))
            next_order.append(track_index)
        current_order = next_order
    state_rows = []
    for twist_rows in states_by_twist:
        for row in twist_rows:
            state_rows.append({key: value for key, value in row.items() if key != "_vec"})
    track_rows = []
    graph = nx.Graph()
    for track_id, rows in enumerate(tracks):
        phases = np.unwrap([row["quasienergy_rad"] for row in rows])
        pi_flags = [abs(abs(row["quasienergy_rad"]) - math.pi) <= cuts["pi_window_rad"] for row in rows]
        entropy_flags = [row["half_chain_entropy"] <= cuts["entropy_cut"] for row in rows]
        imbalance_flags = [abs(row["staggered_z"]) >= cuts["imbalance_cut"] for row in rows]
        nodes = [(track_id, row["twist"]) for row in rows]
        graph.add_nodes_from(nodes)
        for a, b in zip(rows[:-1], rows[1:]):
            if abs(np.vdot(a["_vec"], b["_vec"])) >= float(protocol["connectivity_overlap_threshold"]):
                graph.add_edge((track_id, a["twist"]), (track_id, b["twist"]))
        connected = nx.is_connected(graph.subgraph(nodes))
        track_rows.append({
            "drive_scale": float(drive_scale),
            "track_id": int(track_id),
            "twist_start": float(twists[0]),
            "twist_stop": float(twists[-1]),
            "mean_overlap": float(np.mean(overlaps[track_id])),
            "phase_winding": float((phases[-1] - phases[0]) / (2.0 * math.pi)),
            "pi_member_count": int(sum(pi_flags)),
            "low_entropy_count": int(sum(1 for pi_flag, entropy_flag in zip(pi_flags, entropy_flags) if pi_flag and entropy_flag)),
            "imbalance_count": int(sum(1 for pi_flag, imbalance_flag in zip(pi_flags, imbalance_flags) if pi_flag and imbalance_flag)),
            "connected": "true" if connected else "false",
        })
    return state_rows, track_rows


def load_rules(path):
    rows = pd.read_csv(path).to_dict(orient="records")
    required = {
        "phase_id",
        "target_pi_fraction",
        "target_winding",
        "target_low_entropy_fraction",
        "target_imbalance_fraction",
    }
    if not rows:
        raise ValueError("candidate phase rules are empty")
    for row in rows:
        if not required.issubset(row.keys()) or not str(row.get("phase_id", "")).strip():
            raise ValueError("candidate phase rule table is malformed")
        for key in required - {"phase_id"}:
            if not math.isfinite(float(row[key])):
                raise ValueError("candidate phase rule target is non-finite")
    return rows


def score_drive(track_rows, rules, protocol):
    n_tracks = len(track_rows)
    pi_tracks = [row for row in track_rows if int(row["pi_member_count"]) > 0]
    pi_fraction = len(pi_tracks) / max(1, n_tracks)
    if pi_tracks:
        winding_index = float(np.mean([abs(float(row["phase_winding"])) for row in pi_tracks]))
        low_entropy_fraction = sum(1 for row in pi_tracks if int(row["low_entropy_count"]) > 0) / len(pi_tracks)
        imbalance_fraction = sum(1 for row in pi_tracks if int(row["imbalance_count"]) > 0) / len(pi_tracks)
        connectivity_penalty = sum(1 for row in pi_tracks if row["connected"] != "true") / len(pi_tracks)
    else:
        winding_index = low_entropy_fraction = imbalance_fraction = 0.0
        connectivity_penalty = 1.0
    weights = protocol["score_weights"]
    rows = []
    for rule in rules:
        score = (
            float(weights["pi_fraction"]) * abs(pi_fraction - float(rule["target_pi_fraction"]))
            + float(weights["winding"]) * abs(winding_index - float(rule["target_winding"]))
            + float(weights["entropy"]) * abs(low_entropy_fraction - float(rule["target_low_entropy_fraction"]))
            + float(weights["imbalance"]) * abs(imbalance_fraction - float(rule["target_imbalance_fraction"]))
            + float(weights["connectivity"]) * connectivity_penalty
        )
        if not math.isfinite(score):
            raise ValueError("non-finite phase score")
        rows.append({
            "drive_scale": float(track_rows[0]["drive_scale"]),
            "phase_id": rule["phase_id"],
            "pi_fraction": pi_fraction,
            "winding_index": winding_index,
            "low_entropy_fraction": low_entropy_fraction,
            "imbalance_fraction": imbalance_fraction,
            "connectivity_penalty": connectivity_penalty,
            "composite_score": float(score),
            "score_margin": "",
            "selected": "false",
        })
    rows.sort(key=lambda row: (row["composite_score"], row["drive_scale"], row["phase_id"]))
    return rows


def analyze(data_dir, cuts=None):
    data_dir = Path(data_dir)
    protocol = read_json(data_dir / "protocol.json")
    weights_table = pd.read_csv(data_dir / "observable_weights.csv")
    required_observables = {"pi_fraction", "winding", "low_entropy_fraction", "imbalance_fraction", "connectivity_penalty"}
    if not {"observable", "weight"}.issubset(set(weights_table.columns)):
        raise ValueError("observable weight table has malformed columns")
    if set(weights_table["observable"]) != required_observables or len(weights_table) != len(required_observables):
        raise ValueError("observable weight table does not match required score terms")
    for value in weights_table["weight"]:
        if not math.isfinite(float(value)):
            raise ValueError("observable weight table has non-finite weights")
    rules = load_rules(data_dir / "candidate_phase_rules.csv")
    if cuts is None:
        cuts = {
            "pi_window_rad": float(protocol["pi_window_rad"]),
            "entropy_cut": float(protocol["entropy_cut"]),
            "imbalance_cut": float(protocol["imbalance_cut"]),
        }
    state_rows = []
    track_rows = []
    score_rows = []
    for drive_scale in protocol["drive_scales"]:
        states, tracks = track_drive(protocol, float(drive_scale), cuts)
        state_rows.extend(states)
        track_rows.extend(tracks)
        score_rows.extend(score_drive(tracks, rules, protocol))
    score_rows.sort(key=lambda row: (row["composite_score"], row["drive_scale"], row["phase_id"]))
    if len(score_rows) < 2:
        raise ValueError("at least two candidate score rows are required")
    margin = score_rows[1]["composite_score"] - score_rows[0]["composite_score"]
    for index, row in enumerate(score_rows):
        row["selected"] = "true" if index == 0 else "false"
        row["score_margin"] = margin if index == 0 else ""
    best = score_rows[0]
    answer = {
        "selected_phase_id": best["phase_id"],
        "selected_drive_scale": round(float(best["drive_scale"]), 10),
        "selected_score_margin": round(float(margin), 10),
        "selected_pi_fraction": round(float(best["pi_fraction"]), 10),
        "selected_winding_index": round(float(best["winding_index"]), 10),
    }
    return protocol, state_rows, track_rows, score_rows, answer


def sensitivity(data_dir):
    protocol = read_json(Path(data_dir) / "protocol.json")
    rows = []
    for index, scenario in enumerate(protocol["sensitivity_grid"]):
        cuts = {
            "pi_window_rad": float(scenario["pi_window_rad"]),
            "entropy_cut": float(scenario["entropy_cut"]),
            "imbalance_cut": float(scenario["imbalance_cut"]),
        }
        _, _, _, scores, _ = analyze(data_dir, cuts)
        rows.append({
            "scenario_id": index,
            "scenario": scenario["scenario"],
            "pi_window_rad": cuts["pi_window_rad"],
            "entropy_cut": cuts["entropy_cut"],
            "imbalance_cut": cuts["imbalance_cut"],
            "selected_phase_id": scores[0]["phase_id"],
            "selected_drive_scale": float(scores[0]["drive_scale"]),
            "selected_score": float(scores[0]["composite_score"]),
            "runner_up_phase_id": scores[1]["phase_id"],
            "score_margin": float(scores[1]["composite_score"] - scores[0]["composite_score"]),
        })
    return rows


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def write_report(path, answer, scores, sens_rows, order_rows):
    selected = scores[0]
    runner = scores[1]
    selected_order = [row for row in order_rows if abs(float(row["drive_scale"]) - answer["selected_drive_scale"]) < 1e-12]
    selected_order_mean = float(np.mean([row["ordering_phase_rms"] for row in selected_order]))
    selected_order_max = float(np.max([row["unitary_fro_misfit"] for row in selected_order]))
    stable = sum(
        1 for row in sens_rows
        if row["selected_phase_id"] == answer["selected_phase_id"]
        and abs(float(row["selected_drive_scale"]) - answer["selected_drive_scale"]) < 1e-12
    )
    stability_text = (
        "so the nominal answer is stable across the declared sensitivity scenarios"
        if stable == len(sens_rows)
        else "so the nominal answer is the best score under the base protocol but not a robust winner across every declared scenario"
    )
    report = f"""# Quantum Floquet phase report

The workflow analyzed a kicked six-qubit spin ring as a finite-size quantum Floquet spectroscopy problem. It used Qiskit SparsePauliOp for Pauli matrices, SciPy for matrix exponentials, eigensystems, and assignments, NetworkX for path connectivity, and pandas to read and validate the CSV rule and weight tables before constructing score rows from candidate-rule records. The first Hamiltonian contains the periodic negative ZZ coupling, the twist-dependent boundary chiral terms, and the site-resolved Z fields. The second Hamiltonian contains the transverse X drive and XX bonds. These two noncommuting pieces are applied as the ordered Floquet product exp(-i tau_x H_x) exp(-i tau_z H_z), so they are not interchangeable in general. These operators produce the mounted spectrum and tracked observables, which are then matched against candidate-rule targets to select the reported phase label.

The numerical stage exponentiates the two Hamiltonian pieces, diagonalizes the unitary Floquet operator, and normalizes every eigenvector before computing observables. The next stage solves a one-to-one assignment between neighboring twist points, which prevents the same eigenstate from being reused when tracks cross or reorder. The graph stage then checks whether each tracked near-pi path remains connected across the twist sweep. These handoffs make the tools load-bearing: changing operator construction, unitary diagonalization, assignment, or connectivity can change the final selected phase or the score margin.

The order-audit table is a control for the noncommuting Floquet construction. For every drive scale and twist it recomputes the protocol with the two exponentials reversed, compares the sorted quasienergy spectra, records the ordered and reversed phase spans, and reports circular phase RMS, normalized Frobenius unitary misfit, and normalized Hamiltonian commutator norm. The selected drive has mean ordering phase RMS {selected_order_mean:.10g} and maximum unitary Frobenius misfit {selected_order_max:.10g}. The commutator norm quantifies noncommutation of the two Hamiltonian pieces, while the unitary misfit checks matrix-level noninterchangeability of the declared and reversed products. This audit is not a second phase label and does not compute reversed-order tracks or candidate scores.

The selected phase is `{answer['selected_phase_id']}` at drive scale {answer['selected_drive_scale']:.10g}. Its composite score is {float(selected['composite_score']):.10g}; the nearest scored row is `{runner['phase_id']}` at drive scale {float(runner['drive_scale']):.10g}, giving a runner-up minus selected margin of {answer['selected_score_margin']:.10g}. The selected pi-window track fraction is {answer['selected_pi_fraction']:.10g}, and the selected winding index is {answer['selected_winding_index']:.10g}.

The state-spectrum table supplies quasienergies, global X-parity expectation, staggered Z imbalance, and half-chain entropy. Near-pi quasienergy membership is used as a finite-size Floquet diagnostic, not as a standalone proof of a phase. Half-chain entropy helps separate localized or weakly mixed eigenstates from more mixed states, while appreciable absolute staggered Z imbalance is evidence of alternating Z-basis order. X-parity is kept as a separate symmetry diagnostic so it is not collapsed into the quasienergy evidence. The track table records the mean overlap, phase winding, pi membership count, low-entropy count, imbalance count, and lowercase connected flag for each tracked path. A track contributes to the pi, low-entropy, or imbalance fractions when the relevant count is greater than zero, so partial membership across the twist grid remains scientifically meaningful. The selected winding index is the mean absolute tracked quasienergy winding of the near-pi paths across the boundary twist sweep.

The candidate-score table compares the computed track summaries with each finite-size phase rule only after the spectrum and track evidence have been produced. The selected row is therefore an evidence-based finite-size match to the mounted protocol, and the runner-up margin reports how sharply that match separates from the nearest scored row.

The sensitivity audit reran the spectrum, tracking, scoring, and final selection under {len(sens_rows)} changes to the pi-window, entropy, and imbalance cuts. The selected phase and drive scale remained stable in {stable} of {len(sens_rows)} scenarios, {stability_text}. This is a robustness check over declared analysis choices, not a calibrated probability that the phase is true. A small margin, a changed sensitivity winner, disconnected near-pi tracks, or too few near-pi tracks would limit confidence in the finite-size phase label.

Finite Hamiltonian matrices are necessary because non-finite entries would make the Floquet spectrum physically uninterpretable. The overlap, circular-phase, and imbalance terms jointly define continuity for the global twist assignment, and finite candidate-rule targets and finite composite scores are required before a rule distance, ranking, or margin can be interpreted. The result is a finite-size numerical classification of the mounted model, not a thermodynamic proof. It assumes the supplied Hamiltonian coefficients, candidate phase rules, twist grid, and drive grid are the intended quantum protocol. It does not establish behavior for larger systems, open-system decoherence, arbitrary disorder, or continuous parameter regions outside the mounted inputs.
"""
    path.write_text(report, encoding="utf-8")


def run(data_dir, output_dir):
    output_dir = Path(output_dir)
    protocol, state_rows, track_rows, score_rows, answer = analyze(data_dir)
    sens_rows = sensitivity(data_dir)
    inter = output_dir / "intermediate"
    write_csv(inter / "state_spectrum.csv", STATE_COLUMNS, sorted(state_rows, key=lambda row: (row["drive_scale"], row["twist"], row["state_index"])))
    write_csv(inter / "twist_tracks.csv", TRACK_COLUMNS, sorted(track_rows, key=lambda row: (row["drive_scale"], row["track_id"])))
    write_csv(inter / "candidate_scores.csv", SCORE_COLUMNS, score_rows)
    write_csv(inter / "sensitivity_audit.csv", SENS_COLUMNS, sens_rows)
    order_rows = ordering_audit(protocol)
    write_csv(inter / "order_audit.csv", ORDER_COLUMNS, sorted(order_rows, key=lambda row: (row["drive_scale"], row["twist"])))
    (output_dir / "answer.json").write_text(json.dumps(answer, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_report(output_dir / "report.md", answer, score_rows, sens_rows, order_rows)
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="/home/agent/data")
    parser.add_argument("--output-dir", default="/home/agent/results")
    args = parser.parse_args()
    run(args.data_dir, args.output_dir)


if __name__ == "__main__":
    main()
