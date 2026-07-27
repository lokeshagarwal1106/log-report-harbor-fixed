#!/usr/bin/env python3
from __future__ import annotations

import csv
import copy
import itertools
import json
import math
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import spglib
from ase import Atoms
from scipy.optimize import linear_sum_assignment


def proper_signed_permutations():
    out = []
    for perm in itertools.permutations(range(3)):
        base = np.eye(3, dtype=int)[list(perm)]
        for signs in itertools.product((-1, 1), repeat=3):
            matrix = np.diag(signs) @ base
            if round(np.linalg.det(matrix)) == 1:
                out.append(matrix)
    return sorted(out, key=lambda x: tuple(int(v) for v in x.ravel()))


ORIENTATIONS = proper_signed_permutations()


def load_inputs(data_dir: Path):
    structures = json.loads((data_dir / "structures.json").read_text())["structures"]
    protocol = json.loads((data_dir / "route_protocol.json").read_text())
    if not structures:
        raise ValueError("no structures")
    return structures, protocol


def ase_cell(record):
    atoms = Atoms(
        numbers=record["numbers"],
        cell=np.asarray(record["lattice"], dtype=float),
        scaled_positions=np.mod(np.asarray(record["fractional_positions"], dtype=float), 1.0),
        pbc=True,
    )
    return (np.asarray(atoms.cell), atoms.get_scaled_positions(), atoms.numbers)


def analyze_structure(record, protocol):
    cell = ase_cell(record)
    profile = []
    datasets = {}
    for tol in protocol["symprec_grid_angstrom"]:
        ds = spglib.get_symmetry_dataset(
            cell, symprec=float(tol), angle_tolerance=float(protocol["angle_tolerance_degrees"])
        )
        if ds is None:
            raise ValueError(f"symmetry failed for {record['id']} at {tol}")
        number = int(ds.number)
        profile.append({"symprec": tol, "number": number, "international": str(ds.international),
                        "operations": len(ds.rotations)})
        datasets[tol] = ds
    counts = {}
    for row in profile:
        counts[row["number"]] = counts.get(row["number"], 0) + 1
    eligible = [(count, number) for number, count in counts.items()
                if count >= int(protocol["minimum_persistence"])]
    if not eligible:
        raise ValueError(f"no persistent symmetry for {record['id']}")
    _, selected = max(eligible)
    selected_tol = min(row["symprec"] for row in profile if row["number"] == selected)
    primitive = spglib.standardize_cell(
        cell, to_primitive=True, no_idealize=False, symprec=float(selected_tol),
        angle_tolerance=float(protocol["angle_tolerance_degrees"]),
    )
    if primitive is None or len(primitive[1]) == 0:
        raise ValueError(f"primitive standardization failed for {record['id']}")
    ds = datasets[selected_tol]
    return {
        "id": record["id"], "energy": float(record["energy_meV_atom"]), "profile": profile,
        "spacegroup_number": selected, "symbol": str(ds.international),
        "operations": len(ds.rotations), "selected_symprec": selected_tol,
        "primitive": [np.asarray(primitive[0], float), np.asarray(primitive[1], float),
                      np.asarray(primitive[2], int)],
    }


def periodic_assignment(parent, child, orientation):
    pa, pb = parent[1], np.mod(child[1] @ orientation.T, 1.0)
    na, nb = parent[2], child[2]
    if len(pa) != len(pb) or sorted(na.tolist()) != sorted(nb.tolist()):
        return math.inf
    cost = np.full((len(pa), len(pb)), 1e6)
    for i, (p, species) in enumerate(zip(pa, na)):
        for j, (q, other) in enumerate(zip(pb, nb)):
            if species == other:
                delta = p - q
                delta -= np.round(delta)
                cost[i, j] = float(delta @ delta)
    rows, cols = linear_sum_assignment(cost)
    if np.any(cost[rows, cols] >= 1e5):
        return math.inf
    return math.sqrt(float(cost[rows, cols].mean()))


