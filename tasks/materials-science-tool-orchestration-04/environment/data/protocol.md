# Symmetry-persistent transition-route protocol

For each structure, evaluate the complete tolerance grid in `route_protocol.json` with
spglib's dataset operation. A space-group number is persistent when it occurs in at least
`minimum_persistence` grid entries. Select the persistent number with the greatest count;
break a count tie by the larger space-group number. Use the smallest grid tolerance that
produces the selected number to generate an idealized primitive standard cell.

For every ordered pair of selected primitive cells, search all proper signed permutation
matrices (determinant +1). For each orientation, compare determinant-normalized metric
tensors with the Frobenius norm and solve a species-constrained periodic fractional-site
assignment. Retain any proper orientation minimizing `(metric_misfit, site_rms)`;
symmetry-equivalent orientations tied on both scientific measures are equally valid.
With row-vector lattices and fractional coordinates, an orientation matrix `P` acts on the
child normalized metric as `P @ G_child @ P.T` and on each child fractional row vector as
`f_child @ P.T` before reduction modulo one and minimum-image assignment. Serialize `P`
itself, not its transpose, in row-major order.

An ordered edge is admissible only when the parent symmetry-operation count is at least the
child count and divisible by it, all three geometric limits pass, and the positive energy
increase does not exceed its limit. Edge cost is the weighted sum specified in the protocol;
negative energy differences contribute zero.

For an ordered parent-to-child pair, volume log strain is
`abs(log(abs(det(child_lattice)) / abs(det(parent_lattice))))`, evaluated on the selected
primitive lattices. This nonnegative value enters both its geometric limit and weighted cost.

Enumerate simple directed source-to-target paths containing no more than `maximum_edges`.
Rank them by `(largest_edge_cost, total_edge_cost, number_of_edges, node_id_sequence)`.
The first route is the recommendation. All comparisons use unrounded values; rounding is
only for serialized numerical output.

Apply every entry in `robustness_scenarios` as a partial override of candidate structure fields,
base edge limits, edge-cost coefficients, and path bound. Recompute the complete cell, symmetry,
primitive, correspondence, edge, and bounded-path chain independently for each scenario. A
robust candidate is a node sequence admissible in every scenario. Rank common
candidates by `(largest scenario bottleneck, sum of scenario total costs, number_of_edges,
node_id_sequence)`. Record the first scenario in lexical scenario-ID order that attains the
largest bottleneck.

The endpoint operation index is the integer quotient of the selected source phase's symmetry
operation count by the selected target phase's symmetry operation count. Record the selected
source and target space-group numbers alongside that quotient.
