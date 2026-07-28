# Physics Expansion Tool Orchestration 03

## Source identity

- Source project: Qiskit
- Source URL: https://github.com/Qiskit/qiskit
- Source type: open-source project
- License: Apache-2.0
- Domain: Physics Expansion
- Subdomain: Quantum Physics
- Task type: Tool Orchestration

## Construction notes

This task is a quantum-physics tool-orchestration problem. The agent must combine local scientific tools rather than solve a general software-engineering task. Qiskit supplies the local Pauli-operator surface, SciPy performs Floquet exponentiation, eigensystem computation, and assignment, NetworkX validates tracked-state connectivity, and pandas-compatible tables carry the handoffs.

The scientific decision is a finite-size Floquet phase label for a kicked spin ring. The mounted data define the Hamiltonian coefficients, drive grid, twist grid, candidate phase summaries, and sensitivity scenarios. The answer is not present in the inputs.

## Reviewer notes

The key orchestration burden is that no single stage gives the final answer. The Pauli construction fixes the Hamiltonian, the Floquet diagonalization fixes quasienergy and eigenvector observables, the assignment stage fixes twist tracks, graph connectivity changes candidate penalties, and sensitivity reruns check whether the phase label is stable under declared analysis changes.

The deterministic checker recomputes the scientific outputs and checks the submitted pipeline on the mounted inputs plus three protocol perturbation classes. The rubric focuses on tool handoffs, quantum interpretation, sensitivity reasoning, and stated limitations rather than repeating exact numeric comparisons.
