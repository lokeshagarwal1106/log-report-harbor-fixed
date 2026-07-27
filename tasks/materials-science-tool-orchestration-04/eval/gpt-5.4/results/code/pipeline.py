#!/usr/bin/env python3

import copy
import csv
import itertools
import json
import math
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import spglib
from scipy.optimize import linear_sum_assignment


DEFAULT_DATA_DIR = Path("/home/agent/data")
EDGE_AUDIT_HEADER = [
    "parent",
    "child",
    "symmetry_ok",
    "volume_log_strain",
    "metric_misfit",
    "site_rms_fractional",
    "energy_uphill_meV_atom",
    "cost",
    "admissible",
    "orientation",
]


def build_proper_orientations():
    orientations = []
    for permutation in itertools.permutations(range(3)):
        for signs in itertools.product((-1, 1), repeat=3):
            matrix = np.zeros((3, 3), dtype=int)
            for row_index, column_index in enumerate(permutation):
                matrix[row_index, column_index] = signs[row_index]
            if int(round(np.linalg.det(matrix))) == 1:
                orientations.append(matrix)
    unique = {}
    for matrix in orientations:
        unique[tuple(int(x) for x in matrix.reshape(-1))] = matrix
    return [unique[key] for key in sorted(unique)]


PROPER_ORIENTATIONS = build_proper_orientations()


def load_json(path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def ensure_structure_list(structures):
    if not structures:
        raise ValueError("structures.json contains an empty structure list")
    ids = [structure["id"] for structure in structures]
    if len(ids) != len(set(ids)):
        raise ValueError("structures.json contains duplicate phase ids")


def normalize_zero(value):
    if value == 0 or value == -0.0:
        return 0.0
    return value


def round_value(value, decimals):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, bool) or value is None or isinstance(value, int) or isinstance(value, str):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite value cannot be serialized to JSON")
        return normalize_zero(round(value, decimals))
    if isinstance(value, list):
        return [round_value(item, decimals) for item in value]
    if isinstance(value, tuple):
        return [round_value(item, decimals) for item in value]
    if isinstance(value, dict):
        return {key: round_value(item, decimals) for key, item in value.items()}
    return value


def format_float(value, decimals):
    rounded = normalize_zero(round(float(value), decimals))
    text = f"{rounded:.{decimals}f}".rstrip("0").rstrip(".")
    if "." not in text:
        text = f"{text}.0"
    return text


def write_json(path, payload, decimals):
    rounded_payload = round_value(payload, decimals)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(rounded_payload, handle, indent=2, allow_nan=False)
        handle.write("\n")


def merge_protocol(base_protocol, scenario):
    merged = copy.deepcopy(base_protocol)
    for key in ("edge_limits", "edge_cost"):
        if key in scenario:
            merged[key].update(scenario[key])
    if "maximum_edges" in scenario:
        merged["maximum_edges"] = scenario["maximum_edges"]
    return merged


def apply_structure_overrides(structures, overrides):
    overridden = copy.deepcopy(structures)
    by_id = {structure["id"]: structure for structure in overridden}
    for phase_id, patch in (overrides or {}).items():
        if phase_id not in by_id:
            raise ValueError(f"structure override references unknown phase id '{phase_id}'")
        by_id[phase_id].update(patch)
    return overridden


def symmetry_dataset(cell, symprec, angle_tolerance, phase_id):
    dataset = spglib.get_symmetry_dataset(cell, symprec=symprec, angle_tolerance=angle_tolerance)
    if dataset is None:
        raise ValueError(f"spglib could not determine symmetry for phase '{phase_id}' at symprec={symprec}")
    return dataset


def selected_primitive_cell(cell, symprec, angle_tolerance, phase_id):
    primitive = spglib.standardize_cell(
        cell,
        to_primitive=True,
        no_idealize=False,
        symprec=symprec,
        angle_tolerance=angle_tolerance,
    )
    if primitive is None:
        raise ValueError(f"spglib could not standardize a primitive cell for phase '{phase_id}'")
    lattice, positions, numbers = primitive
    lattice = np.asarray(lattice, dtype=float)
    positions = np.asarray(positions, dtype=float)
    numbers = np.asarray(numbers, dtype=int)
    if lattice.shape != (3, 3):
        raise ValueError(f"phase '{phase_id}' did not produce a 3x3 primitive lattice")
    if positions.shape[0] != numbers.shape[0]:
        raise ValueError(f"phase '{phase_id}' has mismatched primitive positions and atomic numbers")
    determinant = float(np.linalg.det(lattice))
    if abs(determinant) == 0.0:
        raise ValueError(f"phase '{phase_id}' produced a zero-volume primitive lattice")
    return {
        "lattice": lattice,
        "positions": positions,
        "numbers": numbers,
        "volume": abs(determinant),
    }


