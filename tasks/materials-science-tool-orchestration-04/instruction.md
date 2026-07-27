# Symmetry-Persistent Solid-State Transition Route

## Objective

Determine the preferred symmetry-lowering route from the designated source phase to the
designated target phase in a frozen set of candidate crystal structures. The decision must
combine persistent symmetry identification, primitive-cell normalization, crystallographic
correspondence, and constrained graph optimization. A route is scientifically valid only when
all handoffs agree; final numbers without auditable intermediate evidence are insufficient.
The intended user is a materials-screening scientist triaging candidate pathways before detailed
subgroup, phonon, atomistic-path, or kinetic-barrier calculations.

## Environment and inputs

The workflow is offline. Python 3.11 provides ASE 3.26.0, spglib 2.6.0, SciPy 1.11.x,
NumPy 1.24.x, pandas 2.0.x, and NetworkX 3.5.
Each pipeline invocation must complete CPU-only within 180 seconds and 2 GB of memory.

All inputs are under `/home/agent/data/`:

- `structures.json` contains candidate phase IDs, energies in meV/atom, row-vector lattices in
  ångström, atomic numbers, and fractional positions. Atom ordering is not meaningful.
- `route_protocol.json` contains the source/target IDs, tolerance grid, persistence rule inputs,
  geometric and energetic edge limits, edge-cost coefficients, path-length bound, and output
  rounding precision, plus named robustness scenarios expressed as partial protocol overrides.
- `protocol.md` is the normative analysis procedure. It defines persistent-symmetry selection,
  primitive standardization, orientation and site correspondence, edge admissibility, and path
  ranking. Apply it to unrounded values.
- `source_url.txt` records the upstream spglib project provenance; it is not a live input and
  network access is unavailable.

The installed tools expose their normal public interfaces. In particular, ASE can construct
periodic `Atoms` objects, spglib accepts `(lattice, fractional_positions, atomic_numbers)` cells,
SciPy supplies `linear_sum_assignment`, and NetworkX supplies directed graph/path operations.

## Deliverables

Write exactly these required artifacts beneath `/home/agent/results/`:

1. `code/pipeline.py` — deterministic, rerunnable orchestration accepting
   `python pipeline.py <results_dir> [<data_dir>]`; the omitted data directory defaults to
   `/home/agent/data/`.
2. `intermediate/symmetry_profile.json` — a JSON array containing one object per input phase with its full tolerance
   profile and selected persistent space-group number, symbol, operation count, and selected
   tolerance. Each object must contain `id`, `energy`, `profile`, `spacegroup_number`, `symbol`,
   `operations`, and `selected_symprec`. Each `profile` row must contain `symprec`, `number`,
   `international`, and `operations`.
3. `intermediate/edge_audit.csv` — every ordered non-self phase pair with symmetry admissibility,
   volume log strain, normalized-metric misfit, species-constrained periodic site RMS, positive
   energy rise, cost, admissibility, and selected proper orientation. Its header must be exactly
   `parent,child,symmetry_ok,volume_log_strain,metric_misfit,site_rms_fractional,energy_uphill_meV_atom,cost,admissible,orientation`.
   Serialize `orientation` as the nine row-major signed-permutation entries separated by spaces.
4. `intermediate/scenario_route_audit.json` — an object keyed by every scenario ID. Each value
   has this exact nested shape (costs are JSON numbers and arrays are ordered):
   `{"recommended_route":["phase_id","phase_id"],"bottleneck_edge":["parent_id","child_id"],"bottleneck_cost":0.0,"total_route_cost":0.0}`.
5. `answer.json` — the compact decision record with exactly the top-level keys and value types
   shown below. Additional nested keys are allowed.
6. `report.md` — a scientific account of the executed tool sequence, parameter values, observed
   handoffs, route logic, rejected alternatives, validation, and limitations.

```json
{
  "recommended_route": ["phase_id", "phase_id"],
  "bottleneck_edge": ["parent_phase_id", "child_phase_id"],
  "bottleneck_cost": 0.0,
  "total_route_cost": 0.0,
  "endpoint_relation": {
    "source_spacegroup": 0,
    "target_spacegroup": 0,
    "operation_index": 0
  },
  "robust_recommendation": {
    "route": ["phase_id", "phase_id"],
    "worst_scenario": "scenario_id",
    "worst_bottleneck_cost": 0.0,
    "sum_scenario_total_costs": 0.0
  }
}
```

The route must start and end at the protocol-designated phases and contain at least one edge.
`bottleneck_edge` is the first route edge attaining the largest unrounded edge cost. Numerical
acceptance uses absolute tolerance `1e-8` for both costs; integer fields and IDs are exact.
Within `endpoint_relation`, `source_spacegroup` and `target_spacegroup` are the selected
persistent space-group numbers, while `operation_index` is the integer quotient of their
selected symmetry-operation counts (source count divided by target count).
The robust route must be admissible in every named scenario. Robust costs use the same absolute
tolerance, and `worst_scenario` follows the normative lexical-ID tie rule.

## Validation expectations

The submitted pipeline must recompute every artifact from a supplied data directory, reject an
empty structure list, reject a phase with no persistent symmetry, reject an absent source or
target, and reject a graph with no admissible source-to-target route. Intermediate rows must be
internally consistent with the decision and retain sufficient precision to reproduce it.
