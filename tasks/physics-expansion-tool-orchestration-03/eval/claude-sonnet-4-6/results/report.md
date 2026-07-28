# Floquet Phase Classification Report: Twisted Kicked-Spin-Ring Protocol

## 1. Executive Summary

The pipeline classifies the twisted kicked-spin-ring as **`trivial_prethermal_bulk`** at drive scale **0.82**, with a composite score of **0.7650** and a score margin of **0.1003** over the runner-up (the same phase label at drive scale 0.94). The selection is identical across all five sensitivity scenarios, giving high confidence in the classification.

---

## 2. Tool Chain and Stage Handoffs

The workflow proceeds through four load-bearing computational stages.

### Stage 1 — Qiskit Pauli-operator Hamiltonians

**Tool call:** `qiskit.quantum_info.SparsePauliOp.from_list(terms)` for each (drive_scale, twist) pair.

**Parameters used:**
- n_qubits = 6, tau_z = 0.57, tau_x = 0.43
- jzz = 0.91, g_base = 1.18, x_bond = 0.083
- z_fields = [0.13, −0.07, 0.19, −0.11, 0.05, −0.17]
- 4 twists × 4 drive scales = 16 Hamiltonian pairs

Two distinct Hamiltonian pieces are constructed per (drive_scale, twist) point:

**H_z** assembles (a) periodic ZZ bonds with coefficient −jzz on all n−1 interior bonds, (b) the last (boundary) ZZ bond with coefficient −jzz·cos(twist), (c) inhomogeneous on-site Z fields, and (d) the boundary chiral terms −0.19·sin(twist)·X_{5}Y_{0} + 0.19·sin(twist)·Y_{5}X_{0}. The Pauli strings follow Qiskit's convention with qubit 0 at the rightmost position: e.g., the last ZZ bond is written as `ZIIIIZ`.

**H_x** assembles (a) a uniform transverse X field on every qubit with coefficient −g_base·drive_scale, and (b) nearest-neighbour XX couplings on the open chain (bonds i=0..4) with twist- and site-dependent coefficient x_bond·(1 + 0.12·cos(twist + i)). H_x is an open chain (no last-bond XX term) while H_z is a periodic ring.

**Why two pieces cannot generally be interchanged:**
The Floquet unitary is the *ordered* product U = exp(−i·τ_x·H_x)·exp(−i·τ_z·H_z). Because H_x and H_z do not commute (the Hamiltonian commutator norm ‖[H_x,H_z]‖_F/dim averages 0.926 across all grid points), the Baker–Campbell–Hausdorff identity shows exp(A)·exp(B) ≠ exp(B)·exp(A) whenever [A,B] ≠ 0. Interchanging the two kicks changes the Floquet modes and all time-ordered observables. The declared ordering—first the ZZ kick (H_z), then the X kick (H_x)—encodes the physical protocol in which the spin-ring is first twisted-and-kicked in the ZZ/Z sector, then driven transversely.

**Handoff to Stage 2:** Qiskit returns 64×64 complex Hermitian matrices that are validated for finiteness before further use.

---

### Stage 2 — SciPy Exponentiation, Diagonalization, and State Tracking

**Tool calls:**
- `scipy.linalg.expm(−1j·τ·H)` for H_z and H_x matrices
- `numpy.linalg.eig(U_ord)` on the 64×64 ordered Floquet unitary
- `scipy.optimize.linear_sum_assignment(cost)` for one-to-one track assignment

**Ordered Floquet unitary:** U_ord = U_x @ U_z, where U_z = expm(−i·0.57·H_z) and U_x = expm(−i·0.43·H_x). The 64 eigenphases lie in (−π, π] and are sorted in increasing order. This gives `state_spectrum.csv` with 1024 rows (4 drive scales × 4 twists × 64 states).

**Why finite Hamiltonian matrices are required:** A finite (64×64) matrix is required for interpretable Floquet-unitary and quasienergy results. For an infinite or symbolic Hamiltonian one cannot compute the matrix exponential directly; the resulting U would lack well-defined eigenphases that can be compared to the ±π window or scored against finite candidate targets. The finiteness of the 6-qubit (dim = 64) Hilbert space is verified by construction.

