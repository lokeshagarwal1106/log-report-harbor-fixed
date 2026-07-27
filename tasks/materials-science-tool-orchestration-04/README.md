# Task record: Robust crystallographic transition-route screening

- Domain: SCI-04 (Materials Science)
- Task type: tool_orchestration
- Created: 2026-07-22

## Source and provenance

| Field | Value |
| --- | --- |
| Title | spglib: a software library for crystal symmetry search |
| Authors | Atsushi Togo and Isao Tanaka |
| Identifier / URL | https://spglib.readthedocs.io/en/v2.6.0/ |
| Version used | 2.6.0 |
| License | BSD-3-Clause |
| Role | Defines the symmetry-dataset and primitive-standardization operations used by the workflow. |
| Unique insight | Symmetry classifications depend on an explicit tolerance, so the task evaluates persistence over a fixed grid rather than accepting one label. |
| Necessity | The symmetry profiles, operation counts, standardized primitive cells, and graph admissibility gates cannot be produced from the fixture alone. |

The URL is recorded in `environment/data/source_url.txt` for provenance. The task is self-contained at runtime and does not require live network access. The remaining APIs are pinned to ASE 3.26.0, SciPy 1.11.*, NumPy 1.24.*, and NetworkX 3.5. The structure fixture and screening protocol are expert-designed synthetic inputs, not copied experimental measurements.

## Reviewer notes

This task requires four load-bearing handoffs: ASE constructs periodic atomistic cells; spglib determines tolerance-dependent symmetry and standardized primitive representations; SciPy solves species-restricted periodic assignments over all proper signed axis permutations; NetworkX enumerates and ranks admissible directed routes. Omitting any stage changes either the edge set, the edge costs, or the selected path.

The deterministic grader checks the declared decision record, reconstructs route statistics from the full ordered-pair audit, verifies symmetry-profile and per-scenario route evidence, reruns the submitted pipeline, and applies energy, geometry, protocol, and robustness-scenario mutations. The named scenarios independently change structure fields, feasibility/cost parameters, and path bounds; their individual optima differ, so the robust result requires a common admissible path and cannot be copied from the canonical run. The prose rubric grades scientific interpretation and execution evidence without re-awarding exact numeric results.

Key protocol choices are deliberately fixed in the agent-visible inputs: the symmetry tolerance grid, primitive-cell standardization flags, 24 orientation-preserving signed permutations, minimum-image assignment convention, admissibility thresholds, edge-cost expression, path-length bound, and lexicographic minimax ranking. These conventions make the numerical answer determinate while leaving implementation organization unrestricted.

Validation expectations include safe failure on malformed results, deterministic repeat execution, full canonical credit, loss of the appropriate component for altered values, output-path independence, and successful behavior on all held-out fixtures. Common invalid shortcuts are trusting supplied phase names as symmetry labels, comparing raw conventional cells, matching sites by input order, allowing improper reflections, treating scalar energy as a standalone edge criterion, reweighting canonical edges without rerunning structure-dependent stages, or hard-coding any preferred route.
