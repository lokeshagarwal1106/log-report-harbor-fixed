from __future__ import annotations

import argparse
import json
from pathlib import Path

from case_factory import PUBLIC_CASES, build_pair
from crystal_matcher import ElementComparator, StructureMatcher


def evaluate_case(case):
    target, primitive = build_pair(case)
    matcher = StructureMatcher(
        ltol=0.08,
        stol=0.12,
        angle_tol=1.5,
        primitive_cell=False,
        scale=True,
        attempt_supercell=True,
        comparator=ElementComparator(),
    )
    fitted = matcher.fit(target, primitive, symmetric=True)
    rms = matcher.get_rms_dist(target, primitive)
    transformed = matcher.get_s2_like_s1(target, primitive)
    matrix = matcher.get_supercell_matrix(target, primitive)
    return {
        "case": case.name,
        "fit": bool(fitted),
        "rms": None if rms is None else [float(value) for value in rms],
        "transformed_site_count": None if transformed is None else len(transformed),
        "expected_site_count": len(target),
        "matrix": None if matrix is None else matrix.astype(int).tolist(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    rows = [evaluate_case(case) for case in PUBLIC_CASES]
    payload = {
        "cases": rows,
        "all_fit": all(row["fit"] for row in rows),
        "all_transformations_complete": all(
            row["transformed_site_count"] == row["expected_site_count"] for row in rows
        ),
    }
    text = json.dumps(payload, indent=2, sort_keys=True)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    raise SystemExit(0 if payload["all_fit"] and payload["all_transformations_complete"] else 2)


if __name__ == "__main__":
    main()