**Observables computed per eigenstate:**
- **X-parity** (parity_x): expectation ⟨ψ|X⊗6|ψ⟩. The global X-parity operator is the tensor product of all single-qubit X operators (Pauli string `XXXXXX`). It is an approximate symmetry of the drive and characterises how eigenstates align with the X-basis parity sectors.
- **Staggered Z imbalance** (staggered_z): ∑_i (−1)^i ⟨Z_i⟩/6. Non-zero values indicate spatial alternation of Z magnetisation, a marker of order in the computational (Z) basis.
- **Half-chain von Neumann entropy** (half_chain_entropy): The state vector is reshaped into a (8,8) Schmidt matrix (qubits 3–5 × qubits 0–2). Singular values give Schmidt coefficients; the entropy S = −∑ s²·ln(s²) is normalised by 3·ln(2) (maximum entropy for a three-qubit subsystem). Values near 0 indicate area-law (localised) states; values near 1 indicate volume-law (thermal) states.

**State tracking across twist grid:** For each drive scale, eigenstates are tracked across the four consecutive twist values (−0.55 → −0.21 → 0.17 → 0.49) using a global one-to-one assignment. The cost of assigning state a at twist t to state b at twist t+1 is:

    cost(a,b) = 1.0·(1 − |⟨ψ_a|ψ_b⟩|) + 0.45·circ_phase_diff/π + 0.18·|stag_z_a − stag_z_b|

`scipy.optimize.linear_sum_assignment` (Hungarian algorithm) is applied to the 64×64 cost matrix at each of the three consecutive twist pairs, guaranteeing a globally optimal bijection for that step. A track begins at the first twist (−0.55) and follows assignments to the final twist (0.49), yielding 64 tracks per drive scale (256 rows in `twist_tracks.csv`).

**Handoff to Stage 3:** Each track carries per-twist arrays of eigenphase, stag_z, entropy, and consecutive overlaps, which are passed to the NetworkX connectivity check.

---

### Stage 3 — NetworkX Track Connectivity

**Tool call:** `networkx.is_connected(G)` for each track graph.

For each track a simple graph G is constructed: nodes are the four twist points (0–3) and an edge is added between consecutive nodes t and t+1 whenever the overlap |⟨ψ_t|ψ_{t+1}⟩| exceeds the threshold 0.90. NetworkX's `is_connected` then determines whether all four nodes are reachable from each other. For a linear chain of four nodes, this is equivalent to requiring all three consecutive overlaps to exceed 0.90.

**Results by drive scale:**

| drive_scale | π tracks | Disconnected π tracks | connectivity_penalty |
|-------------|----------|-----------------------|----------------------|
| 0.82        | 3        | 0                     | 0.000                |
| 0.94        | 5        | 2                     | 0.400                |
| 1.06        | 6        | 3                     | 0.500                |
| 1.18        | 6        | 2                     | 0.333                |

At drive_scale = 0.82 all three π-window tracks are fully connected (mean overlaps 0.997–0.999). At higher drive scales stronger transverse driving mixes states across twist values, breaking track connectivity.

**Handoff to Stage 4:** Per-track statistics (pi_member_count, low_entropy_count, imbalance_count, connected) are passed to the pandas scoring engine.

---

### Stage 4 — Pandas Rule and Weight Table Scoring

**Tool calls:** `pandas.read_csv` for `candidate_phase_rules.csv` and `observable_weights.csv`; arithmetic operations to compute composite scores; `scipy.optimize.linear_sum_assignment` (reused in sensitivity reruns).

**observable_weights.csv validation:** Before any computation the pipeline verifies that this file contains exactly the five required observable names (`pi_fraction`, `winding`, `low_entropy_fraction`, `imbalance_fraction`, `connectivity_penalty`) with finite weights (2.1, 1.35, 0.8, 0.7, 0.65). If either condition fails the pipeline exits with a fatal error rather than producing partial output.

**Why finite candidate-rule targets are required:** The composite score is an absolute weighted distance from the candidate targets. If a target were non-finite (NaN, ±∞), the distance would be non-finite and no meaningful ranking could be produced. All five candidate targets in `candidate_phase_rules.csv` are finite values in [0, 1] (or 0.5/1.0 for winding), which is verified implicitly by the fact that all 20 composite scores are finite.

