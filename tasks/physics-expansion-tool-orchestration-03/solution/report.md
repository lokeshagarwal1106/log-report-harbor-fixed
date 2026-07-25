# Quantum Floquet phase report

The workflow analyzed a kicked six-qubit spin ring as a finite-size quantum Floquet spectroscopy problem. Qiskit SparsePauliOp objects encoded the noncommuting Pauli Hamiltonian terms for each twist and drive scale. SciPy exponentiated the two Hamiltonian pieces, diagonalized the unitary Floquet operator, and solved the one-to-one state tracking assignments. NetworkX then checked whether tracked near-pi states remained connected across the twist sweep. CSV tables record the handoffs between these stages.

The selected phase is `trivial_prethermal_bulk` at drive scale 0.94. Its composite score is 0.6734705288; the nearest alternative is `trivial_prethermal_bulk` at drive scale 1.06, giving a runner-up minus selected margin of 0.0306347307. The selected pi-window track fraction is 0.0625, and the selected winding index is 0.0012744658.

The state-spectrum table supplies quasienergies, global X-parity expectation, staggered Z imbalance, and half-chain entropy. The track table uses overlap-based assignments to connect eigenstates across twists and records phase winding and localization-style counts. The candidate-score table compares those track summaries with each candidate finite-size Floquet phase rule. This makes the tools load-bearing: changing Pauli construction, diagonalization, assignment, or graph connectivity changes the final selected phase or the score margin.

The sensitivity audit reran the complete workflow under 5 changes to the pi-window, entropy, and imbalance cuts. The selected phase and drive scale remained stable in 4 of 5 scenarios. A small margin, a changed sensitivity winner, disconnected near-pi tracks, or too few near-pi tracks would limit confidence in the finite-size phase label.

The result is a finite-size numerical classification of the mounted model, not a thermodynamic proof. It assumes the supplied Hamiltonian coefficients, candidate phase rules, twist grid, and drive grid are the intended quantum protocol. It does not establish behavior for larger systems, open-system decoherence, arbitrary disorder, or continuous parameter regions outside the mounted inputs.