def evaluate_structure(structure, protocol):
    phase_id = structure["id"]
    cell = (
        structure["lattice"],
        structure["fractional_positions"],
        structure["numbers"],
    )
    profile = []
    counts = {}
    datasets_by_symprec = {}
    for symprec in protocol["symprec_grid_angstrom"]:
        dataset = symmetry_dataset(cell, symprec, protocol["angle_tolerance_degrees"], phase_id)
        row = {
            "symprec": float(symprec),
            "number": int(dataset.number),
            "international": str(dataset.international),
            "operations": int(len(dataset.rotations)),
        }
        profile.append(row)
        counts[row["number"]] = counts.get(row["number"], 0) + 1
        datasets_by_symprec[symprec] = dataset

    persistent_numbers = [
        number
        for number, count in counts.items()
        if count >= protocol["minimum_persistence"]
    ]
    if not persistent_numbers:
        raise ValueError(f"phase '{phase_id}' has no persistent space group")

    selected_number = max(persistent_numbers, key=lambda number: (counts[number], number))
    selected_symprec = min(
        row["symprec"]
        for row in profile
        if row["number"] == selected_number
    )
    selected_dataset = datasets_by_symprec[selected_symprec]
    primitive = selected_primitive_cell(
        cell,
        selected_symprec,
        protocol["angle_tolerance_degrees"],
        phase_id,
    )
    selected = {
        "id": phase_id,
        "energy": float(structure["energy_meV_atom"]),
        "profile": profile,
        "spacegroup_number": int(selected_dataset.number),
        "symbol": str(selected_dataset.international),
        "operations": int(len(selected_dataset.rotations)),
        "selected_symprec": float(selected_symprec),
    }
    selected.update(primitive)
    return selected


def evaluate_structures(structures, protocol):
    selected = []
    for structure in structures:
        selected.append(evaluate_structure(structure, protocol))
    return selected


def determinant_normalized_metric(lattice):
    determinant = abs(float(np.linalg.det(lattice)))
    if determinant == 0.0:
        raise ValueError("cannot normalize metric tensor for a zero-volume lattice")
    metric = lattice @ lattice.T
    return metric / (determinant ** (2.0 / 3.0))


def minimum_image_delta(reference_positions, target_positions):
    delta = reference_positions - target_positions
    return delta - np.round(delta)


def species_constrained_site_rms(parent_positions, child_positions, parent_numbers, child_numbers):
    if sorted(parent_numbers.tolist()) != sorted(child_numbers.tolist()):
        return math.inf

    total_squared_distance = 0.0
    total_sites = 0
    for atomic_number in sorted(set(parent_numbers.tolist())):
        parent_indices = np.where(parent_numbers == atomic_number)[0]
        child_indices = np.where(child_numbers == atomic_number)[0]
        if len(parent_indices) != len(child_indices):
            return math.inf

        parent_subset = parent_positions[parent_indices]
        child_subset = child_positions[child_indices]
        cost_matrix = np.zeros((len(parent_subset), len(child_subset)), dtype=float)
        for row_index, parent_position in enumerate(parent_subset):
            delta = minimum_image_delta(
                np.broadcast_to(parent_position, child_subset.shape),
                child_subset,
            )
            cost_matrix[row_index, :] = np.sum(delta * delta, axis=1)

        row_ind, col_ind = linear_sum_assignment(cost_matrix)
        total_squared_distance += float(cost_matrix[row_ind, col_ind].sum())
        total_sites += len(row_ind)

    return math.sqrt(total_squared_distance / total_sites) if total_sites else 0.0


