# Symmetry-Persistent Solid-State Transition Route

## Executed Tool Sequence

1. Loaded `structures.json`, `route_protocol.json`, and the normative `protocol.md` from `/home/agent/data`. `source_url.txt` was treated as provenance metadata only and was not used as a live input.
2. Evaluated spglib symmetry datasets on the complete tolerance grid for every phase, selected the persistent space group by the specified count and number tie rules, and generated an idealized primitive standard cell at the smallest tolerance yielding the selected number.
3. Audited every ordered non-self phase pair by searching all 24 proper signed-permutation orientation matrices, minimizing `(metric_misfit, site_rms_fractional)` with deterministic lexical tie resolution when multiple orientations were scientifically tied.
4. Applied the geometric, energetic, and symmetry divisibility filters to construct the directed graph, enumerated bounded simple source-to-target paths, and ranked them by `(largest_edge_cost, total_edge_cost, number_of_edges, node_id_sequence)`.
5. Repeated the full symmetry, primitive, correspondence, edge, and path chain independently for each named robustness scenario, then intersected admissible route node sequences to obtain the robust recommendation.

## Parameters

- Source: `alpha`
- Target: `eta`
- Symmetry grid (A): `0.0001, 0.0005, 0.002, 0.01`
- Angle tolerance (deg): `-1.0`
- Minimum persistence: `3`
- Base edge limits: volume `0.09`, metric `0.13`, site `0.08`, uphill `8.0` meV/atom
- Base edge-cost weights: uphill `1.0`, volume `45.0`, metric `35.0`, site `25.0`
- Maximum edges: `6`

## Persistent Symmetry Selection

| Phase | Energy (meV/atom) | Space group | Symbol | Operations | Selected symprec |
| --- | ---: | ---: | --- | ---: | ---: |
| `alpha` | 0.0 | 221 | `Pm-3m` | 48 | 0.0001 |
| `beta` | 7.0 | 123 | `P4/mmm` | 16 | 0.0001 |
| `gamma` | 11.0 | 47 | `Pmmm` | 8 | 0.0001 |
| `delta` | 14.0 | 10 | `P2/m` | 4 | 0.0001 |
| `epsilon` | 16.0 | 2 | `P-1` | 2 | 0.0001 |
| `eta` | 18.0 | 2 | `P-1` | 2 | 0.0001 |
| `kappa` | 5.0 | 123 | `P4/mmm` | 16 | 0.0001 |
| `lambda` | 9.0 | 1 | `P1` | 1 | 0.0001 |

The selected source/target relation is `48/2 = 24`, with source space group `221` and target space group `2`.

## Base Recommendation

Recommended base route: `alpha -> beta -> delta -> eta`.

- Bottleneck edge: `alpha -> beta`
- Bottleneck cost: `13.0209500267`
- Total route cost: `29.6352407814`

| Edge | Cost | Volume log strain | Metric misfit | Site RMS | Uphill energy | Orientation |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `alpha -> beta` | 13.0209500267 | 0.0582689081 | 0.097109976 | 0.0 | 7.0 | `-1 0 0 0 -1 0 0 0 1` |
| `beta -> delta` | 9.8753185526 | 0.0012141758 | 0.0805908755 | 0.0 | 7.0 | `0 -1 0 -1 0 0 0 0 -1` |
| `delta -> eta` | 6.7389722021 | 0.0127654469 | 0.0618436312 | 0.0 | 4.0 | `-1 0 0 0 1 0 0 0 -1` |

All selected route handoffs satisfy the symmetry-operation divisibility rule. The bottleneck edge `alpha -> beta` dominates the base ranking, and every competing admissible alternative shares that same bottleneck before losing on total route cost or additional steps.

Rejected admissible alternatives considered in the base ranking:

| Route | Bottleneck cost | Total route cost | Edges |
| --- | ---: | ---: | ---: |
| `alpha -> beta -> gamma -> eta` | 13.0209500267 | 29.9871467091 | 3 |
| `alpha -> beta -> delta -> epsilon -> eta` | 13.0209500267 | 30.483441481 | 4 |
| `alpha -> beta -> gamma -> delta -> eta` | 13.0209500267 | 30.8271553029 | 4 |
| `alpha -> beta -> gamma -> epsilon -> eta` | 13.0209500267 | 30.9820236548 | 4 |
| `alpha -> beta -> gamma -> delta -> epsilon -> eta` | 13.0209500267 | 31.6753560025 | 5 |

## Scenario Robustness

| Scenario | Recommended route | Bottleneck edge | Bottleneck cost | Total route cost |
| --- | --- | --- | ---: | ---: |
| `energy_stress` | `alpha -> gamma -> delta -> eta` | `alpha -> gamma` | 12.6078172699 | 29.2475768718 |
| `geometry_stress` | `alpha -> kappa -> beta -> delta -> eta` | `alpha -> kappa` | 10.5350873618 | 29.6354669907 |
| `step_limited` | `alpha -> beta -> delta -> eta` | `alpha -> beta` | 16.4028221679 | 37.6968808414 |

Robust common route: `alpha -> beta -> delta -> eta` with worst scenario `step_limited` at bottleneck `16.4028221679` and summed scenario cost `96.9673624043`.

`energy_stress` prefers `alpha -> gamma -> delta -> eta`; `geometry_stress` prefers `alpha -> kappa -> beta -> delta -> eta`. The robust route is therefore the best node sequence that remains admissible in every named scenario.

## Validation And Limitations

- Validation: the pipeline rejects an empty structure list, duplicate phase IDs, absent source or target IDs, phases without a persistent space group, unknown override IDs, zero-volume primitive cells, and graphs with no admissible bounded source-to-target route.
- Internal consistency: `symmetry_profile.json` records the full tolerance profiles and selected primitive symmetry metadata; `edge_audit.csv` records every ordered phase pair with the exact orientation serialized as the selected row-major signed permutation; `scenario_route_audit.json` records the independently recomputed recommendation for every named scenario.
- Limitation: the protocol defines orientation search and species-constrained periodic assignment, but not an additional global origin-shift optimization. This implementation follows the written procedure directly by assigning reduced fractional coordinates under minimum-image periodic distances only.
- Limitation: bounded simple-path enumeration is exact for the supplied frozen candidate set and declared edge cap, but it is not intended as an unconstrained search strategy for arbitrarily large graphs.
