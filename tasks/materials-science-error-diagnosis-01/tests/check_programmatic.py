#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from pymatgen.core import Lattice, Structure


HIDDEN_CASES = (
    {
        "name": "orthorhombic_cross_shear",
        "lattice": ((4.2, 0, 0), (0, 5.1, 0), (0, 0, 6.4)),
        "species": ("Na", "Cl", "Na", "Cl"),
        "coords": ((0, 0, 0), (0.5, 0.5, 0.5), (0.23, 0.31, 0.41), (0.73, 0.81, 0.91)),
        "matrix": ((2, 1, 0), (0, 1, 0), (0, 0, 1)),
        "shift": (0.271, -0.163, 0.409),
        "strain": (1.0003, 0.9997, 1.0002),
        "stride": 3,
    },
    {
        "name": "hexagonal_mixed_plane",
        "lattice": ((3.08, 0, 0), (-1.54, 2.667358, 0), (0.22, -0.17, 5.04)),
        "species": ("Zn", "O", "Zn", "O"),
        "coords": ((0.333, 0.667, 0.001), (0.333, 0.667, 0.382), (0.667, 0.333, 0.501), (0.667, 0.333, 0.882)),
        "matrix": ((1, 1, 0), (0, 2, 1), (0, 0, 1)),
        "shift": (-0.397, 0.221, 0.083),
        "strain": (0.9996, 1.0004, 1.0001),
        "stride": 5,
    },
    {
        "name": "triclinic_negative_shear",
        "lattice": ((5.3, 0, 0), (1.2, 4.9, 0), (-0.7, 0.8, 6.1)),
        "species": ("K", "Ti", "O", "O", "O"),
        "coords": ((0.08, 0.14, 0.22), (0.51, 0.48, 0.49), (0.24, 0.63, 0.77), (0.76, 0.37, 0.23), (0.43, 0.91, 0.58)),
        "matrix": ((2, -1, 0), (1, 1, 0), (0, 0, 1)),
        "shift": (0.141, 0.313, -0.277),
        "strain": (1.0005, 1.0002, 0.9994),
        "stride": 7,
    },
    {
        "name": "monoclinic_yz_coupling",
        "lattice": ((5.7, 0, 0), (0, 6.2, 0), (1.4, 0, 7.8)),
        "species": ("Ca", "C", "O", "O", "O"),
        "coords": ((0.17, 0.29, 0.41), (0.51, 0.53, 0.49), (0.81, 0.17, 0.65), (0.35, 0.83, 0.19), (0.63, 0.71, 0.87)),
        "matrix": ((1, 0, 1), (0, 2, 0), (0, 1, 1)),
        "shift": (-0.119, -0.337, 0.245),
        "strain": (0.9998, 1.0005, 1.0003),
        "stride": 9,
    },
    {
        "name": "tetragonal_double_shear",
        "lattice": ((3.9, 0, 0), (0, 3.9, 0), (0, 0, 8.6)),
        "species": ("Ba", "Ti", "O", "O", "O"),
        "coords": ((0, 0, 0), (0.5, 0.5, 0.51), (0.5, 0.5, 0.02), (0.5, 0, 0.5), (0, 0.5, 0.5)),
        "matrix": ((2, 0, 1), (0, 1, 1), (0, 0, 1)),
        "shift": (0.333, -0.222, 0.111),
        "strain": (1.0001, 0.9995, 1.0006),
        "stride": 11,
    },
    {
        "name": "rhombohedral_determinant_three",
        "lattice": ((4.8, 0.2, 0.1), (0.3, 4.7, 0.2), (0.1, 0.4, 4.9)),
        "species": ("Li", "Nb", "O", "O", "O"),
        "coords": ((0.04, 0.08, 0.12), (0.48, 0.52, 0.56), (0.21, 0.67, 0.83), (0.79, 0.33, 0.17), (0.62, 0.14, 0.71)),
        "matrix": ((1, 1, 0), (-1, 2, 0), (0, 0, 1)),
        "shift": (-0.287, 0.193, 0.357),
        "strain": (1.0004, 0.9996, 1.0002),
        "stride": 13,
    },
    {
        "name": "large_index_oblique",
        "lattice": ((6.1, 0, 0), (0.9, 5.6, 0), (0.4, -0.6, 7.2)),
        "species": ("Sr", "Zr", "O", "O", "O"),
        "coords": ((0.02, 0.03, 0.04), (0.49, 0.51, 0.52), (0.26, 0.74, 0.61), (0.74, 0.26, 0.39), (0.58, 0.18, 0.86)),
        "matrix": ((2, 1, 1), (0, 1, 1), (0, 0, 1)),
        "shift": (0.419, 0.127, -0.301),
        "strain": (0.9997, 1.0003, 1.0005),
        "stride": 17,
    },
    {
        "name": "multi_species_determinant_four",
        "lattice": ((4.6, 0, 0), (1.1, 5.2, 0), (0.3, 0.7, 6.8)),
        "species": ("Li", "Mn", "Ni", "O", "O", "O", "O"),
        "coords": ((0.09, 0.13, 0.17), (0.41, 0.47, 0.53), (0.73, 0.79, 0.83), (0.19, 0.61, 0.37), (0.81, 0.39, 0.63), (0.57, 0.21, 0.91), (0.43, 0.89, 0.09)),
        "matrix": ((2, 1, 0), (0, 2, 1), (0, 0, 1)),
        "shift": (-0.173, 0.359, 0.227),
        "strain": (1.0002, 1.0006, 0.9995),
        "stride": 19,
    },
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe(fn):
    try:
        return bool(fn())
    except Exception:
        return False


def load_matcher(path):
    spec = importlib.util.spec_from_file_location("submitted_crystal_matcher", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def build_pair(case):
    primitive = Structure(
        Lattice(np.asarray(case["lattice"], dtype=float)),
        case["species"],
        np.asarray(case["coords"], dtype=float),
    )
    target = primitive.copy()
    matrix = np.asarray(case["matrix"], dtype=int)
    target.make_supercell(matrix)
    strained = np.asarray(target.lattice.matrix) * np.asarray(case["strain"])[:, None]
    target = Structure(Lattice(strained), target.species, target.frac_coords)
    target.translate_sites(
        list(range(len(target))), case["shift"], frac_coords=True, to_unit_cell=True
    )
    count = len(target)
    order = sorted(range(count), key=lambda idx: (idx * case["stride"]) % count)
    return Structure.from_sites([target[idx] for idx in order]), primitive


def evaluate_hidden(module, case):
    target, primitive = build_pair(case)
    matcher = module.StructureMatcher(
        ltol=0.08,
        stol=0.12,
        angle_tol=1.5,
        primitive_cell=False,
        scale=True,
        attempt_supercell=True,
        comparator=module.ElementComparator(),
    )
    fitted = matcher.fit(target, primitive, symmetric=True)
    rms = matcher.get_rms_dist(target, primitive)
    recovered = matcher.get_supercell_matrix(target, primitive)
    transformed = matcher.get_s2_like_s1(target, primitive)
    expected_matrix = np.asarray(case["matrix"], dtype=int)
    return {
        "fit": bool(fitted),
        "rms": rms,
        "recovered": recovered,
        "transformed": transformed,
        "target": target,
        "primitive": primitive,
        "expected_matrix": expected_matrix,
        "matcher": matcher,
    }


def case_passes(result):
    rms = result["rms"]
    recovered = result["recovered"]
    transformed = result["transformed"]
    target = result["target"]
    expected_matrix = result["expected_matrix"]
    recovered_matrix = None if recovered is None else np.asarray(recovered, dtype=float)
    recovered_integer = (
        recovered_matrix is not None
        and recovered_matrix.shape == (3, 3)
        and np.allclose(recovered_matrix, np.rint(recovered_matrix), atol=1e-10)
        and abs(round(np.linalg.det(recovered_matrix)))
        == abs(round(np.linalg.det(expected_matrix)))
    )
    return (
        result["fit"]
        and rms is not None
        and max(float(value) for value in rms) <= 1e-7
        and recovered_integer
        and transformed is not None
        and len(transformed) == len(target)
        and transformed.composition == target.composition
        and result["matcher"].fit(target, transformed, symmetric=True)
    )


def run_public(code_dir, destination):
    return subprocess.run(
        [sys.executable, str(code_dir / "reproduce.py"), "--json", str(destination)],
        cwd=code_dir,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def check(output):
    checks = []

    def add(name, passed, weight):
        checks.append({"name": name, "passed": safe(passed) if callable(passed) else bool(passed), "weight": float(weight)})

    data_project = Path("/home/agent/data/broken_project")
    if not data_project.is_dir():
        data_project = Path(__file__).resolve().parents[1] / "environment" / "data" / "broken_project"
    code_dir = output / "code"
    answer = {}
    try:
        answer = load_json(output / "answer.json")
    except Exception:
        pass
    add("answer_bug_type", lambda: answer.get("bug_type") == "orientation", 6)
    add("answer_fixed", lambda: answer.get("fixed") is True, 6)
    for filename in ("case_factory.py", "reproduce.py"):
        add(
            f"unchanged_{filename}",
            lambda filename=filename: sha256(code_dir / filename) == sha256(data_project / filename),
            4,
        )
    module = None
    try:
        module = load_matcher(code_dir / "crystal_matcher.py")
    except Exception:
        pass
    with tempfile.TemporaryDirectory() as temp:
        rerun_path = Path(temp) / "public.json"
        process = None
        try:
            process = run_public(code_dir, rerun_path)
        except Exception:
            pass
        add(
            "public_validation_current",
            lambda: rerun_path.is_file()
            and load_json(rerun_path) == load_json(output / "validation" / "public.json"),
            8,
        )
        add(
            "public_regression_behavior",
            lambda: (
                process is not None
                and process.returncode == 0
                and rerun_path.is_file()
                and
                load_json(rerun_path).get("all_fit") is True
                and load_json(rerun_path).get("all_transformations_complete") is True
                and len(load_json(rerun_path).get("cases", [])) == 2
            ),
            16,
        )
    hidden_results = {}
    if module is not None:
        for case in HIDDEN_CASES:
            try:
                hidden_results[case["name"]] = evaluate_hidden(module, case)
            except Exception:
                hidden_results[case["name"]] = None
    for case in HIDDEN_CASES:
        add(
            f"hidden_{case['name']}",
            lambda case=case: hidden_results.get(case["name"]) is not None
            and case_passes(hidden_results[case["name"]]),
            8,
        )
    diagonal = {
        **HIDDEN_CASES[0],
        "name": "diagonal_control",
        "matrix": ((2, 0, 0), (0, 2, 0), (0, 0, 1)),
    }
    add(
        "diagonal_control",
        lambda: module is not None and case_passes(evaluate_hidden(module, diagonal)),
        6,
    )
    unimodular = {
        **HIDDEN_CASES[2],
        "name": "unimodular_control",
        "matrix": ((1, 1, 0), (0, 1, 0), (0, 0, 1)),
    }
    add(
        "unimodular_basis_control",
        lambda: module is not None and case_passes(evaluate_hidden(module, unimodular)),
        6,
    )

    def chemistry_negative():
        result = evaluate_hidden(module, HIDDEN_CASES[1])
        target = result["target"].copy()
        target.replace(0, "Cu")
        return not result["matcher"].fit(target, result["primitive"], symmetric=True)

    add("chemistry_negative_control", lambda: module is not None and chemistry_negative(), 8)
    total = sum(item["weight"] for item in checks)
    score = sum(item["weight"] for item in checks if item["passed"]) / total
    return round(score, 4), checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("/home/agent/results"))
    parser.add_argument("--result-file", type=Path, default=Path("/tmp/eval/programmatic.json"))
    args = parser.parse_args()
    try:
        score, checks = check(args.output)
        payload = {"score": score, "checks": checks}
    except Exception as exc:
        payload = {"score": 0.0, "error": f"{type(exc).__name__}: {exc}"}
    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload))


if __name__ == "__main__":
    main()
