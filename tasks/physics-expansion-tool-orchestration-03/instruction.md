# Physics Expansion: quantum Floquet phase orchestration

## Objective

Determine which finite-size Floquet phase label best explains a twisted kicked-spin-ring protocol. The result is intended for quantum-physics researchers who need a reproducible numerical classification before using the model for a larger parameter study.

This is a Tool Orchestration task. Correctness depends on transferring quantum evidence through four load-bearing stages:

1. Qiskit builds the Pauli-operator Hamiltonian pieces for each drive scale and twist.
2. SciPy exponentiates the Hamiltonian pieces, diagonalizes the Floquet unitary, compares the ordered product with the reversed product, and solves global one-to-one state assignments.
3. NetworkX validates connected tracked-state graphs across the twist sweep.
4. pandas-readable rule and weight tables compare tracked observables with candidate finite-size Floquet phase rules and rerun sensitivity scenarios.

## Environment and inputs

The container is offline. It provides Python 3.11, Qiskit 1.4.5, NumPy 1.26.4, SciPy 1.11.4, pandas 2.2.2, and NetworkX 3.2.1.

All inputs are under `/home/agent/data/`:

- `/home/agent/data/protocol.json`: spin-ring size, Floquet times, Hamiltonian coefficients, drive scales, twist values, tracking weights, scoring weights, and sensitivity scenarios.
- `/home/agent/data/candidate_phase_rules.csv`: candidate finite-size Floquet phase labels and target summary values.
- `/home/agent/data/observable_weights.csv`: authoritative schema for the scoring observables. The file lists exactly the five required observable names (`pi_fraction`, `winding`, `low_entropy_fraction`, `imbalance_fraction`, `connectivity_penalty`) with their finite numeric weights and human-readable descriptions. A valid pipeline must verify that this file contains the complete expected observable set with finite weights before computing candidate scores; if it does not, the workflow must stop with an error rather than producing partial or incorrect output.
- `/home/agent/data/source_url.txt`: provenance link for the local quantum-computing source project. It is not a numerical input.

The workflow must complete on one CPU with 2 GB RAM in 180 seconds when the container's numerical thread environment variables are pinned to one thread.

## Scientific contract

For every drive scale and twist in the protocol, construct a kicked six-qubit periodic spin-ring Floquet operator. Use Qiskit Pauli strings with qubit 0 at the rightmost Pauli-string position. The first Hamiltonian contains periodic `ZZ` couplings with coefficient `-jzz`, with the last bond additionally multiplied by `cos(twist)`, the listed `Z` fields, and the boundary chiral terms `-0.19*sin(twist)*X_last Y_0 + 0.19*sin(twist)*Y_last X_0`. The second Hamiltonian contains the transverse `X` field with coefficient `-g_base * drive_scale` on every qubit and nearest-neighbor `XX` couplings with coefficient `x_bond * (1 + 0.12*cos(twist + i))`. The Floquet unitary is `U = exp(-i*tau_x*H_x) exp(-i*tau_z*H_z)`.

For each unitary, compute every eigenphase in radians on `(-pi, pi]`, sort states by increasing eigenphase, and evaluate these observables for each normalized eigenvector: global X-parity expectation, staggered Z imbalance `sum_i (-1)^i Z_i / n_qubits`, and normalized half-chain von Neumann entropy using the left half of the computational basis bipartition.

For every drive scale and twist, also build a separate ordered-product audit. Compare the declared ordered unitary `exp(-i*tau_x*H_x) exp(-i*tau_z*H_z)` with the reversed unitary `exp(-i*tau_z*H_z) exp(-i*tau_x*H_x)`. Report the ordered and reversed sorted-eigenphase spans, the RMS circular difference between the two sorted phase lists, the normalized Frobenius norm `||U_ordered - U_reversed||_F / sqrt(dim)`, and the normalized Hamiltonian commutator norm `||H_x H_z - H_z H_x||_F / dim`. This audit is a control for ordering dependence; it must not replace the declared ordered product used for state tracking and scoring.

For each drive scale, track eigenstates across the twist grid with a global one-to-one assignment between consecutive twists. The assignment cost is `overlap_weight*(1 - |<psi_a|psi_b>|) + phase_weight*circular_phase_difference/pi + imbalance_weight*abs(staggered_z_a - staggered_z_b)`, using weights from `protocol.json`. A track begins at the first twist and follows assignments through the final twist. For each track, report mean adjacent overlap, phase winding `(unwrap(final_phase) - unwrap(initial_phase))/(2*pi)`, the number of twist points inside the pi window, the number of pi-window points also below the entropy cut, the number of pi-window points also above the imbalance cut, and whether the track graph is connected using `connectivity_overlap_threshold` from `protocol.json`.

For each drive scale, summarize all tracks and compare them with every row in `candidate_phase_rules.csv`. A track qualifies as a pi track when `pi_member_count > 0`. A pi track qualifies for the low-entropy fraction when `low_entropy_count > 0`, and qualifies for the imbalance fraction when `imbalance_count > 0`. The summary values are pi-track fraction, mean absolute winding over pi tracks, low-entropy pi-track fraction, imbalance pi-track fraction, and disconnected-pi-track penalty. If there are no pi tracks, use zero for pi fraction, winding index, low-entropy fraction, and imbalance fraction, and use one for the connectivity penalty. The composite score is the weighted absolute difference from the candidate targets plus the connectivity penalty term, using `score_weights` from `protocol.json`. Select the row with the smallest composite score over all drive scales and phase labels, breaking ties by smaller drive scale and then lexicographic phase id. The selected score margin is the runner-up composite score minus the selected composite score.