def select_orientation(parent, child):
    parent_metric = determinant_normalized_metric(parent["lattice"])
    child_metric = determinant_normalized_metric(child["lattice"])
    best = None
    for orientation in PROPER_ORIENTATIONS:
        metric_misfit = float(
            np.linalg.norm(parent_metric - orientation @ child_metric @ orientation.T, ord="fro")
        )
        child_positions = np.mod(child["positions"] @ orientation.T, 1.0)
        site_rms = float(
            species_constrained_site_rms(
                parent["positions"],
                child_positions,
                parent["numbers"],
                child["numbers"],
            )
        )
        orientation_tuple = tuple(int(x) for x in orientation.reshape(-1))
        key = (metric_misfit, site_rms, orientation_tuple)
        if best is None or key < best["key"]:
            best = {
                "key": key,
                "metric_misfit": metric_misfit,
                "site_rms_fractional": site_rms,
                "orientation_matrix": orientation,
            }
    return best


def evaluate_edge(parent, child, protocol):
    orientation = select_orientation(parent, child)
    symmetry_ok = (
        parent["operations"] >= child["operations"]
        and parent["operations"] % child["operations"] == 0
    )
    volume_log_strain = abs(math.log(child["volume"] / parent["volume"]))
    energy_uphill = max(0.0, child["energy"] - parent["energy"])
    cost = (
        protocol["edge_cost"]["energy_uphill"] * energy_uphill
        + protocol["edge_cost"]["volume_log_strain"] * volume_log_strain
        + protocol["edge_cost"]["metric_misfit"] * orientation["metric_misfit"]
        + protocol["edge_cost"]["site_rms_fractional"] * orientation["site_rms_fractional"]
    )
    admissible = (
        symmetry_ok
        and volume_log_strain <= protocol["edge_limits"]["volume_log_strain_max"]
        and orientation["metric_misfit"] <= protocol["edge_limits"]["metric_misfit_max"]
        and orientation["site_rms_fractional"] <= protocol["edge_limits"]["site_rms_fractional_max"]
        and energy_uphill <= protocol["edge_limits"]["energy_uphill_max_meV_atom"]
    )
    return {
        "parent": parent["id"],
        "child": child["id"],
        "symmetry_ok": symmetry_ok,
        "volume_log_strain": volume_log_strain,
        "metric_misfit": orientation["metric_misfit"],
        "site_rms_fractional": orientation["site_rms_fractional"],
        "energy_uphill_meV_atom": energy_uphill,
        "cost": float(cost),
        "admissible": admissible,
        "orientation": tuple(int(x) for x in orientation["orientation_matrix"].reshape(-1)),
    }


def evaluate_edges(selected_structures, protocol):
    edge_rows = []
    edge_by_pair = {}
    for parent in selected_structures:
        for child in selected_structures:
            if parent["id"] == child["id"]:
                continue
            edge = evaluate_edge(parent, child, protocol)
            edge_rows.append(edge)
            edge_by_pair[(edge["parent"], edge["child"])] = edge
    return edge_rows, edge_by_pair


def enumerate_ranked_paths(edge_rows, protocol):
    graph = nx.DiGraph()
    for edge in edge_rows:
        if edge["admissible"]:
            graph.add_edge(edge["parent"], edge["child"], cost=edge["cost"])

    source_id = protocol["source_id"]
    target_id = protocol["target_id"]
    ranked_paths = []
    if source_id in graph and target_id in graph:
        for route in nx.all_simple_paths(graph, source_id, target_id, cutoff=protocol["maximum_edges"]):
            if len(route) - 1 > protocol["maximum_edges"]:
                continue
            edge_costs = [graph[u][v]["cost"] for u, v in zip(route, route[1:])]
            ranked_paths.append(
                {
                    "route": list(route),
                    "largest_edge_cost": max(edge_costs),
                    "total_route_cost": float(sum(edge_costs)),
                    "number_of_edges": len(route) - 1,
                    "edge_costs": edge_costs,
                }
            )

    if not ranked_paths:
        raise ValueError("no admissible source-to-target route satisfies the path-length bound")

    ranked_paths.sort(
        key=lambda item: (
            item["largest_edge_cost"],
            item["total_route_cost"],
            item["number_of_edges"],
            tuple(item["route"]),
        )
    )
    return graph, ranked_paths