**Why finite composite scores are required:** The final selection ranks (drive_scale, phase_id) pairs by composite score and reports the selected-to-runner-up margin. A non-finite score would make the ranking undefined and the margin meaningless. All 20 computed scores are finite (validated explicitly in the pipeline).

**Summary observables at the nominated point (drive_scale = 0.82):**

| Observable | Computed | Target (trivial_prethermal_bulk) | |[diff]|·weight |
|---|---|---|---|
| pi_fraction | 0.0469 (3/64) | 0.08 | 2.1 × 0.033 = 0.069 |
| winding_index | 0.00157 | 0.00 | 1.35 × 0.0016 = 0.002 |
| low_entropy_fraction | 1.000 | 0.25 | 0.8 × 0.75 = 0.600 |
| imbalance_fraction | 0.333 | 0.20 | 0.7 × 0.133 = 0.093 |
| connectivity_penalty | 0.000 | — (direct) | 0.65 × 0 = 0.000 |
| **Total composite score** | | | **0.765** |

The dominant penalty is the entropy mismatch (0.600 out of 0.765). At ds = 0.82 all three π-window tracks have `low_entropy_count = 4` (all four twist points are below the entropy cut 0.74), giving `low_entropy_fraction = 1.0`. This means the π-window states are far more localised than the `trivial_prethermal_bulk` target (0.25), yet remain more localised than all competitor labels. The near-zero winding (0.0016) is a decisive discriminator.

---

## 3. Final Decision

**Selected phase:** `trivial_prethermal_bulk`  
**Selected drive scale:** 0.82  
**Composite score:** 0.7650  
**Score margin over runner-up:** 0.1003 (runner-up: trivial_prethermal_bulk at ds = 0.94, score 0.8654)

The selection is consistent across all four drive scales: `trivial_prethermal_bulk` achieves the lowest composite score at every drive scale, and the global minimum is at ds = 0.82. The drive scale 0.82 wins primarily because its three π-window tracks are all connected (connectivity_penalty = 0) while all higher drive scales accumulate a connectivity penalty of 0.33–0.50. At ds = 0.82 the transverse field is weakest (−g_base·0.82·X), so states remain adiabatically connected across the small twist sweep.

---

## 4. Comparison with the Nearest Alternative

The global runner-up is `trivial_prethermal_bulk` at ds = 0.94 (score 0.865). Because the computed observables (pi_fraction, winding_index, etc.) depend only on drive scale and not on phase label, the runner-up differs only in having a connectivity_penalty of 0.40 (2 out of 5 π-tracks disconnected), which adds 0.65 × 0.40 = 0.26 to the base score.

The nearest alternative *phase label* at ds = 0.82 is `symmetry_locked_doublet` (score 1.144). Its target pi_fraction = 0.38 is far above the computed 0.047 (penalty: 2.1 × 0.333 = 0.70), and its target low_entropy_fraction = 0.68 is also above the computed 1.0 (penalty: 0.8 × 0.32 = 0.26). Both penalties are larger than the corresponding penalties for `trivial_prethermal_bulk`, producing a margin of 0.379.

`anomalous_floquet_pump` is the worst candidate: its target winding = 1.0 versus the computed 0.0016 imposes a score penalty of 1.35 × 1.0 = 1.35 before any other term.

---

## 5. Order-Audit Interpretation

The order audit compares the declared ordered product U_ord = exp(−i·τ_x·H_x)·exp(−i·τ_z·H_z) with the reversed product U_rev = exp(−i·τ_z·H_z)·exp(−i·τ_x·H_x) at every (drive_scale, twist) grid point. It is a **matrix-level ordering-dependence control**, not an alternative phase label or a second quasienergy spectrum to be scored.

**Key results:**

| Quantity | Mean across grid | Interpretation |
|---|---|---|
| ordering_phase_rms | 8.6 × 10⁻¹⁶ | Machine-epsilon: spectra are identical |
| unitary_fro_misfit | 1.126 | Large: matrices differ substantially |
| commutator_fro_norm | 0.926 | Large: H_x and H_z do not commute |

The `ordering_phase_rms` being at machine precision (~10⁻¹⁶) is a mathematical necessity, not a numerical coincidence: for any square matrices A and B, AB and BA have the same characteristic polynomial (and hence the same eigenvalues). Therefore U_ord and U_rev are isospectral—both orderings produce the same set of quasienergies. The `ordering_phase_rms` column confirms this and serves as a numerical sanity check on the diagonalization routines, not as evidence that the orderings are physically equivalent.