Run every sensitivity scenario declared in `protocol.json`. Each scenario changes the pi-window, entropy, and imbalance cuts. The sensitivity audit must recompute state tracking, phase scoring, and final selection under that scenario.

## Deliverables

Write exactly these artifacts below `/home/agent/results/`:

- `/home/agent/results/code/pipeline.py`: a rerunnable offline workflow. Running `python /home/agent/results/code/pipeline.py --data-dir /home/agent/data --output-dir DIR` must recreate every artifact listed below in `DIR`.
- `/home/agent/results/intermediate/state_spectrum.csv`: columns `drive_scale,twist,state_index,quasienergy_rad,parity_x,staggered_z,half_chain_entropy`.
- `/home/agent/results/intermediate/twist_tracks.csv`: columns `drive_scale,track_id,twist_start,twist_stop,mean_overlap,phase_winding,pi_member_count,low_entropy_count,imbalance_count,connected`.
- `/home/agent/results/intermediate/candidate_scores.csv`: columns `drive_scale,phase_id,pi_fraction,winding_index,low_entropy_fraction,imbalance_fraction,connectivity_penalty,composite_score,score_margin,selected`.
- `/home/agent/results/intermediate/sensitivity_audit.csv`: columns `scenario_id,scenario,pi_window_rad,entropy_cut,imbalance_cut,selected_phase_id,selected_drive_scale,selected_score,runner_up_phase_id,score_margin`.
- `/home/agent/results/intermediate/order_audit.csv`: columns `drive_scale,twist,ordered_phase_span,reversed_phase_span,ordering_phase_rms,unitary_fro_misfit,commutator_fro_norm`.
- `/home/agent/results/answer.json`: exactly five keys: string `selected_phase_id`, numeric `selected_drive_scale`, numeric `selected_score_margin`, numeric `selected_pi_fraction`, and numeric `selected_winding_index`.
- `/home/agent/results/report.md`: a concise scientific report that identifies actual tool calls and parameters, explains each handoff, states the final decision, compares the selected phase against the nearest alternative, interprets sensitivity stability, and states limitations. The report must distinguish the two Hamiltonian pieces in the ordered Floquet product and explain why they cannot generally be interchanged. It must interpret the order-audit table as a matrix-level ordering-dependence control rather than as a second phase label or a reversed-order phase selection. It must also explain why finite Hamiltonian matrices are required for interpretable Floquet-unitary and quasienergy results, why finite candidate-rule targets are required for meaningful rule-distance comparison, and why finite composite scores are required to rank candidates and interpret the selected-to-runner-up margin.

CSV state indices and track ids are zero-based. `state_spectrum.csv` must contain one row for every drive-scale, twist, and Hilbert-space eigenstate. `twist_tracks.csv` must contain one row for every drive-scale and initial-twist eigenstate, and its `connected` column must use lowercase `true` or `false`. `candidate_scores.csv` must contain one row for every drive-scale and candidate phase rule. `order_audit.csv` must contain one row for every drive-scale and twist. The `selected` column must be lowercase `true` only for the globally selected row and lowercase `false` otherwise. `score_margin` is numeric only for the selected row and empty for all others. `scenario_id` is the zero-based row position of the sensitivity scenario in `protocol.json` `sensitivity_grid`. Floating-point CSV fields must retain at least ten significant digits. JSON must be strict JSON.

Sort `state_spectrum.csv` by increasing drive scale, increasing twist, and increasing state index. Sort `twist_tracks.csv` by increasing drive scale and increasing track id. Sort `candidate_scores.csv` by increasing composite score, then drive scale, then phase id. Sort `sensitivity_audit.csv` by increasing scenario id. Sort `order_audit.csv` by increasing drive scale and increasing twist.

The pipeline must be data-dependent. It must accept another otherwise schema-compatible input set in which any one of these changes is made: `g_base` is perturbed within `[0.9, 1.5]`, one or more twist values are shifted while remaining in `[-0.7, 0.7]`, or candidate target values are changed within `[0, 1]`. It must recompute every affected intermediate artifact and final answer from those inputs.

Numeric acceptance uses `rtol=2e-6` and `atol=2e-8` for rounded `answer.json` values. Recomputed CSV quantities use `rtol=3e-6` and `atol=3e-8` for spectrum, track, score, sensitivity, and order-audit evidence.

## Validation

Validate finite Hamiltonian matrices, unitary eigenvectors, one-to-one assignments, connectedness calculations, finite composite scores, agreement between the selected answer and `candidate_scores.csv`, and recomputation of sensitivity rows rather than copying the nominal answer. A failed or schema-invalid stage must stop the workflow rather than being passed downstream.

The report must scientifically justify why quasienergy, parity, staggered imbalance, entanglement, twist tracking, graph connectivity, order-dependence auditing, and sensitivity reruns are relevant to a finite-size Floquet phase label. It must explain that candidate phase labels come from matching computed observables against candidate-rule targets, not from the spectrum alone. It must state that the conclusion is limited to the mounted finite spin ring, grids, Hamiltonian coefficients, candidate rules, and closed-system unitary dynamics.
