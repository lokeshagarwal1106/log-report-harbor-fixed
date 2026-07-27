#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import csv
import itertools
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import spglib
from ase import Atoms
from scipy.optimize import linear_sum_assignment

ABS_TOL = 1e-8
EXPECTED = {
    "recommended_route": ["alpha", "beta", "delta", "eta"],
    "bottleneck_edge": ["alpha", "beta"],
    "bottleneck_cost": 13.0209500267,
    "total_route_cost": 29.6352407814,
    "endpoint_relation": {"source_spacegroup": 221, "target_spacegroup": 2, "operation_index": 24},
}
ENERGY_EXPECTED = {
    "recommended_route": ["alpha", "gamma", "delta", "eta"],
    "bottleneck_edge": ["alpha", "gamma"],
    "bottleneck_cost": 12.6078172699,
    "total_route_cost": 29.2475768718,
    "endpoint_relation": EXPECTED["endpoint_relation"],
}
GEOMETRY_EXPECTED = {
    "recommended_route": ["alpha", "kappa", "beta", "delta", "eta"],
    "bottleneck_edge": ["alpha", "kappa"],
    "bottleneck_cost": 10.5350873618,
    "total_route_cost": 29.6354669907,
    "endpoint_relation": EXPECTED["endpoint_relation"],
}
PROTOCOL_EXPECTED = {
    "recommended_route": ["alpha", "beta", "delta", "eta"],
    "bottleneck_edge": ["alpha", "beta"],
    "bottleneck_cost": 29.8209500267,
    "total_route_cost": 72.8352407814,
    "endpoint_relation": EXPECTED["endpoint_relation"],
}
WEIGHTS = {
    "route_and_bottleneck": 22.0,
    "route_costs": 18.0,
    "endpoint_relation": 10.0,
    "symmetry_profile_evidence": 10.0,
    "edge_audit_reconstructs_route": 10.0,
    "canonical_rerun": 10.0,
    "energy_perturbation": 40.0,
    "geometry_perturbation": 40.0,
    "protocol_perturbation": 40.0,
    "invalid_handoffs_rejected": 10.0,
    "default_data_directory_api": 6.0,
    "robust_recommendation": 100.0,
    "scenario_route_audit": 80.0,
    "scenario_override_perturbation": 80.0,
}


def reference_orientations():
    matrices = []
    for permutation in itertools.permutations(range(3)):
        base = np.eye(3, dtype=int)[list(permutation)]
        for signs in itertools.product((-1, 1), repeat=3):
            matrix = np.diag(signs) @ base
            if round(np.linalg.det(matrix)) == 1:
                matrices.append(matrix)
    return sorted(matrices, key=lambda matrix: tuple(int(value) for value in matrix.ravel()))


REFERENCE_ORIENTATIONS = reference_orientations()


def reference_assignment(parent, child, orientation):
    parent_positions = parent[1]
    child_positions = np.mod(child[1] @ orientation.T, 1.0)
    if len(parent_positions) != len(child_positions) or sorted(parent[2].tolist()) != sorted(child[2].tolist()):
        return math.inf
    matrix = np.full((len(parent_positions), len(child_positions)), 1e6)
    for i, (left, left_species) in enumerate(zip(parent_positions, parent[2])):
        for j, (right, right_species) in enumerate(zip(child_positions, child[2])):
            if left_species == right_species:
                delta = left - right
                delta -= np.round(delta)
                matrix[i, j] = float(delta @ delta)
    row_indices, column_indices = linear_sum_assignment(matrix)
    if np.any(matrix[row_indices, column_indices] >= 1e5):
        return math.inf
    return math.sqrt(float(matrix[row_indices, column_indices].mean()))


