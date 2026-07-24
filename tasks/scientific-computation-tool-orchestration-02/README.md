# Reviewer record

## Scientific framing

This task is a finite-element spectral computation, not general software engineering. It asks which vibration mode of an anisotropic perforated membrane is stable enough across an unstructured-mesh ladder for reduced-order modeling.

## Source and eligibility

The claimed source is the deal.II scientific-computing project recorded in `environment/data/source_url.txt`. The task is original benchmark construction inspired by its finite-element workflow patterns. All numerical inputs are local, compact, and reproducible offline.

## Reference orchestration

The reference workflow invokes Gmsh separately at three mesh sizes, transfers physical connectivity through meshio, assembles anisotropic P1 finite-element operators with scikit-fem, computes generalized eigenpairs with SciPy, samples modes on a common probe grid, performs two Hungarian assignments, fits a three-level convergence model, and applies a multi-criterion scientific selection.

Gmsh is load-bearing because changing its size override changes the convergence sequence. meshio is load-bearing because losing boundary lines removes the Robin contribution. scikit-fem is load-bearing because tensor assembly, consistent mass, and boundary integration determine every eigenpair. SciPy is load-bearing because sparse eigenanalysis, global assignments, and bounded nonlinear fits determine the selected track.

## Key parameters and failure modes

The full off-diagonal tensor entry must be retained. Boundary tag 21 covers outer and hole curves. Modes cannot be paired by raw index because near clusters reorder. Probe vectors use a common admissible grid so cross-mesh MAC is meaningful. A diagonal tensor shortcut, lumped mass, missing hole boundaries, greedy matching, unbounded fit, or hard-coded canonical answer changes independently checked evidence.

The deterministic checker reconstructs the reference outputs, reruns submitted code on canonical and protocol-perturbed inputs, and verifies all scientific handoffs. The judge assesses tool choice, consequential parameter reasoning, validation practice, and trajectory consistency. The grading split is 55 percent programmatic and 45 percent judge.

