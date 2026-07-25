# Floquet Phase Classification

## Workflow

- Qiskit `SparsePauliOp.from_list(...).simplify().to_matrix()` built `H_z` and `H_x` for `n_qubits=6`, `tau_z=0.57`, `tau_x=0.43`, `jzz=0.91`, `g_base=1.18`, `x_bond=0.083`, drive scales `[0.82, 0.94, 1.06, 1.18]`, and twists `[-0.55, -0.21, 0.17, 0.49]` with qubit 0 at the rightmost Pauli-string position.
- SciPy `scipy.linalg.expm` formed the dense Floquet unitary `U = exp(-i tau_x H_x) exp(-i tau_z H_z)`, `scipy.linalg.schur(output="complex")` provided sorted quasienergies and orthonormal eigenvectors, and `scipy.optimize.linear_sum_assignment` solved each consecutive-twist global one-to-one tracking problem with the protocol assignment weights.
- NetworkX `nx.is_connected` evaluated a thresholded track graph with overlap threshold `0.18` for every tracked state across the twist sweep.
- pandas cross-joined drive-scale summaries with the candidate phase table, computed composite scores from the protocol score weights, and reran the full tracking-plus-scoring selection for each sensitivity scenario rather than copying the nominal result.

## Scientific Interpretation

- Quasienergy isolates near-`pi` Floquet structure, global X parity checks a nontrivial symmetry-resolved response, staggered Z imbalance tests finite-size sublattice order, and half-chain entropy distinguishes localized/ordered states from strongly mixed states in this closed-system unitary problem.
- Twist tracking is required because the phase label is defined by how finite-size eigenstates evolve through the boundary twist grid rather than by any single twist point. The winding diagnostic detects spectral flow, while the connectivity check suppresses labels supported only by broken or weak-overlap tracks.

## Decision

- Selected phase: `trivial_prethermal_bulk` at drive scale `1.06` with composite score `0.653099533967` and score margin `0.0203416314205`.
- Selected summary values: `pi_fraction=0.09375`, `winding_index=0.000660148617495`, `low_entropy_fraction=1`, `imbalance_fraction=0.166666666667`, `connectivity_penalty=0`.
- Nearest alternative: `trivial_prethermal_bulk` at drive scale `0.94` with composite score `0.673441165387`.

## Sensitivity

- Scenario `narrow_pi_window` (`pi_window_rad=0.34`, `entropy_cut=0.74`, `imbalance_cut=0.18`) selected `trivial_prethermal_bulk` at drive scale `0.82` with score `0.765046161372` and margin `0.00483053299566` against runner-up `trivial_prethermal_bulk`.
- Scenario `wide_pi_window` (`pi_window_rad=0.5`, `entropy_cut=0.74`, `imbalance_cut=0.18`) selected `trivial_prethermal_bulk` at drive scale `0.94` with score `0.703025467281` and margin `0.045049445206` against runner-up `trivial_prethermal_bulk`.
- Scenario `strict_entropy` (`pi_window_rad=0.42`, `entropy_cut=0.66`, `imbalance_cut=0.18`) selected `trivial_prethermal_bulk` at drive scale `1.06` with score `0.653099533967` and margin `0.0203416314205` against runner-up `trivial_prethermal_bulk`.
- Scenario `strict_imbalance` (`pi_window_rad=0.42`, `entropy_cut=0.74`, `imbalance_cut=0.24`) selected `trivial_prethermal_bulk` at drive scale `1.06` with score `0.653099533967` and margin `0.0203416314205` against runner-up `trivial_prethermal_bulk`.
- Scenario `joint_strict` (`pi_window_rad=0.36`, `entropy_cut=0.68`, `imbalance_cut=0.22`) selected `trivial_prethermal_bulk` at drive scale `0.94` with score `0.764732176898` and margin `0.000313984473815` against runner-up `trivial_prethermal_bulk`.

## Limitations

- This conclusion is limited to the mounted six-site spin ring, the supplied twist and drive grids, the specified Hamiltonian coefficients, the candidate-rule targets, and closed-system unitary dynamics without dissipation or larger-system extrapolation.
