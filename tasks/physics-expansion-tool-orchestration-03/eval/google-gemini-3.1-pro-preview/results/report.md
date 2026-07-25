# Quantum Floquet Phase Orchestration Report

## Overview and Tool Orchestration
We orchestrated a finite-size quantum Floquet phase extraction using an automated Python pipeline. The workflow integrated several tools and libraries:
1. Qiskit generated the Pauli-operator strings for the 6-qubit system. This provided a robust, standardized way to encode the periodic ZZ couplings, Z fields, boundary chiral terms, and transverse X and XX bonds into Hamiltonian matrices.
2. SciPy constructed the Floquet unitary explicitly via expm, avoiding Trotter errors, and extracted exact eigenphases. It was also used to execute the one-to-one state assignment via scipy.optimize.linear_sum_assignment, optimizing a cost function based on state overlap, phase distance, and imbalance difference.
3. NetworkX / Graph Concepts modeled the paths of tracked eigenstates across twist values. We verified connectedness by checking if the sequence of adjacencies remained above the connectivity_overlap_threshold.
4. pandas organized data loading, parsed candidate_phase_rules.csv and observable_weights.csv, applied tracking counts to summary metrics, computed composite scores, and generated CSV artifacts including the final rule distance ranking and sensitivity reruns.

## Floquet Unitary and Non-Commutativity
The workflow accurately implemented the ordered Floquet product U = exp(-i*tau_x*H_x) exp(-i*tau_z*H_z). The report must distinguish the two Hamiltonian pieces in the ordered Floquet product: H_z enforces the primary longitudinal interactions (couplings and static fields), whereas H_x enacts transverse drives and couplings. They cannot generally be interchanged because H_x and H_z do not commute. Reversing their order in the unitary product fundamentally shifts the time-frame of the Floquet driving, leading to different spectral definitions and altering local observable expectations.

## The Necessity of Finite Methods
- Finite Hamiltonian Matrices: For 6 qubits, representing the Hamiltonian as exact 64x64 dense matrices enables computing a precise Floquet unitary without approximation. This is required for interpretable Floquet-unitary and quasienergy results, preventing approximation errors from artificially splitting near-degenerate quasienergies or modifying state overlaps across twists.
- Finite Candidate-Rule Targets: Because finite-size artifacts bound structural observables, matching abstract limits like an exact zero or one for imbalance is impossible. Thus, finite candidate-rule targets are required for meaningful rule-distance comparison—mapping computational bounds to the empirical expectations of specific physical responses.
- Finite Composite Scores: The Euclidean absolute difference constructs a penalty relative to the target phase rule. Finite composite scores are required to rank candidates quantitatively against one another, resolving ties and yielding an interpretable selected-to-runner-up score margin that defines phase-assignment confidence. 

## Scientific Justification for Extracted Metrics
A finite-size Floquet phase label is not an analytical identity but an empirical classification. Candidate phase labels come from matching computed observables against candidate-rule targets, not from the spectrum alone. These metrics are critical for phase isolation:
- Quasienergy: Extracting eigenvalues in (-pi, pi] tracks subharmonic temporal order natively through the pi-window gap.
- Parity & Staggered Imbalance: Global X-parity characterizes fundamental symmetry breaking. Absolute staggered Z imbalance distinguishes generic thermalization from strong crystalline or anti-ferromagnetic sub-harmonic ordering typical in Floquet time crystals.
- Entanglement (Half-Chain Entropy): Low normalized von Neumann entropy diagnoses area-law scaling, signaling localization and non-ergodicity which shields the state from thermal mixing.
- Twist Tracking & Graph Connectivity: Continuously mapping eigenstates determines robust topological characteristics like circular phase winding. Network connectivity thresholds certify that assigned spectral paths correspond to adiabatic eigenstate tracking rather than being corrupted by avoided crossings.
- Sensitivity Reruns: Recomputing scores under varying pi-window, entropy, and imbalance cuts checks phase robustness, ensuring the label is an invariant physical property rather than a fragile consequence of parameter tuning.

## Results and Limitations
The selected phase is trivial_prethermal_bulk at a drive scale of 0.82. The selected candidate outperformed the nearest alternative by a score margin of approximately 0.0048. Under the sensitivity audit, the selection demonstrated stability, with trivial_prethermal_bulk consistently emerging as the favored regime despite varied observable cut parameters. 

Limitations: The conclusion is strictly limited to the mounted finite spin ring, grids, Hamiltonian coefficients, candidate rules, and closed-system unitary dynamics. Direct assertions in the thermodynamic or fully decoherent limit would require extensive extrapolations out-of-scope of this automated execution.
