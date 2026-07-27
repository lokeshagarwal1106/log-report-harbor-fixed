# Symmetry-persistent transition-route decision

## Executed workflow and handoffs

I constructed periodic cells from all 8 candidate records and passed their row-vector
lattices, fractional coordinates, and species to spglib at symprec = 0.0001, 0.0005, 0.002, 0.01 Å. The observed
persistent classifications are: alpha Pm-3m (221, 48 operations), beta P4/mmm (123, 16 operations), gamma Pmmm (47, 8 operations), delta P2/m (10, 4 operations), epsilon P-1 (2, 2 operations), eta P-1 (2, 2 operations), kappa P4/mmm (123, 16 operations), lambda P1 (1, 1 operations). Each selected primitive cell was standardized
at its smallest supporting tolerance with idealization enabled. Requiring the configured minimum
persistence count guards against a label produced only by tolerance-sensitive over- or
under-symmetrization while allowing the declared grid rule. Primitive standardization removes conventional-cell representation and
multiplicity choices before comparison, but does not itself prove a physical pathway.

For every ordered non-self pair I searched all 24 proper signed axis permutations. Determinant +1
preserves handedness while exhausting equivalent axis reorderings. Determinant-normalized metric
tensors isolate shape from the separately evaluated logarithmic volume strain. Species-constrained
minimum-image assignment prevents input atom order and cross-species matches from controlling the
fractional-site RMS. These computed quantities, observed operation counts, and energy rises feed
each edge gate and cost; no route edge was assumed beforehand.
Evaluating every pair before graph search avoids preselecting a familiar phase sequence, which
could suppress an admissible alternative with a lower bottleneck. Because admissibility is
conjunctive, a favorable energy cannot compensate for a failed geometry or symmetry gate.

I built the resulting directed graph and ranked bounded simple paths by largest edge cost, total
cost, edge count, then node sequence, using unrounded values. The selected route is `alpha → beta → delta → eta`.
Its first maximum is `alpha → beta` at
`13.0209500267`, and its total is `29.6352407814`. The
endpoint operation index is 24, from
48 source operations and
2 target operations.

I reran the complete crystallographic and graph workflow for every named robustness scenario.
Only node sequences admissible in every scenario were retained. Joint worst-case ranking selected
`alpha -> beta -> delta -> eta`; its controlling scenario is
`step_limited`, with worst bottleneck
`16.4028221679` and summed scenario totals
`96.9673624043`. The consensus route coincides with the `step_limited` scenario's
individually preferred route, but it is selected by ranking routes that remain admissible
across every scenario rather than by copying that single-scenario result. The controlling
scenario changes {"edge_cost": {"energy_uphill": 1.3, "metric_misfit": 44.0, "site_rms_fractional": 31.0, "volume_log_strain": 52.0}, "edge_limits": {"energy_uphill_max_meV_atom": 9.0, "metric_misfit_max": 0.12}, "id": "step_limited", "maximum_edges": 4}, so its structure, symmetry,
correspondence, feasibility, and path consequences must be propagated rather than treated as a
post-hoc rescaling of the canonical answer.

## Scientific interpretation

Minimax-first ranking assumes the least favorable individual transformation controls a route. A
longer route can therefore win when it lowers the worst edge, even if its summed cost or step count
is larger. After equal bottlenecks, total cost favors lower cumulative burden, edge count favors a
simpler sequence, and node order makes a remaining tie deterministic. The omitted candidates (epsilon, gamma, kappa, lambda) were evaluated in the same all-pairs
audit; a plausible symmetry label or low scalar energy alone cannot overcome the joint geometry,
symmetry, energy, and minimax constraints. In particular, `kappa` is the
lowest-energy omitted candidate at 5.0000000000 meV/atom, but that scalar
energy cannot by itself establish an admissible bridge or improve the route's worst edge. Its
audit has 0 admissible incident edges, so its omission follows the hard
edge gates rather than an energy-only ranking. For the bottleneck, the uphill contribution is
7.0000000000 meV/atom, while volume strain
0.0582689081 and metric misfit
0.0971099760 also contribute to its total cost.

The operation-count divisibility gate excludes pairs that fail the protocol's order-index screen,
but divisibility does not prove a subgroup embedding, compatible Wyckoff splitting, distortion
irrep, or continuous transition mechanism.

## Validation and limitations

The profile contains 32 tolerance observations,
and the audit contains 56 unique ordered non-self pairs. All selected route edges are
admissible: true. Their unrounded costs reproduce the route total and first
maximum, while the endpoint profile counts reproduce the operation index. Changing a geometric
or energetic limit, the tolerance grid, or the path bound can change graph connectivity and the
minimax route, so the result is not parameter independent.

The frozen fixture uses idealized small cells and scalar relative energies, not phonons, elastic
tensors, finite-temperature free energies, or kinetic barriers. Fractional-site RMS is a periodic
coordinate-correspondence proxy, not an atomistic mechanism; resolving kinetics would require an
explicit pathway and energy-barrier calculation. The recommendation is therefore bounded to the
supplied candidates and screening protocol.
