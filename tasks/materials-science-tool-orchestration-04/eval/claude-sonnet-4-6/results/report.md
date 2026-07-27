# Symmetry-Persistent Transition Route — Analysis Report

## 1. Protocol Parameters
- Source phase: `alpha`  |  Target phase: `eta`
- Symprec grid (Å): [0.0001, 0.0005, 0.002, 0.01]
- Minimum persistence: 3
- Angle tolerance: -1.0°  (−1 = default)
- Edge limits: {"volume_log_strain_max": 0.09, "metric_misfit_max": 0.13, "site_rms_fractional_max": 0.08, "energy_uphill_max_meV_atom": 8.0}
- Edge cost coefficients: {"energy_uphill": 1.0, "volume_log_strain": 45.0, "metric_misfit": 35.0, "site_rms_fractional": 25.0}
- Maximum edges per path: 6
- Rounding precision: 10 decimals

## 2. Symmetry Profiles

| Phase | Energy (meV/atom) | SG # | Symbol | Ops | sel. symprec (Å) |
|-------|-------------------|------|--------|-----|-----------------|
| alpha | 0.0 | 221 | Pm-3m | 48 | 0.0001 |
| beta | 7.0 | 123 | P4/mmm | 16 | 0.0001 |
| gamma | 11.0 | 47 | Pmmm | 8 | 0.0001 |
| delta | 14.0 | 10 | P2/m | 4 | 0.0001 |
| epsilon | 16.0 | 2 | P-1 | 2 | 0.0001 |
| eta | 18.0 | 2 | P-1 | 2 | 0.0001 |
| kappa | 5.0 | 123 | P4/mmm | 16 | 0.0001 |
| lambda | 9.0 | 1 | P1 | 1 | 0.0001 |

## 3. Endpoint Symmetry Relation
- Source `alpha`: SG 221 (Pm-3m), 48 operations
- Target `eta`: SG 2 (P-1), 2 operations
- Operation index (integer quotient): 24

## 4. Edge Admissibility
- Total ordered non-self pairs evaluated: 56
- Admissible edges: 11

Admissible edges (base scenario):

  alpha → beta  |  cost=13.020950  vls=0.05827  mm=0.09711  rms=0.00000  uphill=7.00
  beta → gamma  |  cost=6.166446  vls=0.00051  mm=0.06125  rms=0.00000  uphill=4.00
  beta → delta  |  cost=9.875319  vls=0.00121  mm=0.08059  rms=0.00000  uphill=7.00
  gamma → delta  |  cost=4.900787  vls=0.00071  mm=0.05340  rms=0.00000  uphill=3.00
  gamma → epsilon  |  cost=7.065969  vls=0.00034  mm=0.05859  rms=0.00000  uphill=5.00
  gamma → eta  |  cost=10.799751  vls=0.01206  mm=0.09306  rms=0.00000  uphill=7.00
  delta → epsilon  |  cost=2.858514  vls=0.00036  mm=0.02406  rms=0.00000  uphill=2.00
  delta → eta  |  cost=6.738972  vls=0.01277  mm=0.06184  rms=0.00000  uphill=4.00
  epsilon → eta  |  cost=4.728659  vls=0.01240  mm=0.06202  rms=0.00000  uphill=2.00
  eta → epsilon  |  cost=2.728659  vls=0.01240  mm=0.06202  rms=0.00000  uphill=0.00
  eta → lambda  |  cost=7.502589  vls=0.05375  mm=0.12997  rms=0.02140  uphill=0.00

## 5. Recommended Route
**Route**: alpha → beta → delta → eta
**Edge costs**: [13.02095, 9.875319, 6.738972]
**Bottleneck edge**: alpha → beta  (cost = 13.02095003)
**Total cost**: 29.63524078
**Number of edges**: 3

### Route justification
The recommended route is the lexicographically first path under the
ranking criterion (max_edge_cost, total_cost, n_edges, node_id_sequence).
All other admissible source-to-target paths have equal or larger bottleneck
or equal bottleneck with larger total cost.

## 6. Robustness Scenarios

- **energy_stress**: route ['alpha', 'gamma', 'delta', 'eta'], bottleneck 12.6078172699, total 29.2475768718
- **geometry_stress**: route ['alpha', 'kappa', 'beta', 'delta', 'eta'], bottleneck 10.5350873618, total 29.6354669907
- **step_limited**: route ['alpha', 'beta', 'delta', 'eta'], bottleneck 16.4028221679, total 37.6968808414

## 7. Robust Recommendation
**Robust route**: alpha → beta → delta → eta
- Worst scenario: **step_limited**
- Worst bottleneck cost: 16.40282217
- Sum of scenario total costs: 96.96736240

## 8. Methodology

1. **Symmetry profiling**: `spglib.get_symmetry_dataset` at each
   tolerance.  Persistent = count ≥ min_persistence.  Selection: greatest
   count; tie → larger SG number.  Primitive cell via
   `standardize_cell(to_primitive=True, no_idealize=False)` at the
   smallest producing tolerance.

2. **Orientation search**: All 24 proper signed-permutation matrices (det=+1)
   searched exhaustively.  For each P the child's normalised metric is
   `P @ G_child_norm @ P.T` and child fractional coords become `f @ P.T mod 1`.
   Species-constrained assignment via `scipy.optimize.linear_sum_assignment`.
   Selection: lexicographic minimum of (metric_misfit, site_rms).

3. **Edge admissibility**: sym-ops divisibility, volume log-strain, metric
   Frobenius misfit, fractional-site RMS, energy uphill — all within limits.

4. **Path ranking**: `nx.all_simple_paths` up to max_edges;
   sorted by (max_cost, total_cost, n_edges, path_ids).

5. **Robustness**: per-scenario full recomputation; common path set by
   intersection; ranked by (max_scenario_bottleneck, sum_totals, n_edges, ids).

## 9. Limitations

- Site RMS is in fractional coordinates; Cartesian distances would require
  metric-tensor-weighted norms.
- No origin-shift optimisation: fractional-site comparison uses `mod 1`
  without searching lattice-translation offsets.
- Primitive cells may differ from conventional cells for centred lattices;
  all quantities are evaluated on the primitive cell.