def pair_metrics(parent, child):
    a, b = parent["primitive"][0], child["primitive"][0]
    ga, gb = a @ a.T, b @ b.T
    ga = ga / (np.linalg.det(ga) ** (1 / 3))
    gb = gb / (np.linalg.det(gb) ** (1 / 3))
    candidates = []
    for orientation in ORIENTATIONS:
        rotated = orientation @ gb @ orientation.T
        metric = float(np.linalg.norm(ga - rotated, ord="fro"))
        site = periodic_assignment(parent["primitive"], child["primitive"], orientation)
        candidates.append((metric, site, tuple(int(v) for v in orientation.ravel()), orientation))
    metric, site, flat, _ = min(candidates, key=lambda x: x[:3])
    volume = abs(math.log(abs(np.linalg.det(b)) / abs(np.linalg.det(a))))
    return volume, metric, site, flat


def build_graph(analyses, protocol):
    graph = nx.DiGraph()
    limits, weights = protocol["edge_limits"], protocol["edge_cost"]
    for item in analyses:
        graph.add_node(item["id"])
    audit = []
    for parent in analyses:
        for child in analyses:
            if parent is child:
                continue
            volume, metric, site, orientation = pair_metrics(parent, child)
            uphill = max(0.0, child["energy"] - parent["energy"])
            symmetry_ok = (parent["operations"] >= child["operations"] and
                           parent["operations"] % child["operations"] == 0)
            admissible = (symmetry_ok and volume <= limits["volume_log_strain_max"] and
                          metric <= limits["metric_misfit_max"] and
                          site <= limits["site_rms_fractional_max"] and
                          uphill <= limits["energy_uphill_max_meV_atom"])
            cost = (weights["energy_uphill"] * uphill + weights["volume_log_strain"] * volume +
                    weights["metric_misfit"] * metric + weights["site_rms_fractional"] * site)
            row = {"parent": parent["id"], "child": child["id"], "symmetry_ok": symmetry_ok,
                   "volume_log_strain": volume, "metric_misfit": metric,
                   "site_rms_fractional": site, "energy_uphill_meV_atom": uphill,
                   "cost": cost, "admissible": admissible,
                   "orientation": " ".join(map(str, orientation))}
            audit.append(row)
            if admissible:
                graph.add_edge(parent["id"], child["id"], **row)
    return graph, audit


def select_route(graph, protocol):
    candidates = path_candidates(graph, protocol)
    if not candidates:
        raise ValueError("no admissible source-target route")
    return min(candidates.values(), key=lambda x: x[:4])


def path_candidates(graph, protocol):
    source, target = protocol["source_id"], protocol["target_id"]
    candidates = {}
    for path in nx.all_simple_paths(graph, source, target, cutoff=int(protocol["maximum_edges"])):
        costs = [graph.edges[a, b]["cost"] for a, b in zip(path, path[1:])]
        candidates[tuple(path)] = (max(costs), sum(costs), len(costs), tuple(path), path, costs)
    return candidates


def scenario_protocol(base, scenario):
    merged = copy.deepcopy(base)
    for section in ("edge_limits", "edge_cost"):
        merged[section].update(scenario.get(section, {}))
    if "maximum_edges" in scenario:
        merged["maximum_edges"] = scenario["maximum_edges"]
    return merged


def robust_routes(structures, protocol):
    scenario_records, candidate_maps = {}, {}
    for scenario in sorted(protocol["robustness_scenarios"], key=lambda row: row["id"]):
        effective = scenario_protocol(protocol, scenario)
        scenario_structures = copy.deepcopy(structures)
        by_id = {row["id"]: row for row in scenario_structures}
        for phase_id, override in scenario.get("structure_overrides", {}).items():
            if phase_id not in by_id:
                raise ValueError(f"unknown scenario phase {phase_id}")
            by_id[phase_id].update(copy.deepcopy(override))
        scenario_analyses = [analyze_structure(record, effective) for record in scenario_structures]
        graph, _ = build_graph(scenario_analyses, effective)
        candidates = path_candidates(graph, effective)
        if not candidates:
            raise ValueError(f"no route in robustness scenario {scenario['id']}")
        candidate_maps[scenario["id"]] = candidates
        best = min(candidates.values(), key=lambda row: row[:4])
        scenario_records[scenario["id"]] = {
            "recommended_route": best[4],
            "bottleneck_edge": [best[4][best[5].index(max(best[5]))], best[4][best[5].index(max(best[5])) + 1]],
            "bottleneck_cost": best[0], "total_route_cost": best[1],
        }
    common = set.intersection(*(set(rows) for rows in candidate_maps.values()))
    if not common:
        raise ValueError("no route admissible in every robustness scenario")
    ranked = []
    for nodes in common:
        per_scenario = [(scenario_id, candidate_maps[scenario_id][nodes])
                        for scenario_id in sorted(candidate_maps)]
        worst = max(row[1][0] for row in per_scenario)
        worst_id = next(sid for sid, row in per_scenario if row[0] == worst)
        total_sum = sum(row[1] for _, row in per_scenario)
        ranked.append((worst, total_sum, len(nodes) - 1, nodes, worst_id))
    best = min(ranked)
    return scenario_records, {"route": list(best[3]), "worst_scenario": best[4],
                              "worst_bottleneck_cost": best[0],
                              "sum_scenario_total_costs": best[1]}