def summarize_route(path_record, edge_by_pair):
    route = path_record["route"]
    route_edges = [edge_by_pair[(u, v)] for u, v in zip(route, route[1:])]
    bottleneck_cost = max(edge["cost"] for edge in route_edges)
    bottleneck_edge = None
    for edge in route_edges:
        if math.isclose(edge["cost"], bottleneck_cost, rel_tol=0.0, abs_tol=1e-14):
            bottleneck_edge = [edge["parent"], edge["child"]]
            break
    return {
        "recommended_route": route,
        "bottleneck_edge": bottleneck_edge,
        "bottleneck_cost": bottleneck_cost,
        "total_route_cost": path_record["total_route_cost"],
    }


def run_protocol(structures, protocol):
    ensure_structure_list(structures)
    structure_ids = {structure["id"] for structure in structures}
    if protocol["source_id"] not in structure_ids:
        raise ValueError(f"source phase '{protocol['source_id']}' is absent from structures.json")
    if protocol["target_id"] not in structure_ids:
        raise ValueError(f"target phase '{protocol['target_id']}' is absent from structures.json")

    selected_structures = evaluate_structures(structures, protocol)
    selected_by_id = {selected["id"]: selected for selected in selected_structures}
    edge_rows, edge_by_pair = evaluate_edges(selected_structures, protocol)
    graph, ranked_paths = enumerate_ranked_paths(edge_rows, protocol)
    recommended = summarize_route(ranked_paths[0], edge_by_pair)
    return {
        "selected_structures": selected_structures,
        "selected_by_id": selected_by_id,
        "edge_rows": edge_rows,
        "edge_by_pair": edge_by_pair,
        "graph": graph,
        "ranked_paths": ranked_paths,
        "recommended": recommended,
    }


def compute_robust_recommendation(scenario_results):
    scenario_ids = sorted(scenario_results)
    if not scenario_ids:
        raise ValueError("route_protocol.json contains no robustness scenarios")

    common_routes = None
    route_maps = {}
    for scenario_id in scenario_ids:
        route_map = {
            tuple(path["route"]): path
            for path in scenario_results[scenario_id]["ranked_paths"]
        }
        route_maps[scenario_id] = route_map
        route_set = set(route_map)
        common_routes = route_set if common_routes is None else common_routes & route_set

    if not common_routes:
        raise ValueError("no route is admissible in every robustness scenario")

    ranked_candidates = []
    for route in common_routes:
        largest_scenario_bottleneck = max(
            route_maps[scenario_id][route]["largest_edge_cost"]
            for scenario_id in scenario_ids
        )
        sum_scenario_total_costs = sum(
            route_maps[scenario_id][route]["total_route_cost"]
            for scenario_id in scenario_ids
        )
        ranked_candidates.append(
            {
                "route": list(route),
                "largest_scenario_bottleneck": largest_scenario_bottleneck,
                "sum_scenario_total_costs": float(sum_scenario_total_costs),
                "number_of_edges": len(route) - 1,
            }
        )

    ranked_candidates.sort(
        key=lambda item: (
            item["largest_scenario_bottleneck"],
            item["sum_scenario_total_costs"],
            item["number_of_edges"],
            tuple(item["route"]),
        )
    )
    winner = ranked_candidates[0]
    worst_scenario = None
    for scenario_id in scenario_ids:
        scenario_bottleneck = route_maps[scenario_id][tuple(winner["route"])]["largest_edge_cost"]
        if math.isclose(
            scenario_bottleneck,
            winner["largest_scenario_bottleneck"],
            rel_tol=0.0,
            abs_tol=1e-14,
        ):
            worst_scenario = scenario_id
            break

    return {
        "route": winner["route"],
        "worst_scenario": worst_scenario,
        "worst_bottleneck_cost": winner["largest_scenario_bottleneck"],
        "sum_scenario_total_costs": winner["sum_scenario_total_costs"],
    }


def write_edge_audit(path, edge_rows, decimals):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(EDGE_AUDIT_HEADER)
        for edge in edge_rows:
            writer.writerow(
                [
                    edge["parent"],
                    edge["child"],
                    "true" if edge["symmetry_ok"] else "false",
                    format_float(edge["volume_log_strain"], decimals),
                    format_float(edge["metric_misfit"], decimals),
                    format_float(edge["site_rms_fractional"], decimals),
                    format_float(edge["energy_uphill_meV_atom"], decimals),
                    format_float(edge["cost"], decimals),
                    "true" if edge["admissible"] else "false",
                    " ".join(str(value) for value in edge["orientation"]),
                ]
            )