def reference_artifacts(data, structures_override=None, protocol_override=None):
    structures = (structures_override if structures_override is not None else
                  json.loads((data / "structures.json").read_text())["structures"])
    protocol = (protocol_override if protocol_override is not None else
                json.loads((data / "route_protocol.json").read_text()))
    analyses = []
    for record in structures:
        atoms = Atoms(numbers=record["numbers"], cell=np.asarray(record["lattice"], float),
                      scaled_positions=np.mod(np.asarray(record["fractional_positions"], float), 1.0), pbc=True)
        cell = (np.asarray(atoms.cell), atoms.get_scaled_positions(), atoms.numbers)
        profile = []
        datasets = {}
        for tolerance in protocol["symprec_grid_angstrom"]:
            dataset = spglib.get_symmetry_dataset(
                cell, symprec=float(tolerance),
                angle_tolerance=float(protocol["angle_tolerance_degrees"]),
            )
            if dataset is None:
                return None
            profile.append({"symprec": tolerance, "number": int(dataset.number),
                            "international": str(dataset.international),
                            "operations": len(dataset.rotations)})
            datasets[tolerance] = dataset
        counts = {}
        for point in profile:
            counts[point["number"]] = counts.get(point["number"], 0) + 1
        eligible = [(count, number) for number, count in counts.items()
                    if count >= int(protocol["minimum_persistence"])]
        if not eligible:
            return None
        _, selected = max(eligible)
        selected_tolerance = min(point["symprec"] for point in profile if point["number"] == selected)
        primitive = spglib.standardize_cell(
            cell, to_primitive=True, no_idealize=False, symprec=float(selected_tolerance),
            angle_tolerance=float(protocol["angle_tolerance_degrees"]),
        )
        dataset = datasets[selected_tolerance]
        analyses.append({"id": record["id"], "energy": float(record["energy_meV_atom"]),
                         "profile": profile, "spacegroup_number": selected,
                         "symbol": str(dataset.international), "operations": len(dataset.rotations),
                         "selected_symprec": selected_tolerance,
                         "primitive": [np.asarray(primitive[0], float), np.asarray(primitive[1], float),
                                       np.asarray(primitive[2], int)]})
    audit = []
    limits, weights = protocol["edge_limits"], protocol["edge_cost"]
    for parent in analyses:
        for child in analyses:
            if parent is child:
                continue
            left_lattice, right_lattice = parent["primitive"][0], child["primitive"][0]
            left_metric = left_lattice @ left_lattice.T
            right_metric = right_lattice @ right_lattice.T
            left_metric /= np.linalg.det(left_metric) ** (1 / 3)
            right_metric /= np.linalg.det(right_metric) ** (1 / 3)
            candidates = []
            for orientation in REFERENCE_ORIENTATIONS:
                metric = float(np.linalg.norm(left_metric - orientation @ right_metric @ orientation.T, ord="fro"))
                site = reference_assignment(parent["primitive"], child["primitive"], orientation)
                candidates.append((metric, site, tuple(int(value) for value in orientation.ravel())))
            metric, site, orientation = min(candidates)
            volume = abs(math.log(abs(np.linalg.det(right_lattice)) / abs(np.linalg.det(left_lattice))))
            uphill = max(0.0, child["energy"] - parent["energy"])
            symmetry_ok = parent["operations"] >= child["operations"] and parent["operations"] % child["operations"] == 0
            admissible = (symmetry_ok and volume <= limits["volume_log_strain_max"] and
                          metric <= limits["metric_misfit_max"] and site <= limits["site_rms_fractional_max"] and
                          uphill <= limits["energy_uphill_max_meV_atom"])
            cost = (weights["energy_uphill"] * uphill + weights["volume_log_strain"] * volume +
                    weights["metric_misfit"] * metric + weights["site_rms_fractional"] * site)
            audit.append({"parent": parent["id"], "child": child["id"], "symmetry_ok": symmetry_ok,
                          "volume_log_strain": volume, "metric_misfit": metric,
                          "site_rms_fractional": site, "energy_uphill_meV_atom": uphill,
                          "cost": cost, "admissible": admissible,
                          "orientation": " ".join(map(str, orientation))})
    return analyses, audit


def effective_scenario(base, scenario):
    protocol = copy.deepcopy(base)
    for section in ("edge_limits", "edge_cost"):
        protocol[section].update(scenario.get(section, {}))
    if "maximum_edges" in scenario:
        protocol["maximum_edges"] = scenario["maximum_edges"]
    return protocol


def reference_path_candidates(rows, protocol):
    adjacency = {}
    lookup = {}
    for row in rows:
        if row["admissible"]:
            adjacency.setdefault(row["parent"], []).append(row["child"])
            lookup[(row["parent"], row["child"])] = row
    source, target = protocol["source_id"], protocol["target_id"]
    candidates = {}
    stack = [(source, [source])]
    while stack:
        node, path = stack.pop()
        if node == target and len(path) > 1:
            costs = [lookup[edge]["cost"] for edge in zip(path, path[1:])]
            candidates[tuple(path)] = (max(costs), sum(costs), len(costs), tuple(path), path, costs)
            continue
        if len(path) - 1 >= int(protocol["maximum_edges"]):
            continue
        for child in sorted(adjacency.get(node, []), reverse=True):
            if child not in path:
                stack.append((child, path + [child]))
    return candidates