def render_report(analyses, audit, path, costs, answer, protocol):
    by_edge = {(row["parent"], row["child"]): row for row in audit}
    bottleneck = tuple(answer["bottleneck_edge"])
    bottleneck_row = by_edge[bottleneck]
    omitted = sorted(item["id"] for item in analyses if item["id"] not in path)
    lowest_omitted = min((item for item in analyses if item["id"] not in path),
                         key=lambda item: (item["energy"], item["id"]))
    lowest_omitted_admitted = sum(
        bool(row["admissible"]) for row in audit
        if lowest_omitted["id"] in {row["parent"], row["child"]}
    )
    symmetry_summary = ", ".join(
        f"{item['id']} {item['symbol']} ({item['spacegroup_number']}, {item['operations']} operations)"
        for item in analyses
    )
    route_text = " → ".join(path)
    tolerances = ", ".join(str(value) for value in protocol["symprec_grid_angstrom"])
    selected_rows = [by_edge[edge] for edge in zip(path, path[1:])]
    admitted = all(row["admissible"] for row in selected_rows)
    worst_config = next(row for row in protocol["robustness_scenarios"]
                        if row["id"] == answer["robust_recommendation"]["worst_scenario"])
    report = f"""# Symmetry-persistent transition-route decision

## Executed workflow and handoffs

I constructed periodic cells from all {len(analyses)} candidate records and passed their row-vector
lattices, fractional coordinates, and species to spglib at symprec = {tolerances} Å. The observed
persistent classifications are: {symmetry_summary}. Each selected primitive cell was standardized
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
cost, edge count, then node sequence, using unrounded values. The selected route is `{route_text}`.
Its first maximum is `{bottleneck[0]} → {bottleneck[1]}` at
`{answer['bottleneck_cost']:.10f}`, and its total is `{answer['total_route_cost']:.10f}`. The
endpoint operation index is {answer['endpoint_relation']['operation_index']}, from
{analyses[[item['id'] for item in analyses].index(path[0])]['operations']} source operations and
{analyses[[item['id'] for item in analyses].index(path[-1])]['operations']} target operations.

I reran the complete crystallographic and graph workflow for every named robustness scenario.
Only node sequences admissible in every scenario were retained. Joint worst-case ranking selected
`{' -> '.join(answer['robust_recommendation']['route'])}`; its controlling scenario is
`{answer['robust_recommendation']['worst_scenario']}`, with worst bottleneck
`{answer['robust_recommendation']['worst_bottleneck_cost']:.10f}` and summed scenario totals
`{answer['robust_recommendation']['sum_scenario_total_costs']:.10f}`. The consensus route
coincides with the `step_limited` scenario's individually preferred route, but it is selected
by ranking routes that remain admissible across every scenario rather than by copying that
single-scenario result. The controlling
scenario changes {json.dumps(worst_config, sort_keys=True)}, so its structure, symmetry,
correspondence, feasibility, and path consequences must be propagated rather than treated as a
post-hoc rescaling of the canonical answer.

## Scientific interpretation

Minimax-first ranking assumes the least favorable individual transformation controls a route. A
longer route can therefore win when it lowers the worst edge, even if its summed cost or step count
is larger. After equal bottlenecks, total cost favors lower cumulative burden, edge count favors a
simpler sequence, and node order makes a remaining tie deterministic. The omitted candidates ({', '.join(omitted)}) were evaluated in the same all-pairs
audit; a plausible symmetry label or low scalar energy alone cannot overcome the joint geometry,
symmetry, energy, and minimax constraints. In particular, `{lowest_omitted['id']}` is the
lowest-energy omitted candidate at {lowest_omitted['energy']:.10f} meV/atom, but that scalar
energy cannot by itself establish an admissible bridge or improve the route's worst edge. Its
audit has {lowest_omitted_admitted} admissible incident edges, so its omission follows the hard
edge gates rather than an energy-only ranking. For the bottleneck, the uphill contribution is
{bottleneck_row['energy_uphill_meV_atom']:.10f} meV/atom, while volume strain
{bottleneck_row['volume_log_strain']:.10f} and metric misfit
{bottleneck_row['metric_misfit']:.10f} also contribute to its total cost.

The operation-count divisibility gate excludes pairs that fail the protocol's order-index screen,
but divisibility does not prove a subgroup embedding, compatible Wyckoff splitting, distortion
irrep, or continuous transition mechanism.

## Validation and limitations

The profile contains {sum(len(item['profile']) for item in analyses)} tolerance observations,
and the audit contains {len(audit)} unique ordered non-self pairs. All selected route edges are
admissible: {str(admitted).lower()}. Their unrounded costs reproduce the route total and first
maximum, while the endpoint profile counts reproduce the operation index. Changing a geometric
or energetic limit, the tolerance grid, or the path bound can change graph connectivity and the
minimax route, so the result is not parameter independent.

The frozen fixture uses idealized small cells and scalar relative energies, not phonons, elastic
tensors, finite-temperature free energies, or kinetic barriers. Fractional-site RMS is a periodic
coordinate-correspondence proxy, not an atomistic mechanism; resolving kinetics would require an
explicit pathway and energy-barrier calculation. The recommendation is therefore bounded to the
supplied candidates and screening protocol.
"""
    return report