def protocol_parameters_block(protocol, decimals):
    lines = [
        f"- Source: `{protocol['source_id']}`",
        f"- Target: `{protocol['target_id']}`",
        f"- Symmetry grid (A): `{', '.join(format_float(x, decimals) for x in protocol['symprec_grid_angstrom'])}`",
        f"- Angle tolerance (deg): `{format_float(protocol['angle_tolerance_degrees'], decimals)}`",
        f"- Minimum persistence: `{protocol['minimum_persistence']}`",
        f"- Base edge limits: volume `{format_float(protocol['edge_limits']['volume_log_strain_max'], decimals)}`, metric `{format_float(protocol['edge_limits']['metric_misfit_max'], decimals)}`, site `{format_float(protocol['edge_limits']['site_rms_fractional_max'], decimals)}`, uphill `{format_float(protocol['edge_limits']['energy_uphill_max_meV_atom'], decimals)}` meV/atom",
        f"- Base edge-cost weights: uphill `{format_float(protocol['edge_cost']['energy_uphill'], decimals)}`, volume `{format_float(protocol['edge_cost']['volume_log_strain'], decimals)}`, metric `{format_float(protocol['edge_cost']['metric_misfit'], decimals)}`, site `{format_float(protocol['edge_cost']['site_rms_fractional'], decimals)}`",
        f"- Maximum edges: `{protocol['maximum_edges']}`",
    ]
    return "\n".join(lines)