def reference_robustness(data):
    base = json.loads((data / "route_protocol.json").read_text())
    structures = json.loads((data / "structures.json").read_text())["structures"]
    scenario_audit, candidate_maps = {}, {}
    for scenario in sorted(base["robustness_scenarios"], key=lambda row: row["id"]):
        effective = effective_scenario(base, scenario)
        changed = copy.deepcopy(structures)
        by_id = {row["id"]: row for row in changed}
        for phase_id, override in scenario.get("structure_overrides", {}).items():
            by_id[phase_id].update(copy.deepcopy(override))
        _, rows = reference_artifacts(data, changed, effective)
        candidates = reference_path_candidates(rows, effective)
        if not candidates:
            raise ValueError("reference scenario has no route")
        candidate_maps[scenario["id"]] = candidates
        best = min(candidates.values(), key=lambda row: row[:4])
        idx = best[5].index(max(best[5]))
        scenario_audit[scenario["id"]] = {
            "recommended_route": best[4], "bottleneck_edge": best[4][idx:idx + 2],
            "bottleneck_cost": best[0], "total_route_cost": best[1],
        }
    common = set.intersection(*(set(value) for value in candidate_maps.values()))
    ranked = []
    for nodes in common:
        per = [(sid, candidate_maps[sid][nodes]) for sid in sorted(candidate_maps)]
        worst = max(row[0] for _, row in per)
        worst_id = next(sid for sid, row in per if row[0] == worst)
        ranked.append((worst, sum(row[1] for _, row in per), len(nodes) - 1, nodes, worst_id))
    if not ranked:
        raise ValueError("reference scenarios have no common route")
    best = min(ranked)
    robust = {"route": list(best[3]), "worst_scenario": best[4],
              "worst_bottleneck_cost": best[0], "sum_scenario_total_costs": best[1]}
    return scenario_audit, robust


def robust_outputs_match(output, data):
    try:
        expected_audit, expected_robust = reference_robustness(data)
        answer = load_json(output / "answer.json")
        actual_robust = answer.get("robust_recommendation") if isinstance(answer, dict) else None
        audit = load_json(output / "intermediate" / "scenario_route_audit.json")
        if not isinstance(actual_robust, dict) or not isinstance(audit, dict):
            return False, False
        robust_ok = (actual_robust.get("route") == expected_robust["route"] and
                     actual_robust.get("worst_scenario") == expected_robust["worst_scenario"] and
                     close(actual_robust.get("worst_bottleneck_cost"), expected_robust["worst_bottleneck_cost"]) and
                     close(actual_robust.get("sum_scenario_total_costs"), expected_robust["sum_scenario_total_costs"]))
        audit_ok = set(audit) == set(expected_audit)
        for sid, expected in expected_audit.items():
            actual = audit.get(sid, {})
            audit_ok &= actual.get("recommended_route") == expected["recommended_route"]
            audit_ok &= actual.get("bottleneck_edge") == expected["bottleneck_edge"]
            audit_ok &= close(actual.get("bottleneck_cost"), expected["bottleneck_cost"])
            audit_ok &= close(actual.get("total_route_cost"), expected["total_route_cost"])
        return bool(robust_ok), bool(audit_ok)
    except Exception:
        return False, False