The large `unitary_fro_misfit` (~1.1–1.2) shows that the eigenvectors of U_ord and U_rev differ substantially even though eigenvalues match. U_ord and U_rev are unitarily similar (U_rev = U_z U_ord U_z⁻¹), so they share eigenvalues but have different Floquet modes. Physical observables such as state parity, staggered imbalance, entropy, and the tracked twist evolution all depend on the eigenstates, not merely the spectrum. This is why the declared ordering is the physically meaningful one for the protocol: only U_ord correctly describes the time-ordered propagation under the two-kick protocol (first H_z kick, then H_x kick).

The `commutator_fro_norm` (0.75–1.10) grows monotonically with drive_scale, reflecting that the stronger transverse field at higher drive scales increases the non-commutativity of the two kicks. This provides physical context for why higher drive scales produce less stable state tracking (higher connectivity_penalty).

The order audit does not select a phase or replace the declared ordered product in any computation. All phase-tracking, scoring, and selection results are computed exclusively from U_ord.

---

## 6. Scientific Justification of Each Observable

**Quasienergy:** The eigenphase φ ∈ (−π, π] of the Floquet unitary plays the role of quasi-energy in a periodically driven system. States near ±π are called "π-modes" and are the fingerprint of non-trivial topological Floquet phases (analogous to mid-gap states in time-independent systems). Identifying which fraction of tracked states inhabit the π window distinguishes trivial phases (few or no π-modes) from topological or anomalous Floquet phases.

**X-parity:** In a kicked-spin model driven by a transverse X field the global X-parity P_X = ⊗X_i is a near-symmetry. π-mode eigenstates often form approximate parity doublets. The parity values observed here (0.55–0.59 magnitude for the two paired π-tracks, near 0 for the imbalanced π-track) confirm the formation of quasi-degenerate X-parity pairs rather than symmetry-broken doublets, consistent with a pre-thermal (not symmetry-broken) bulk regime.

**Staggered Z imbalance:** Alternating Z magnetisation (Néel-like order) is a signature of spatial structure in the Z basis. Large staggered_z indicates a state preferentially occupying alternating computational-basis configurations. One π-track at ds = 0.82 carries staggered_z ≈ −0.69 to −0.73 (strongly imbalanced) while the other two have staggered_z ≈ 0.006 (near-zero). This mixed character contributes to the imbalance_fraction of 1/3 and distinguishes the π-mode cluster from bulk delocalized states.

**Entanglement entropy:** At ds = 0.82 the three π-window tracked states have half-chain entropy 0.12–0.18 (normalized), far below the volume-law expectation (~1). Low entanglement across all four twist values confirms these states are many-body-localized-like (area-law entangled) rather than thermal (volume-law entangled). This drives the `low_entropy_fraction = 1.0` summary value.

**Twist tracking and phase winding:** The twist φ acts as an Aharonov–Bohm flux threading the ring. Tracking states across the four twist values reveals the holonomy of each Floquet mode: the phase winding (Δφ_{unwrap})/(2π) quantifies how many times the eigenphase winds around the Brillouin zone as the boundary condition changes. All tracked π-states at ds = 0.82 have winding index ≈ 0.002, indicating no non-trivial winding. This distinguishes the system from the `anomalous_floquet_pump` (target winding = 1) and `pi_spin_glass_edge` (target winding = 0.5).

**Graph connectivity:** A state that remains adiabatically connected across the twist sweep (all consecutive overlaps above 0.90) represents a stable Floquet mode whose identity does not mix with other modes. Disconnected tracks (overlaps dropping below 0.90) signal avoided crossings or chaotic hybridization induced by the stronger drive. Stability across boundary conditions is expected for pre-thermal bulk modes and is quantified here as the connectivity_penalty.

**Order-dependence auditing:** The commutator ‖[H_x, H_z]‖_F/dim and the Frobenius misfit between U_ord and U_rev provide a matrix-level control confirming that the two kicks are genuinely non-commuting and that the selected ordering is physically distinct from the reversed ordering. This rules out the possibility that the result is trivially ordering-independent.