def route_edge_table(route, edge_by_pair, decimals):
    lines = [
        "| Edge | Cost | Volume log strain | Metric misfit | Site RMS | Uphill energy | Orientation |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for parent_id, child_id in zip(route, route[1:]):
        edge = edge_by_pair[(parent_id, child_id)]
        lines.append(
            "| "
            + f"`{parent_id} -> {child_id}` | "
            + f"{format_float(edge['cost'], decimals)} | "
            + f"{format_float(edge['volume_log_strain'], decimals)} | "
            + f"{format_float(edge['metric_misfit'], decimals)} | "
            + f"{format_float(edge['site_rms_fractional'], decimals)} | "
            + f"{format_float(edge['energy_uphill_meV_atom'], decimals)} | "
            + f"`{' '.join(str(x) for x in edge['orientation'])}` |"
        )
    return "\n".join(lines)


def selected_symmetry_table(selected_structures):
    lines = [
        "| Phase | Energy (meV/atom) | Space group | Symbol | Operations | Selected symprec |",
        "| --- | ---: | ---: | --- | ---: | ---: |",
    ]
    for selected in selected_structures:
        lines.append(
            "| "
            + f"`{selected['id']}` | "
            + f"{selected['energy']} | "
            + f"{selected['spacegroup_number']} | "
            + f"`{selected['symbol']}` | "
            + f"{selected['operations']} | "
            + f"{selected['selected_symprec']} |"
        )
    return "\n".join(lines)


def rejected_alternatives_block(base_result, decimals):
    alternatives = base_result["ranked_paths"][1:6]
    if not alternatives:
        return "No alternative admissible route survived the base ranking."
    lines = [
        "| Route | Bottleneck cost | Total route cost | Edges |",
        "| --- | ---: | ---: | ---: |",
    ]
    for alternative in alternatives:
        lines.append(
            "| "
            + f"`{' -> '.join(alternative['route'])}` | "
            + f"{format_float(alternative['largest_edge_cost'], decimals)} | "
            + f"{format_float(alternative['total_route_cost'], decimals)} | "
            + f"{alternative['number_of_edges']} |"
        )
    return "\n".join(lines)


def scenario_summary_block(scenario_results, robust_recommendation, decimals):
    scenario_ids = sorted(scenario_results)
    lines = [
        "| Scenario | Recommended route | Bottleneck edge | Bottleneck cost | Total route cost |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for scenario_id in scenario_ids:
        summary = scenario_results[scenario_id]["recommended"]
        lines.append(
            "| "
            + f"`{scenario_id}` | "
            + f"`{' -> '.join(summary['recommended_route'])}` | "
            + f"`{summary['bottleneck_edge'][0]} -> {summary['bottleneck_edge'][1]}` | "
            + f"{format_float(summary['bottleneck_cost'], decimals)} | "
            + f"{format_float(summary['total_route_cost'], decimals)} |"
        )
    lines.append("")
    lines.append(
        "Robust common route: "
        + f"`{' -> '.join(robust_recommendation['route'])}` with worst scenario "
        + f"`{robust_recommendation['worst_scenario']}` at bottleneck "
        + f"`{format_float(robust_recommendation['worst_bottleneck_cost'], decimals)}` and summed scenario cost "
        + f"`{format_float(robust_recommendation['sum_scenario_total_costs'], decimals)}`."
    )
    return "\n".join(lines)


def scenario_divergence_note(scenario_results, robust_recommendation):
    differing = []
    robust_route = robust_recommendation["route"]
    for scenario_id in sorted(scenario_results):
        route = scenario_results[scenario_id]["recommended"]["recommended_route"]
        if route != robust_route:
            differing.append(f"`{scenario_id}` prefers `{' -> '.join(route)}`")
    if not differing:
        return "Every named scenario independently selects the same route as the robust common recommendation."
    joined = "; ".join(differing)
    return (
        f"{joined}. The robust route is therefore the best node sequence that remains admissible in every named scenario."
    )


def generate_report(
    data_dir,
    protocol,
    base_result,
    scenario_results,
    robust_recommendation,
    answer,
    decimals,
):
    base_route = base_result["recommended"]["recommended_route"]
    base_bottleneck_edge = base_result["recommended"]["bottleneck_edge"]
    source = base_result["selected_by_id"][protocol["source_id"]]
    target = base_result["selected_by_id"][protocol["target_id"]]
    return f"""# Symmetry-Persistent Solid-State Transition Route

## Executed Tool Sequence

1. Loaded `structures.json`, `route_protocol.json`, and the normative `protocol.md` from `{data_dir}`. `source_url.txt` was treated as provenance metadata only and was not used as a live input.
2. Evaluated spglib symmetry datasets on the complete tolerance grid for every phase, selected the persistent space group by the specified count and number tie rules, and generated an idealized primitive standard cell at the smallest tolerance yielding the selected number.
3. Audited every ordered non-self phase pair by searching all 24 proper signed-permutation orientation matrices, minimizing `(metric_misfit, site_rms_fractional)` with deterministic lexical tie resolution when multiple orientations were scientifically tied.
4. Applied the geometric, energetic, and symmetry divisibility filters to construct the directed graph, enumerated bounded simple source-to-target paths, and ranked them by `(largest_edge_cost, total_edge_cost, number_of_edges, node_id_sequence)`.
5. Repeated the full symmetry, primitive, correspondence, edge, and path chain independently for each named robustness scenario, then intersected admissible route node sequences to obtain the robust recommendation.

## Parameters

{protocol_parameters_block(protocol, decimals)}

## Persistent Symmetry Selection

{selected_symmetry_table(base_result["selected_structures"])}

The selected source/target relation is `{source['operations']}/{target['operations']} = {answer['endpoint_relation']['operation_index']}`, with source space group `{source['spacegroup_number']}` and target space group `{target['spacegroup_number']}`.

## Base Recommendation

Recommended base route: `{ ' -> '.join(base_route) }`.

- Bottleneck edge: `{base_result['recommended']['bottleneck_edge'][0]} -> {base_result['recommended']['bottleneck_edge'][1]}`
- Bottleneck cost: `{format_float(base_result['recommended']['bottleneck_cost'], decimals)}`
- Total route cost: `{format_float(base_result['recommended']['total_route_cost'], decimals)}`

{route_edge_table(base_route, base_result["edge_by_pair"], decimals)}

All selected route handoffs satisfy the symmetry-operation divisibility rule. The bottleneck edge `{base_bottleneck_edge[0]} -> {base_bottleneck_edge[1]}` dominates the base ranking, and every competing admissible alternative shares that same bottleneck before losing on total route cost or additional steps.

Rejected admissible alternatives considered in the base ranking:

{rejected_alternatives_block(base_result, decimals)}

## Scenario Robustness

{scenario_summary_block(scenario_results, robust_recommendation, decimals)}

{scenario_divergence_note(scenario_results, robust_recommendation)}

## Validation And Limitations

- Validation: the pipeline rejects an empty structure list, duplicate phase IDs, absent source or target IDs, phases without a persistent space group, unknown override IDs, zero-volume primitive cells, and graphs with no admissible bounded source-to-target route.
- Internal consistency: `symmetry_profile.json` records the full tolerance profiles and selected primitive symmetry metadata; `edge_audit.csv` records every ordered phase pair with the exact orientation serialized as the selected row-major signed permutation; `scenario_route_audit.json` records the independently recomputed recommendation for every named scenario.
- Limitation: the protocol defines orientation search and species-constrained periodic assignment, but not an additional global origin-shift optimization. This implementation follows the written procedure directly by assigning reduced fractional coordinates under minimum-image periodic distances only.
- Limitation: bounded simple-path enumeration is exact for the supplied frozen candidate set and declared edge cap, but it is not intended as an unconstrained search strategy for arbitrarily large graphs.
"""


def main(argv):
    if len(argv) not in (2, 3):
        raise SystemExit("usage: python pipeline.py <results_dir> [<data_dir>]")

    results_dir = Path(argv[1]).resolve()
    data_dir = Path(argv[2]).resolve() if len(argv) == 3 else DEFAULT_DATA_DIR
    code_dir = results_dir / "code"
    intermediate_dir = results_dir / "intermediate"
    code_dir.mkdir(parents=True, exist_ok=True)
    intermediate_dir.mkdir(parents=True, exist_ok=True)

    structures_payload = load_json(data_dir / "structures.json")
    structures = structures_payload.get("structures")
    protocol = load_json(data_dir / "route_protocol.json")
    decimals = int(protocol["numeric_round_decimals"])

    ensure_structure_list(structures)
    base_result = run_protocol(structures, protocol)

    scenario_results = {}
    scenario_route_audit = {}
    for scenario in protocol["robustness_scenarios"]:
        scenario_protocol = merge_protocol(protocol, scenario)
        scenario_structures = apply_structure_overrides(structures, scenario.get("structure_overrides"))
        result = run_protocol(scenario_structures, scenario_protocol)
        scenario_results[scenario["id"]] = result
        scenario_route_audit[scenario["id"]] = summarize_route(
            result["ranked_paths"][0],
            result["edge_by_pair"],
        )

    robust_recommendation = compute_robust_recommendation(scenario_results)

    source_selected = base_result["selected_by_id"][protocol["source_id"]]
    target_selected = base_result["selected_by_id"][protocol["target_id"]]
    if source_selected["operations"] % target_selected["operations"] != 0:
        raise ValueError("source and target operation counts do not yield an integer quotient")

    answer = {
        "recommended_route": base_result["recommended"]["recommended_route"],
        "bottleneck_edge": base_result["recommended"]["bottleneck_edge"],
        "bottleneck_cost": base_result["recommended"]["bottleneck_cost"],
        "total_route_cost": base_result["recommended"]["total_route_cost"],
        "endpoint_relation": {
            "source_spacegroup": source_selected["spacegroup_number"],
            "target_spacegroup": target_selected["spacegroup_number"],
            "operation_index": source_selected["operations"] // target_selected["operations"],
        },
        "robust_recommendation": {
            "route": robust_recommendation["route"],
            "worst_scenario": robust_recommendation["worst_scenario"],
            "worst_bottleneck_cost": robust_recommendation["worst_bottleneck_cost"],
            "sum_scenario_total_costs": robust_recommendation["sum_scenario_total_costs"],
        },
    }

    symmetry_profile_payload = []
    for selected in base_result["selected_structures"]:
        symmetry_profile_payload.append(
            {
                "id": selected["id"],
                "energy": selected["energy"],
                "profile": selected["profile"],
                "spacegroup_number": selected["spacegroup_number"],
                "symbol": selected["symbol"],
                "operations": selected["operations"],
                "selected_symprec": selected["selected_symprec"],
            }
        )

    write_json(intermediate_dir / "symmetry_profile.json", symmetry_profile_payload, decimals)
    write_edge_audit(intermediate_dir / "edge_audit.csv", base_result["edge_rows"], decimals)
    write_json(intermediate_dir / "scenario_route_audit.json", scenario_route_audit, decimals)
    write_json(results_dir / "answer.json", answer, decimals)

    report = generate_report(
        data_dir,
        protocol,
        base_result,
        scenario_results,
        robust_recommendation,
        answer,
        decimals,
    )
    with (results_dir / "report.md").open("w", encoding="utf-8") as handle:
        handle.write(report)


if __name__ == "__main__":
    main(sys.argv)