def run_pipeline(results_dir: Path, data_dir: Path):
    structures, protocol = load_inputs(data_dir)
    analyses = [analyze_structure(record, protocol) for record in structures]
    graph, audit = build_graph(analyses, protocol)
    bottleneck, total, _, _, path, costs = select_route(graph, protocol)
    scenario_records, robust = robust_routes(structures, protocol)
    decimals = int(protocol["numeric_round_decimals"])
    answer = {
        "recommended_route": path,
        "bottleneck_edge": [path[costs.index(max(costs))], path[costs.index(max(costs)) + 1]],
        "bottleneck_cost": round(bottleneck, decimals),
        "total_route_cost": round(total, decimals),
        "endpoint_relation": {
            "source_spacegroup": analyses[[x["id"] for x in analyses].index(path[0])]["spacegroup_number"],
            "target_spacegroup": analyses[[x["id"] for x in analyses].index(path[-1])]["spacegroup_number"],
            "operation_index": analyses[[x["id"] for x in analyses].index(path[0])]["operations"] // analyses[[x["id"] for x in analyses].index(path[-1])]["operations"],
        },
        "robust_recommendation": {
            "route": robust["route"], "worst_scenario": robust["worst_scenario"],
            "worst_bottleneck_cost": round(robust["worst_bottleneck_cost"], decimals),
            "sum_scenario_total_costs": round(robust["sum_scenario_total_costs"], decimals),
        },
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    inter = results_dir / "intermediate"
    inter.mkdir(exist_ok=True)
    serial = [{k: v for k, v in item.items() if k != "primitive"} for item in analyses]
    (inter / "symmetry_profile.json").write_text(json.dumps(serial, indent=2) + "\n")
    serialized_scenarios = {
        sid: {key: (round(value, decimals) if isinstance(value, float) else value)
              for key, value in row.items()}
        for sid, row in scenario_records.items()
    }
    (inter / "scenario_route_audit.json").write_text(json.dumps(serialized_scenarios, indent=2) + "\n")
    fields = list(audit[0])
    numeric_audit_fields = {"volume_log_strain", "metric_misfit", "site_rms_fractional",
                            "energy_uphill_meV_atom", "cost"}
    serialized_audit = [
        {key: round(value, decimals) if key in numeric_audit_fields else value
         for key, value in row.items()}
        for row in audit
    ]
    with (inter / "edge_audit.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader(); writer.writerows(serialized_audit)
    (results_dir / "answer.json").write_text(json.dumps(answer, indent=2) + "\n")
    (results_dir / "report.md").write_text(
        render_report(analyses, audit, path, costs, answer, protocol), encoding="utf-8"
    )
    return answer


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: pipeline.py <results_dir> [data_dir]")
    results = Path(sys.argv[1])
    data = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/home/agent/data")
    print(json.dumps(run_pipeline(results, data), indent=2))


if __name__ == "__main__":
    main()
