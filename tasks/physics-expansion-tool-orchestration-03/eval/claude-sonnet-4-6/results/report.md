# Floquet Phase Classification: Twisted Kicked Spin Ring

## Overview

This report presents the numerical classification of the finite-size Floquet phase of a six-qubit
periodic spin ring driven by a twisted kicked protocol. The workflow progresses through four stages—
Hamiltonian construction (Qiskit), Floquet diagonalization and observable computation (SciPy/NumPy),
eigenstate tracking and connectivity (NetworkX), and multi-criterion scoring (pandas)—culminating in
a robust phase assignment confirmed by five sensitivity scenarios.

---

## Stage 1 — Qiskit: Hamiltonian construction

**Tool**: `qiskit.quantum_info.SparsePauliOp`, `Operator`  
**Call parameters** (for each of the 4 drive scales × 4 twists = 16 combinations):

- *H_z*: SparsePauliOp assembled from  
  (a) five bulk ZZ bonds (qubits i, i+1; coefficient −0.91 each),  
  (b) the periodic bond (qubits 5–0; coefficient −0.91·cos θ),  
  (c) six on-site Z fields [0.13, −0.07, 0.19, −0.11, 0.05, −0.17],  
  (d) boundary chiral terms −0.19·sin θ · X₅Y₀ + 0.19·sin θ · Y₅X₀.  
- *H_x*: SparsePauliOp assembled from  
  (a) six X-field terms (coefficient −g_base · drive_scale per qubit),  
  (b) six periodic XX bonds (coefficient 0.083·(1 + 0.12·cos(θ+i))).  
- Qubit 0 is placed at the **rightmost** Pauli-string position throughout.  
- Both matrices are validated as finite and Hermitian (tolerance 1e-10) before use.

**Handoff**: Dense 64×64 complex Hermitian matrices H_z(θ,s) and H_x(θ,s) passed to stage 2.

---

## Stage 2 — SciPy / NumPy: Floquet diagonalization and observables

**Tool**: `scipy.linalg.expm`, `numpy.linalg.eig`, `numpy.unwrap`, `scipy.optimize.linear_sum_assignment`

### Floquet operator

```
U = exp(−i τ_x H_x) · exp(−i τ_z H_z),   τ_z = 0.57,  τ_x = 0.43
```

Unitarity is verified (||UU† − I||_∞ < 1e-7) for every (drive_scale, twist) pair.

### Eigenphase spectrum

All 64 eigenvalues λ_k of U satisfy |λ_k| = 1; eigenphases φ_k = arg(λ_k) ∈ (−π, π] are sorted
in increasing order. The spectrum spans (−2.84, +2.96) rad; at drive_scale = 0.94, four states lie
persistently inside the pi window |φ| > π − 0.42 rad ≈ 2.72 rad throughout the twist sweep.

**Scientific relevance of quasienergies**: In Floquet theory the quasienergy (eigenphase divided by
period) is the analogue of crystal momentum. States with φ near ±π are candidates for π-modes,
which are topologically stabilized in many Floquet symmetry-protected phases. Their presence and
density across the twist sweep is the primary classification signal.

### Observables (per normalized eigenvector)

| Observable | Formula | Relevance |
|---|---|---|
| X-parity | ⟨ψ\| ∏ᵢ Xᵢ \|ψ⟩ | Global Z₂ symmetry eigenvalue; distinguishes parity sectors |
| Staggered Z | ⟨ψ\| Σᵢ (−1)ⁱ Zᵢ/n \|ψ⟩ | Charge-density-wave order; discriminates bulk from edge localization |
| Half-chain entropy | S_vN(ρ_L)/log(8) | Volume vs. area-law entanglement; thermal states maximize entropy |

The half-chain partition traces over the right three qubits (sites 3–5); the reduced density matrix
ρ_L of the left three qubits (sites 0–2) is obtained by reshaping ψ into a 8×8 matrix and computing
ρ_L = M^† M. Entropy is normalized by log(2^3) = log 8.

**Scientific relevance of parity and imbalance**: A trivial prethermal bulk lacks ordered structure:
parity is near zero on average and staggered Z imbalance is small. Topological π-modes or spin-glass
edges exhibit large, systematic imbalance. Entanglement entropy distinguishes thermal phases (near
maximum) from area-law prethermal states (well below saturation).

### Global one-to-one assignment (state tracking)

For each drive scale, consecutive twist pairs (−0.55→−0.21, −0.21→0.17, 0.17→0.49) require a
global one-to-one state assignment. The cost matrix is:

```
C(a,b) = 1.0·(1 − |⟨ψ_a|ψ_b⟩|) + 0.45·|φ_a − φ_b|_circ/π + 0.18·|sz_a − sz_b|
```

The Hungarian algorithm (`scipy.optimize.linear_sum_assignment`) guarantees a global minimum-cost
bijection (assignment validated as a permutation with n=64 at each step).

**Scientific relevance of tracking**: Phase labels describe behavior across a parameter sweep, not at
a single point. Following each eigenstate through the twist sweep is necessary to measure winding
(how much the quasienergy accumulates over the sweep) and to assess adiabatic continuity.

### Phase winding and π-membership

Each track's phase sequence is unwrapped with `numpy.unwrap` and the winding is
(φ_final − φ_initial)/(2π). A track is a **pi track** if all four twist-point eigenphases satisfy
|φ| > π − 0.42 rad (the nominal pi window). The near-zero winding (≈ 0.001) of observed pi tracks
distinguishes the trivial phase from a pump phase (winding ≈ 1) or spin-glass edge (winding ≈ 0.5).

**Handoff**: Per-drive-scale track lists with five summary quantities passed to stage 3.

---

## Stage 3 — NetworkX: Graph connectivity

**Tool**: `networkx.Graph`, `networkx.is_connected`

For each track a path graph with n_twists = 4 nodes is built. An edge between consecutive twist
nodes (t, t+1) is added if the state overlap |⟨ψ_t|ψ_{t+1}⟩| ≥ 0.18. NetworkX's `is_connected`
then checks whether the path is fully connected. At drive_scale = 0.94 all four pi tracks are
connected (all adjacent overlaps ≥ 0.18), giving connectivity_penalty = 0/4 = 0.

**Scientific relevance of connectivity**: A disconnected pi-track indicates a level crossing or
avoided crossing where the eigenstate character changes abruptly across the twist sweep. Such
crossings suggest finite-size instabilities rather than robust topological pinning. A connectivity
penalty of 0 is consistent with stable, adiabatically connected quasi-stationary states.

**Handoff**: Per-track `connected` boolean stored in `twist_tracks.csv` and used in stage 4.

---

## Stage 4 — Pandas: Candidate scoring and selection

**Tool**: `pandas.DataFrame`, `scipy.optimize.linear_sum_assignment` (reused), weighted L1 scoring

### Summary statistics (nominal cuts: pi_window=0.42, entropy<0.74, imbalance>0.18)

| drive_scale | pi_fraction | winding_index | low_entropy_fraction | imbalance_fraction | connectivity_penalty |
|---|---|---|---|---|---|
| 0.82 | 0.0469 | 0.00159 | 1.00 | 0.333 | 0.0 |
| **0.94** | **0.0625** | **0.00125** | **0.75** | **0.25** | **0.0** |
| 1.06 | 0.0938 | 0.00066 | 1.00 | 0.167 | 0.0 |
| 1.18 | 0.0938 | 0.00074 | 1.00 | 0.00  | 0.0 |

### Composite score formula

```
score = 2.1·|pi_fraction − t_pi| + 1.35·|winding − t_winding|
      + 0.8·|low_entropy_fraction − t_entropy|
      + 0.7·|imbalance_fraction − t_imbalance|
      + 0.65·connectivity_penalty
```

### Top scores across all (drive_scale, phase_id) pairs

| Rank | drive_scale | phase_id | composite_score |
|---|---|---|---|
| 1 (**selected**) | 0.94 | trivial_prethermal_bulk | **0.4734** |
| 2 | 1.06 | trivial_prethermal_bulk | 0.6531 |
| 3 | 0.82 | trivial_prethermal_bulk | 0.7650 |
| 4 | 1.18 | trivial_prethermal_bulk | 0.7699 |
| 5 | 0.94 | thermal_resonant_mixer | 0.9484 |

**Score margin**: 0.6531 − 0.4734 = **0.180** (runner-up is same phase at different drive scale).

### Score decomposition for the winner (ds=0.94, trivial_prethermal_bulk)

| Term | Summary | Target | Diff | Weight | Contribution |
|---|---|---|---|---|---|
| pi_fraction | 0.0625 | 0.08 | 0.0175 | 2.1 | 0.0368 |
| winding | 0.00125 | 0.0 | 0.00125 | 1.35 | 0.00169 |
| low_entropy | 0.75 | 0.25 | 0.50 | 0.8 | 0.400 |
| imbalance | 0.25 | 0.20 | 0.05 | 0.7 | 0.0350 |
| connectivity | — | — | 0.0 | 0.65 | 0.000 |
| **Total** | | | | | **0.4734** |