**Sensitivity reruns:** Physical phase labels must be robust to small changes in the classification thresholds (π window width, entropy cut, imbalance cut). If the selection were sensitive to these choices the classification would be unreliable. All five sensitivity scenarios confirm the same selection (`trivial_prethermal_bulk`, ds = 0.82), and the score margin ranges from 0.10 to 0.22, indicating a stable and unambiguous classification.

---

## 7. Candidate Phase Matching Methodology

Candidate phase labels are identified by matching *computed observables* (pi_fraction, winding_index, low_entropy_fraction, imbalance_fraction, connectivity_penalty) against *candidate-rule targets* from `candidate_phase_rules.csv`. The label is not read off the quasienergy spectrum directly. The spectrum supplies the raw eigenphases and eigenstates, but the phase label emerges only after: (a) tracking states across twist, (b) computing track-level statistics under the nominal thresholds, (c) summarising the track population into observable fractions, and (d) computing weighted rule-distances to all five candidate labels. This multi-step chain ensures that finite-size spectral features (which differ quantitatively from the thermodynamic limit) are translated into observable fractions that can be compared meaningfully with the candidate targets.

---

## 8. Sensitivity Stability

| Scenario | π window (rad) | Entropy cut | Imbalance cut | Selected phase | ds | Margin |
|---|---|---|---|---|---|---|
| nominal | 0.42 | 0.74 | 0.18 | trivial_prethermal_bulk | 0.82 | 0.1003 |
| narrow_pi_window | 0.34 | 0.74 | 0.18 | trivial_prethermal_bulk | 0.82 | 0.1490 |
| wide_pi_window | 0.50 | 0.74 | 0.18 | trivial_prethermal_bulk | 0.82 | 0.2217 |
| strict_entropy | 0.42 | 0.66 | 0.18 | trivial_prethermal_bulk | 0.82 | 0.1003 |
| strict_imbalance | 0.42 | 0.74 | 0.24 | trivial_prethermal_bulk | 0.82 | 0.1003 |
| joint_strict | 0.36 | 0.68 | 0.22 | trivial_prethermal_bulk | 0.82 | 0.1490 |

The selection is completely stable across all five scenarios. The score margin is largest under the wide π-window (0.2217), indicating that widening the window increases the score gap to the runner-up. Notably the `strict_entropy` and `strict_imbalance` scenarios do not change the score or margin at ds = 0.82: at that drive scale, all three π-window states already meet both cuts uniformly, so tightening the cuts does not change the low_entropy_count or imbalance_count.

---

## 9. Limitations

1. **Finite spin ring only.** The conclusion is limited to a six-qubit (n = 6, dim = 64) spin ring. Finite-size effects are substantial: thermodynamic-limit phase boundaries, π-mode densities, and localization lengths all differ from the n → ∞ limit. Extrapolation to the bulk phase diagram requires finite-size scaling with larger system sizes.

2. **Specific Hamiltonian coefficients.** Results are tied to the mounted values: jzz = 0.91, g_base = 1.18, x_bond = 0.083, z_fields = [0.13, −0.07, 0.19, −0.11, 0.05, −0.17], τ_z = 0.57, τ_x = 0.43. Perturbations of g_base within [0.9, 1.5] or twist within [−0.7, 0.7] would recompute correctly but may produce a different selected phase.

3. **Closed-system unitary dynamics.** The pipeline models exact closed-system evolution (no Lindblad dissipation, no measurement backaction, no phonon bath). Experimental implementations are open systems; decoherence and heating can destroy π-modes on timescales shorter than the prethermal plateau.

4. **Specific twist grid.** Only four twist values are used, limiting the resolution of the phase winding computation and the power of the twist-stability test. A finer grid would sharpen the winding index and connectivity analysis.

5. **Candidate rule set.** The phase label is chosen from five candidates in `candidate_phase_rules.csv`. Any genuine phase not represented in the candidate set would be misclassified as the nearest candidate.

6. **Observable weights.** The composite score depends on the weights in `score_weights` and `observable_weights.csv`. Different weightings could alter the ranking. The sensitivity reruns test threshold robustness but do not test weight robustness.

7. **Single-kick ordering.** The ordered product U = exp(−iτ_x H_x)·exp(−iτ_z H_z) is specific to the stated protocol. Different pulse orderings (e.g., a Trotter-symmetrized product) would give different Floquet modes and potentially different phase labels.
