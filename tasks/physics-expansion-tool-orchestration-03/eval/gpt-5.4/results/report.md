# Twisted Kicked Spin-Ring Floquet Classification

## Workflow

- Qiskit 1.4.5 call: `SparsePauliOp.from_list(...)` on `6` qubits with qubit 0 at the rightmost Pauli-string position built the finite `H_z` and `H_x` matrices for each drive scale `[0.82, 0.94, 1.06, 1.18]` and twist grid `[-0.55, -0.21, 0.17, 0.49]`.
- `H_z` used periodic `ZZ` bonds with coefficient `-0.91`, the last `ZZ` bond multiplied by `cos(twist)`, on-site `Z` fields `[0.13, -0.07, 0.19, -0.11, 0.05, -0.17]`, and boundary chiral terms `-0.19 sin(twist) X_last Y_0 + 0.19 sin(twist) Y_last X_0`.
- `H_x` used the transverse field coefficient `-g_base * drive_scale = -1.18 * drive_scale` on every qubit and periodic nearest-neighbor `XX` bonds with coefficient `x_bond * (1 + 0.12 cos(twist + i)) = 0.083 * (1 + 0.12 cos(twist + i))`.
- SciPy 1.11.4 calls: `expm(-1j * tau_x * H_x)` and `expm(-1j * tau_z * H_z)` with `tau_x=0.43` and `tau_z=0.57` formed the declared Floquet product `U = exp(-i tau_x H_x) exp(-i tau_z H_z)`. `scipy.linalg.eig(U)` diagonalized the ordered unitary, sorted eigenphases on `(-pi, pi]`, and evaluated global `X` parity, staggered `Z` imbalance, and normalized half-chain entropy for every eigenvector.
- SciPy also built the ordering audit from the reversed product `exp(-i tau_z H_z) exp(-i tau_x H_x)`, the sorted-phase RMS circular mismatch, the normalized unitary Frobenius misfit, and the normalized Hamiltonian commutator norm.
- Consecutive twists were handed from diagonalization to `scipy.optimize.linear_sum_assignment(cost_matrix)` using assignment weights `{'overlap': 1.0, 'phase': 0.45, 'imbalance': 0.18}` for overlap, circular phase difference, and imbalance. This enforced a global one-to-one state map at each twist step.
- NetworkX 3.2.1 calls `Graph()` and `is_connected(...)` checked whether each tracked-state path remained connected when adjacent overlaps cleared the threshold `0.9`.
- pandas 2.2.2 read the candidate-rule and observable-weight tables, verified the complete observable schema, compared tracked observables against candidate targets, and wrote the sorted CSV artifacts.

## Scientific Interpretation

The selected finite-size Floquet phase label is `trivial_prethermal_bulk` at drive scale `0.82` with composite score `0.765046161372` and selected-to-runner-up margin `0.00483053299565`. Its matched summary values were pi-track fraction `0.046875`, winding index `0.00159283558426`, low-entropy fraction `1`, imbalance fraction `0.333333333333`, and connectivity penalty `0`.
The nearest runner-up row was `trivial_prethermal_bulk` at drive scale `1.18` with score `0.769876694368`. That runner-up kept the same phase label but at a different drive scale, so the nearest distinct phase label was `thermal_resonant_mixer` at drive scale `1.18` with score `0.977126694368`.
The selected rule targets were pi fraction `0.08`, winding `0`, low-entropy fraction `0.25`, and imbalance fraction `0.2`. The phase label therefore comes from rule matching across observables, not from the quasienergy spectrum alone.
Quasienergy proximity to `pi` isolates near-period-doubled Floquet structure, global `X` parity tracks symmetry character, staggered imbalance tracks broken-sublattice response, half-chain entanglement separates localized-like from mixed states, twist tracking exposes adiabatic continuity and winding, and graph connectivity penalizes nominal `pi` tracks that fragment under the sweep.
The two Hamiltonian pieces cannot generally be interchanged because `H_x` and `H_z` do not commute. For this dataset the order-audit table is therefore a matrix-level control on ordering dependence, not a second phase label and not a reversed-order replacement for the declared state-tracking unitary. The near-zero sorted-phase RMS values reflect the shared eigenvalue spectrum of `AB` and `BA` for invertible factors, while the Frobenius and commutator metrics show that the matrices themselves still differ materially. Across the grid the mean sorted-phase RMS mismatch was `8.45224967829e-16`, the maximum normalized unitary misfit was `1.22402432784`, and the maximum normalized commutator norm was `1.10238425836`.

## Sensitivity And Limits

All `5` sensitivity reruns recomputed tracking and scoring from the scenario cuts instead of copying the nominal answer. The selection was stable across the sensitivity grid; `5` of `5` scenarios kept the nominal phase id and drive scale.
Finite Hamiltonian matrices are required because exponentiation, unitary diagonalization, and quasienergy observables are only interpretable when the matrix entries are finite. Finite candidate-rule targets are required because the rule distance is an absolute numerical mismatch, and finite composite scores are required because ranking and the selected-to-runner-up margin otherwise become undefined.
This conclusion is limited to the mounted six-site ring, the supplied drive and twist grids, the listed Hamiltonian coefficients, the candidate-rule table, and closed-system unitary dynamics. Provenance for the local quantum-computing source project was recorded from `https://github.com/Qiskit/qiskit`.