def load_json(path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def close(a, b):
    return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(float(a) - b) <= ABS_TOL


def parse_bool(value):
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValueError("invalid boolean")


def normalize_symbol(value):
    return "".join(str(value).split()).replace("_", "").lower()


def decision_matches(answer, expected):
    if not isinstance(answer, dict):
        return False
    return (answer.get("recommended_route") == expected["recommended_route"] and
            answer.get("bottleneck_edge") == expected["bottleneck_edge"] and
            close(answer.get("bottleneck_cost"), expected["bottleneck_cost"]) and
            close(answer.get("total_route_cost"), expected["total_route_cost"]) and
            object_contains(answer.get("endpoint_relation"), expected["endpoint_relation"]))


def object_contains(actual, required):
    return isinstance(actual, dict) and all(actual.get(key) == value for key, value in required.items())


def find_data(output):
    for path in (Path("/home/agent/data"), output.parent / "environment" / "data",
                 output.parent.parent / "environment" / "data", Path("environment/data")):
        if (path / "structures.json").is_file():
            return path.resolve()
    return None


def run_pipeline(output, data):
    pipeline = output / "code" / "pipeline.py"
    if not pipeline.is_file():
        return None
    with tempfile.TemporaryDirectory(prefix="crystal-route-run-") as temp:
        result = Path(temp) / "result"
        process = subprocess.run([sys.executable, str(pipeline), str(result), str(data)],
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=180)
        if process.returncode != 0:
            return None
        return load_json(result / "answer.json")


def load_edge_rows(root):
    try:
        with (root / "intermediate" / "edge_audit.csv").open(newline="") as handle:
            return list(csv.DictReader(handle))
    except Exception:
        return None


def profiles_equivalent(left, right):
    left_rows = load_json(left / "intermediate" / "symmetry_profile.json")
    right_rows = load_json(right / "intermediate" / "symmetry_profile.json")
    if not isinstance(left_rows, list) or not isinstance(right_rows, list):
        return False
    left_by_id = {row.get("id"): row for row in left_rows if isinstance(row, dict)}
    right_by_id = {row.get("id"): row for row in right_rows if isinstance(row, dict)}
    if len(left_rows) != len(left_by_id) or len(right_rows) != len(right_by_id) or set(left_by_id) != set(right_by_id):
        return False
    for phase, expected in right_by_id.items():
        actual = left_by_id[phase]
        if any(actual.get(key) != expected.get(key) for key in ("spacegroup_number", "operations")):
            return False
        if not close(actual.get("energy"), expected.get("energy")) or not close(actual.get("selected_symprec"), expected.get("selected_symprec")):
            return False
        if normalize_symbol(actual.get("symbol")) != normalize_symbol(expected.get("symbol")):
            return False
        actual_profile = {float(point.get("symprec")): point for point in actual.get("profile", [])}
        expected_profile = {float(point.get("symprec")): point for point in expected.get("profile", [])}
        if (len(actual.get("profile", [])) != len(actual_profile) or
                len(expected.get("profile", [])) != len(expected_profile) or
                set(actual_profile) != set(expected_profile)):
            return False
        for tolerance, expected_point in expected_profile.items():
            actual_point = actual_profile[tolerance]
            if any(actual_point.get(key) != expected_point.get(key) for key in ("number", "operations")):
                return False
            if normalize_symbol(actual_point.get("international")) != normalize_symbol(expected_point.get("international")):
                return False
    return True


def artifacts_equivalent(left, right):
    left_rows, right_rows = load_edge_rows(left), load_edge_rows(right)
    if not isinstance(left_rows, list) or not isinstance(right_rows, list):
        return False
    left_by_edge = {(row.get("parent"), row.get("child")): row for row in left_rows}
    right_by_edge = {(row.get("parent"), row.get("child")): row for row in right_rows}
    if len(left_rows) != len(left_by_edge) or len(right_rows) != len(right_by_edge) or set(left_by_edge) != set(right_by_edge):
        return False
    numeric = {"volume_log_strain", "metric_misfit", "site_rms_fractional",
               "energy_uphill_meV_atom", "cost"}
    for edge, expected_row in right_by_edge.items():
        actual_row = left_by_edge[edge]
        if set(actual_row) != set(expected_row):
            return False
        for key, expected_value in expected_row.items():
            if key in numeric:
                if not close(float(actual_row[key]), float(expected_value)):
                    return False
            elif key in {"symmetry_ok", "admissible"}:
                if parse_bool(actual_row[key]) != parse_bool(expected_value):
                    return False
            elif key == "orientation":
                if actual_row[key].split() != expected_value.split():
                    return False
            elif actual_row[key] != expected_value:
                return False
    return True


def submitted_profile_contract(output, data):
    """Validate the delivered profile without pinning spglib's platform formatting."""
    try:
        rows = load_json(output / "intermediate" / "symmetry_profile.json")
        structures = load_json(data / "structures.json")["structures"]
        protocol = load_json(data / "route_protocol.json")
        grid = [float(value) for value in protocol["symprec_grid_angstrom"]]
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            return False
        by_id = {row.get("id"): row for row in rows}
        expected = {row["id"]: row for row in structures}
        if len(rows) != len(by_id) or set(by_id) != set(expected):
            return False
        for phase_id, row in by_id.items():
            points = row.get("profile")
            if not isinstance(points, list) or not all(isinstance(point, dict) for point in points):
                return False
            by_tolerance = {float(point.get("symprec")): point for point in points}
            if len(points) != len(by_tolerance) or set(by_tolerance) != set(grid):
                return False
            if not close(row.get("energy"), float(expected[phase_id]["energy_meV_atom"])):
                return False
            selected = float(row.get("selected_symprec"))
            if selected not in by_tolerance:
                return False
            point = by_tolerance[selected]
            if (row.get("spacegroup_number") != point.get("number") or
                    row.get("operations") != point.get("operations") or
                    normalize_symbol(row.get("symbol")) != normalize_symbol(point.get("international"))):
                return False
        return True
    except Exception:
        return False


def submitted_edge_contract(output, data):
    """Validate complete audit structure while the rerun checks its numerics."""
    try:
        rows = load_edge_rows(output)
        structures = load_json(data / "structures.json")["structures"]
        ids = {row["id"] for row in structures}
        expected_edges = {(parent, child) for parent in ids for child in ids if parent != child}
        if not isinstance(rows, list):
            return False
        expected_fields = ["parent", "child", "symmetry_ok", "volume_log_strain",
                           "metric_misfit", "site_rms_fractional", "energy_uphill_meV_atom",
                           "cost", "admissible", "orientation"]
        if rows and list(rows[0]) != expected_fields:
            return False
        by_edge = {(row.get("parent"), row.get("child")): row for row in rows}
        if len(rows) != len(by_edge) or set(by_edge) != expected_edges:
            return False
        for row in rows:
            parse_bool(row["symmetry_ok"])
            parse_bool(row["admissible"])
            for key in expected_fields[3:8]:
                value = float(row[key])
                if not np.isfinite(value):
                    return False
            entries = [int(value) for value in row["orientation"].split()]
            if len(entries) != 9:
                return False
            matrix = np.asarray(entries, dtype=int).reshape(3, 3)
            if not np.array_equal(matrix @ matrix.T, np.eye(3, dtype=int)) or round(np.linalg.det(matrix)) != 1:
                return False
        return True
    except Exception:
        return False


def canonical_reproduction(output, data):
    pipeline = output / "code" / "pipeline.py"
    if not pipeline.is_file() or data is None:
        return False, False, False, False, False
    with tempfile.TemporaryDirectory(prefix="crystal-route-canonical-") as temp:
        result = Path(temp) / "result"
        process = subprocess.run([sys.executable, str(pipeline), str(result), str(data)],
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=180)
        reference_profile_ok, reference_edge_ok = reference_evidence_matches(result, data)
        rerun_robust_ok, rerun_scenario_ok = robust_outputs_match(result, data)
        # The committed deliverables are scientific evidence, not merely packaging.
        # Compare their values to an independent reconstruction just as we do for
        # the temporary rerun output.
        submitted_profile_ok, submitted_edge_ok = reference_evidence_matches(output, data)
        submitted_robust_ok, submitted_scenario_ok = robust_outputs_match(output, data)
        overall = (process.returncode == 0 and
                   decision_matches(load_json(result / "answer.json"), EXPECTED) and
                   reference_profile_ok and reference_edge_ok and
                   rerun_robust_ok and rerun_scenario_ok)
        return overall, submitted_profile_ok, submitted_edge_ok, submitted_robust_ok, submitted_scenario_ok


def scenario_perturbed_reproduction(output, data):
    pipeline = output / "code" / "pipeline.py"
    if not pipeline.is_file() or data is None:
        return False
    root = Path(tempfile.mkdtemp(prefix="crystal-route-scenario-heldout-"))
    try:
        clone = root / "data"
        shutil.copytree(data, clone)
        protocol_path = clone / "route_protocol.json"
        protocol = json.loads(protocol_path.read_text())
        protocol["robustness_scenarios"][0]["structure_overrides"]["gamma"]["energy_meV_atom"] = 8.4
        protocol["robustness_scenarios"][1]["edge_cost"]["metric_misfit"] = 63.0
        protocol["robustness_scenarios"][2]["maximum_edges"] = 5
        protocol_path.write_text(json.dumps(protocol))
        result = root / "result"
        process = subprocess.run([sys.executable, str(pipeline), str(result), str(clone)],
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=180)
        robust_ok, audit_ok = robust_outputs_match(result, clone)
        return process.returncode == 0 and robust_ok and audit_ok
    finally:
        shutil.rmtree(root, ignore_errors=True)


def perturbed_reproduction(output, data, expected):
    pipeline = output / "code" / "pipeline.py"
    if not pipeline.is_file() or data is None:
        return False
    with tempfile.TemporaryDirectory(prefix="crystal-route-perturbed-") as temp:
        result = Path(temp) / "result"
        process = subprocess.run([sys.executable, str(pipeline), str(result), str(data)],
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=180)
        profile_ok, edge_ok = reference_evidence_matches(result, data)
        answer = load_json(result / "answer.json")
        return (process.returncode == 0 and decision_matches(answer, expected) and
                edge_evidence(result, answer) and
                profile_ok and edge_ok)


def default_data_api(output, data):
    if sys.platform == "win32" or not Path("/home/agent/data").is_dir():
        return canonical_reproduction(output, data)[0]
    pipeline = output / "code" / "pipeline.py"
    with tempfile.TemporaryDirectory(prefix="crystal-route-default-") as temp:
        process = subprocess.run([sys.executable, str(pipeline), str(Path(temp) / "result")],
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=180)
        result = Path(temp) / "result"
        profile_ok, edge_ok = reference_evidence_matches(result, data)
        robust_ok, scenario_ok = robust_outputs_match(result, data)
        return (process.returncode == 0 and
                decision_matches(load_json(result / "answer.json"), EXPECTED) and
                profile_ok and edge_ok and robust_ok and scenario_ok)


def pipeline_fails(output, data):
    pipeline = output / "code" / "pipeline.py"
    if not pipeline.is_file():
        return False
    with tempfile.TemporaryDirectory(prefix="crystal-route-invalid-") as temp:
        process = subprocess.run(
            [sys.executable, str(pipeline), str(Path(temp) / "result"), str(data)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
        )
        return process.returncode != 0


def mutate_data(data, mode):
    root = Path(tempfile.mkdtemp(prefix=f"crystal-route-{mode}-"))
    clone = root / "data"
    shutil.copytree(data, clone)
    path = clone / "structures.json"
    payload = json.loads(path.read_text())
    by_id = {row["id"]: row for row in payload["structures"]}
    if mode == "energy":
        by_id["gamma"]["energy_meV_atom"] = 6.0
    elif mode == "geometry":
        by_id["kappa"]["lattice"] = [[4.0, 0, 0], [0, 4.0, 0], [0, 0, 4.18]]
        by_id["kappa"]["energy_meV_atom"] = 6.0
    path.write_text(json.dumps(payload))
    if mode == "protocol":
        protocol_path = clone / "route_protocol.json"
        protocol = json.loads(protocol_path.read_text())
        protocol["edge_cost"]["energy_uphill"] = 3.4
        protocol_path.write_text(json.dumps(protocol))
    return clone


def symmetry_evidence(output):
    rows = load_json(output / "intermediate" / "symmetry_profile.json")
    if not isinstance(rows, list) or len(rows) != 8:
        return False
    expected = {"alpha": (221, 48), "beta": (123, 16), "gamma": (47, 8),
                "delta": (10, 4), "epsilon": (2, 2), "eta": (2, 2),
                "kappa": (123, 16), "lambda": (1, 1)}
    by_id = {row.get("id"): row for row in rows if isinstance(row, dict)}
    if len(by_id) != 8:
        return False
    for phase, pair in expected.items():
        row = by_id.get(phase, {})
        if (row.get("spacegroup_number"), row.get("operations")) != pair:
            return False
        if not isinstance(row.get("profile"), list) or len(row["profile"]) != 4:
            return False
    required = {"id", "energy", "profile", "spacegroup_number", "symbol", "operations", "selected_symprec"}
    profile_required = {"symprec", "number", "international", "operations"}
    if any(not required.issubset(row) for row in rows):
        return False
    if any(not isinstance(point, dict) or not profile_required.issubset(point)
           for row in rows for point in row["profile"]):
        return False
    return True


def edge_evidence(output, answer):
    try:
        with (output / "intermediate" / "edge_audit.csv").open(newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
        expected_fields = ["parent", "child", "symmetry_ok", "volume_log_strain",
                           "metric_misfit", "site_rms_fractional", "energy_uphill_meV_atom",
                           "cost", "admissible", "orientation"]
        if reader.fieldnames != expected_fields:
            return False
        if len(rows) != 56 or not isinstance(answer, dict):
            return False
        lookup = {(r["parent"], r["child"]): r for r in rows}
        if len(lookup) != 56 or any(a == b for a, b in lookup):
            return False
        numeric = expected_fields[3:8]
        for row in rows:
            parse_bool(row["symmetry_ok"])
            parse_bool(row["admissible"])
            if any(not close(float(row[key]), float(row[key])) for key in numeric):
                return False
            orientation = [int(x) for x in row["orientation"].split()]
            if len(orientation) != 9 or any(x not in {-1, 0, 1} for x in orientation):
                return False
        route = answer.get("recommended_route")
        if not isinstance(route, list) or len(route) < 2:
            return False
        costs = []
        for edge in zip(route, route[1:]):
            row = lookup[edge]
            if not parse_bool(row["admissible"]):
                return False
            costs.append(float(row["cost"]))
        return (close(answer.get("total_route_cost"), sum(costs)) and
                close(answer.get("bottleneck_cost"), max(costs)) and
                answer.get("bottleneck_edge") == list(next(edge for edge, value in zip(zip(route, route[1:]), costs) if value == max(costs))))
    except Exception:
        return False


def reference_evidence_matches(output, data):
    try:
        expected_profiles, expected_rows = reference_artifacts(data)
        actual_profiles = load_json(output / "intermediate" / "symmetry_profile.json")
        if not isinstance(actual_profiles, list):
            return False, False
        actual_by_id = {row.get("id"): row for row in actual_profiles if isinstance(row, dict)}
        profile_ok = len(actual_by_id) == len(expected_profiles)
        scalar_fields = ("energy", "spacegroup_number", "operations", "selected_symprec")
        for expected in expected_profiles:
            actual = actual_by_id.get(expected["id"], {})
            for key in scalar_fields:
                if isinstance(expected[key], float):
                    profile_ok &= close(actual.get(key), expected[key])
                else:
                    profile_ok &= actual.get(key) == expected[key]
            profile_ok &= normalize_symbol(actual.get("symbol")) == normalize_symbol(expected["symbol"])
            actual_points = actual.get("profile")
            profile_ok &= isinstance(actual_points, list) and len(actual_points) == len(expected["profile"])
            if isinstance(actual_points, list) and len(actual_points) == len(expected["profile"]):
                actual_by_tolerance = {float(point.get("symprec")): point for point in actual_points}
                profile_ok &= len(actual_by_tolerance) == len(expected["profile"])
                for expected_point in expected["profile"]:
                    actual_point = actual_by_tolerance.get(float(expected_point["symprec"]), {})
                    profile_ok &= close(actual_point.get("symprec"), expected_point["symprec"])
                    profile_ok &= all(actual_point.get(key) == expected_point[key]
                                      for key in ("number", "operations"))
                    profile_ok &= normalize_symbol(actual_point.get("international")) == normalize_symbol(expected_point["international"])
        actual_rows = load_edge_rows(output)
        if not isinstance(actual_rows, list):
            return bool(profile_ok), False
        actual_by_edge = {(row.get("parent"), row.get("child")): row for row in actual_rows}
        edge_ok = len(actual_by_edge) == len(expected_rows)
        expected_profiles_by_id = {row["id"]: row for row in expected_profiles}
        numeric = ("volume_log_strain", "metric_misfit", "site_rms_fractional",
                   "energy_uphill_meV_atom", "cost")
        for expected in expected_rows:
            actual = actual_by_edge.get((expected["parent"], expected["child"]), {})
            edge_ok &= all(close(float(actual.get(key, "nan")), expected[key]) for key in numeric)
            edge_ok &= parse_bool(actual.get("symmetry_ok")) == expected["symmetry_ok"]
            edge_ok &= parse_bool(actual.get("admissible")) == expected["admissible"]
            # Symmetry can create several equally optimal signed-permutation
            # orientations. Validate the submitted orientation scientifically
            # rather than requiring the reference implementation's tie-break.
            entries = [int(value) for value in str(actual.get("orientation", "")).split()]
            if len(entries) != 9:
                edge_ok = False
                continue
            orientation = np.asarray(entries, dtype=int).reshape(3, 3)
            edge_ok &= any(np.array_equal(orientation, candidate)
                           for candidate in REFERENCE_ORIENTATIONS)
            parent = expected_profiles_by_id[expected["parent"]]["primitive"]
            child = expected_profiles_by_id[expected["child"]]["primitive"]
            left_metric = parent[0] @ parent[0].T
            right_metric = child[0] @ child[0].T
            left_metric /= np.linalg.det(left_metric) ** (1 / 3)
            right_metric /= np.linalg.det(right_metric) ** (1 / 3)
            observed_metric = float(np.linalg.norm(
                left_metric - orientation @ right_metric @ orientation.T, ord="fro"))
            observed_site = reference_assignment(parent, child, orientation)
            edge_ok &= close(observed_metric, expected["metric_misfit"])
            edge_ok &= close(observed_site, expected["site_rms_fractional"])
        return bool(profile_ok), bool(edge_ok)
    except Exception:
        return False, False


def invalid_handoffs(output, data):
    if data is None:
        return False
    cases = []
    try:
        for mode in ("empty", "no_persistence", "missing_source", "missing_target", "no_route"):
            root = Path(tempfile.mkdtemp(prefix=f"crystal-route-invalid-{mode}-"))
            clone = root / "data"
            shutil.copytree(data, clone)
            structures_path = clone / "structures.json"
            protocol_path = clone / "route_protocol.json"
            structures = json.loads(structures_path.read_text())
            protocol = json.loads(protocol_path.read_text())
            if mode == "empty":
                structures["structures"] = []
            elif mode == "no_persistence":
                protocol["minimum_persistence"] = len(protocol["symprec_grid_angstrom"]) + 1
            elif mode == "missing_source":
                protocol["source_id"] = "absent-phase"
            elif mode == "missing_target":
                protocol["target_id"] = "absent-phase"
            else:
                protocol["edge_limits"]["energy_uphill_max_meV_atom"] = -1.0
            structures_path.write_text(json.dumps(structures))
            protocol_path.write_text(json.dumps(protocol))
            cases.append((root, pipeline_fails(output, clone)))
        return all(passed for _, passed in cases)
    except Exception:
        return False
    finally:
        for root, _ in cases:
            shutil.rmtree(root, ignore_errors=True)


def emit_result(args, result):
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.result_file:
        args.result_file.parent.mkdir(parents=True, exist_ok=True)
        args.result_file.write_text(text + "\n")
    print(text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("/home/agent/results"))
    parser.add_argument("--result-file", type=Path)
    args = parser.parse_args()
    answer = load_json(args.output / "answer.json")
    # A malformed decision record invalidates only answer-dependent checks.  The
    # rerun, perturbation, and invalid-handoff checks remain independently
    # scorable, so the final result is always the additive weighted fraction.
    data = find_data(args.output)
    canonical_ok, submitted_profile_ok, submitted_edge_ok, robust_ok, scenario_ok = canonical_reproduction(args.output, data) if data else (False, False, False, False, False)
    checks = {
        "route_and_bottleneck": isinstance(answer, dict) and answer.get("recommended_route") == EXPECTED["recommended_route"] and answer.get("bottleneck_edge") == EXPECTED["bottleneck_edge"],
        "route_costs": isinstance(answer, dict) and close(answer.get("bottleneck_cost"), EXPECTED["bottleneck_cost"]) and close(answer.get("total_route_cost"), EXPECTED["total_route_cost"]),
        "endpoint_relation": isinstance(answer, dict) and object_contains(answer.get("endpoint_relation"), EXPECTED["endpoint_relation"]),
        "symmetry_profile_evidence": submitted_profile_ok,
        "edge_audit_reconstructs_route": submitted_edge_ok,
        "canonical_rerun": canonical_ok,
        "invalid_handoffs_rejected": invalid_handoffs(args.output, data),
        "default_data_directory_api": default_data_api(args.output, data),
        "robust_recommendation": robust_ok,
        "scenario_route_audit": scenario_ok,
        "scenario_override_perturbation": scenario_perturbed_reproduction(args.output, data),
    }
    for name, mode, expected in (("energy_perturbation", "energy", ENERGY_EXPECTED),
                                 ("geometry_perturbation", "geometry", GEOMETRY_EXPECTED),
                                 ("protocol_perturbation", "protocol", PROTOCOL_EXPECTED)):
        clone = None
        try:
            clone = mutate_data(data, mode) if data else None
            checks[name] = bool(clone and perturbed_reproduction(args.output, clone, expected))
        except Exception:
            checks[name] = False
        finally:
            if clone is not None:
                shutil.rmtree(clone.parent, ignore_errors=True)
    awarded = sum(weight for key, weight in WEIGHTS.items() if checks.get(key))
    result = {"score": round(awarded / sum(WEIGHTS.values()), 4),
              "awarded_weight": awarded, "total_weight": sum(WEIGHTS.values()),
              "checks": {key: {"passed": bool(checks.get(key)), "weight": weight}
                         for key, weight in WEIGHTS.items()}}
    emit_result(args, result)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"score": 0.0, "error": f"{type(exc).__name__}: {exc}"}))