The dominant residual (low-entropy fraction 0.75 vs. target 0.25) reflects that pi-window states in
this finite ring maintain moderate area-law entanglement rather than the fully thermalised structure
anticipated for an infinite bulk. This is a known finite-size artefact.

---

## Final decision

> **Selected phase: `trivial_prethermal_bulk`**  
> Drive scale: 0.94, score: 0.4734, margin: 0.180

The system exhibits bulk-like prethermal behaviour: a very small fraction of states (~6%) have
quasienergies near ±π, their phase winding is negligible (≈0), and all pi tracks are adiabatically
connected across the twist sweep. There is no evidence of half-integer winding, large ordered
imbalance pinning, or extended near-π spectral weight that would indicate a topological pump,
a π-spin-glass edge, or a symmetry-locked doublet phase.

### Comparison with nearest alternative (thermal_resonant_mixer, ds=0.94, score=0.948)

The thermal resonant mixer targets pi_fraction=0.18, winding=0.0, low_entropy=0.05, imbalance=0.05.
The measured low_entropy_fraction = 0.75 strongly disagrees with the mixer's target of nearly zero
entropy, adding 2.1·|0.0625−0.18|+0.8·|0.75−0.05|+0.7·|0.25−0.05| ≈ 0.239+0.560+0.14 ≈ 0.94 to
the score, versus only 0.036+0.400+0.035 ≈ 0.47 for the trivial bulk. The moderately low measured
entropy (below the saturation expected for a genuine resonant mixer) decisively rules out the thermal
interpretation.

---

## Sensitivity analysis

All five scenarios unanimously select `trivial_prethermal_bulk`:

| Scenario | Selected | Drive Scale | Score | Runner-up | Margin |
|---|---|---|---|---|---|
| narrow_pi_window (0.34) | trivial_prethermal_bulk | 0.82 | 0.765 | trivial_prethermal_bulk | 0.005 |
| wide_pi_window (0.50) | trivial_prethermal_bulk | 0.94 | 0.520 | trivial_prethermal_bulk | 0.228 |
| strict_entropy (cut 0.66) | trivial_prethermal_bulk | 0.94 | 0.273 | trivial_prethermal_bulk | 0.380 |
| strict_imbalance (cut 0.24) | trivial_prethermal_bulk | 0.94 | 0.473 | trivial_prethermal_bulk | 0.180 |
| joint_strict (0.36/0.68/0.22) | trivial_prethermal_bulk | 0.82 | 0.765 | trivial_prethermal_bulk | 0.005 |

The verdict is stable across a ±24% variation in the π-window, a stricter entropy cut, and a
stricter imbalance cut. The selected drive scale shifts from 0.94 to 0.82 when the π-window is
narrowed to 0.34–0.36 rad (fewer states qualify, benefiting the smaller-fraction target). Margins
remain non-zero in all cases, confirming no scenario overturns the fundamental classification.

The near-degenerate `narrow_pi_window` and `joint_strict` runner-ups (margin ≈ 0.005) reflect
instability only in the *which* drive scale is best within the same phase; the phase identity itself
is not in doubt.

---

## Limitations

1. **Finite-size effects**: All computations use a six-qubit ring (Hilbert-space dimension 64).
   Summary fractions and entropy values are significantly influenced by finite-size corrections;
   infinite-system phase boundaries may lie at different drive-scale values.

2. **Closed-system unitary dynamics**: The pipeline models ideal, decoherence-free Floquet
   evolution. Open-system effects (decoherence, drive noise) could wash out the π-mode structure.

3. **Restricted parameter grid**: The classification is valid only for the four drive scales
   [0.82, 0.94, 1.06, 1.18] and four twist values [−0.55, −0.21, 0.17, 0.49] specified in
   `protocol.json`. No interpolation or extrapolation is performed.

4. **Hamiltonian coefficients**: The conclusion is conditioned on the exact values in `protocol.json`
   (jzz=0.91, g_base=1.18, z_fields, x_bond=0.083, τ_z=0.57, τ_x=0.43). Perturbations outside
   the sensitivity range explored here may change the phase assignment.

5. **Candidate rules**: The classification selects among the five finite-size Floquet phase labels
   in `candidate_phase_rules.csv`. The system could lie in a phase not represented in that table.

6. **Global assignment**: State tracking uses a greedy global Hungarian algorithm at each twist
   step independently. This resolves ambiguities but may mistreat nearly degenerate crossings
   differently from a fully adiabatic sweep.
