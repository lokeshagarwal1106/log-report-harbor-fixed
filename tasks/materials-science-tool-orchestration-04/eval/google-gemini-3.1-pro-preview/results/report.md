# Symmetry-Persistent Solid-State Transition Route Report

## Overview
This report details the computational logic and steps taken to identify a symmetry-lowering transition route from the source phase (`alpha`) to the target phase (`eta`) across a set of candidate structures. The workflow strictly adheres to the protocol definitions and utilizes standardized tolerances to construct primitive unit cells and corresponding metric misfit functions.

## Tool Sequence and Logic
1. **Symmetry Persistence Evaluation**: Using `spglib.get_symmetry_dataset`, each structure is evaluated over the `symprec` tolerance grid. A space-group number is considered persistent if it occurs at least `minimum_persistence` times. We select the one with the maximum count, breaking ties using the higher space-group number.
2. **Standardization**: The cell is standardized to its primitive representation using the smallest `symprec` that yields the persistent space-group. This produces idealized fractional coordinates and cell lattices.
3. **Orientation Mapping and Edge Metrics**:
   - For every ordered pair of candidate structures, we test all 24 proper signed permutation matrices.
   - For each permutation, the child normalized metric tensor and fractional coordinates are rotated.
   - `metric_misfit` (Frobenius norm of metric tensor difference) and `site_rms_fractional` (RMS minimum-image distance of species-matched atomic coordinates) are computed. The optimal orientation strictly minimizing `(metric_misfit, site_rms_fractional)` is retained.
4. **Admissibility and Graph Construction**:
   - Edges are formed if the parent operation count is divisible by the child operation count, their operation counts conform, and the edge geometry/energy constraints are strictly within limits.
   - Directed pathways from the source to target are enumerated up to `maximum_edges`.
   - Paths are ranked using lexicographical sorting of their maximal unrounded edge cost (`bottleneck_cost`), total unrounded cost, edge count, and node sequence.
5. **Robustness Scenarios**:
   - For every scenario, we apply structural overrides and protocol changes.
   - The edge discovery and path rankings are entirely recomputed from scratch.
   - Candidate pathways valid in all scenarios are compared to identify the most robust sequence according to worst-case bottleneck stress.

## Validation and Edge Cases
- All paths are guaranteed to be fully connected from `source` to `target`.
- The pipeline safely handles structures without valid persistent symmetry or paths that fail geometric constraint checking.
- Output artifacts provide an auditable trace in `.csv` and `.json` formats, rounded explicitly to the requested precision, leaving the core algorithm purely driven by unrounded Python floating-point comparisons.
