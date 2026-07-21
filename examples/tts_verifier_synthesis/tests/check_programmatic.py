#!/usr/bin/env python3
"""Deterministic scientific checks for the fixed TTS literature corpus.

The 20% programmatic component grades only closed, mechanically decidable
synthesis outputs disclosed in instruction.md: corpus identity, the per-paper
classification codes, and the cross-source verdict/count invariants. Source
attribution, prose quality, assumption auditing, and defensibility remain the
rubric judge's 80% responsibility.

No credit is awarded for file presence, parseability, headings, or image
validity; the canonical judge's artifact preflight owns those contracts.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Callable


# Expected closed-code classifications for the nine-paper fixed corpus. These
# values implement the codebook and source roles disclosed in instruction.md.
EXPECTED_PAPERS: dict[str, dict[str, object]] = {
    "P1": {"arxiv_id": "2602.01842", "method_code": 0, "compute_axis_code": 0,
           "bottleneck_code": 1, "readiness_position_code": 0},
    "P2": {"arxiv_id": "2604.06260", "method_code": 1, "compute_axis_code": 0,
           "bottleneck_code": 0, "readiness_position_code": 1},
    "P3": {"arxiv_id": "2601.22230", "method_code": 2, "compute_axis_code": 1,
           "bottleneck_code": 2, "readiness_position_code": 2},
    "P4": {"arxiv_id": "2601.22129", "method_code": 3, "compute_axis_code": 2,
           "bottleneck_code": 1, "readiness_position_code": 3},
    "P5": {"arxiv_id": "2602.02443", "method_code": 4, "compute_axis_code": 3,
           "bottleneck_code": 3, "readiness_position_code": 4},
    "P6": {"arxiv_id": "2603.03417", "method_code": 5, "compute_axis_code": 1,
           "bottleneck_code": 0, "readiness_position_code": 5},
    "P7": {"arxiv_id": "2604.16535", "method_code": 6, "compute_axis_code": 1,
           "bottleneck_code": 0, "readiness_position_code": 5},
    "P8": {"arxiv_id": "2605.10716", "method_code": 7, "compute_axis_code": 4,
           "bottleneck_code": 4, "readiness_position_code": 6},
    "P9": {"arxiv_id": "2605.10991", "method_code": 8, "compute_axis_code": 5,
           "bottleneck_code": 5, "readiness_position_code": 7},
}

# Relative scientific weights. The two central verdict fields jointly carry
# more weight than any secondary group, while every independent component keeps
# additive partial credit.
WEIGHTS: dict[str, float] = {
    "source_set_identity": 2.0,
    "method_classifications": 4.0,
    "compute_axis_classifications": 4.0,
    "bottleneck_classifications": 3.0,
    "readiness_classifications": 2.0,
    "dominant_scaling_axis": 3.0,
    "dominant_bottleneck": 3.0,
    "resolution_status": 5.0,
    "final_verdict": 5.0,
    "method_family_count": 1.0,
    "disagreement_axis_count": 2.0,
    "future_test_count": 2.0,
}
assert all(math.isfinite(weight) and weight > 0 for weight in WEIGHTS.values())


def _load_answer(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _exact_int(value: object, expected: int) -> bool:
    return type(value) is int and value == expected


def _unique_paper_rows(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = answer.get("papers")
    if not isinstance(rows, list):
        return {}
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("paper_id"), str):
            buckets.setdefault(row["paper_id"], []).append(row)
    return {
        paper_id: matches[0]
        for paper_id, matches in buckets.items()
        if len(matches) == 1
    }


def _fraction_matching(
    rows: dict[str, dict[str, Any]], field: str,
) -> float:
    passed = 0
    for paper_id, expected in EXPECTED_PAPERS.items():
        row = rows.get(paper_id, {})
        wanted = expected[field]
        observed = row.get(field)
        if isinstance(wanted, int):
            passed += int(_exact_int(observed, wanted))
        else:
            passed += int(observed == wanted)
    return passed / len(EXPECTED_PAPERS)


def _source_set_score(answer: dict[str, Any], rows: dict[str, dict[str, Any]]) -> float:
    papers = answer.get("papers")
    expected_order = list(EXPECTED_PAPERS)
    observed_order = (
        [row.get("paper_id") for row in papers]
        if isinstance(papers, list) and all(isinstance(row, dict) for row in papers)
        else []
    )
    facts = [
        _exact_int(answer.get("paper_count"), 9),
        answer.get("anchor_paper_id") == "P1",
        observed_order == expected_order,
        _fraction_matching(rows, "arxiv_id") == 1.0,
    ]
    return sum(facts) / len(facts)


def _summary(answer: dict[str, Any]) -> dict[str, Any]:
    value = answer.get("cross_source_summary")
    return value if isinstance(value, dict) else {}


def _exact_summary(summary: dict[str, Any], field: str, expected: int) -> float:
    return float(_exact_int(summary.get(field), expected))


def _at_least_summary(summary: dict[str, Any], field: str, minimum: int) -> float:
    value = summary.get(field)
    return float(type(value) is int and value >= minimum)


def evaluate(answer: dict[str, Any]) -> dict[str, object]:
    rows = _unique_paper_rows(answer)
    summary = _summary(answer)
    evaluators: dict[str, Callable[[], float]] = {
        "source_set_identity": lambda: _source_set_score(answer, rows),
        "method_classifications": lambda: _fraction_matching(rows, "method_code"),
        "compute_axis_classifications": lambda: _fraction_matching(rows, "compute_axis_code"),
        "bottleneck_classifications": lambda: _fraction_matching(rows, "bottleneck_code"),
        "readiness_classifications": lambda: _fraction_matching(rows, "readiness_position_code"),
        "dominant_scaling_axis": lambda: _exact_summary(summary, "dominant_scaling_axis_code", 1),
        "dominant_bottleneck": lambda: _exact_summary(summary, "dominant_bottleneck_code", 0),
        "resolution_status": lambda: _exact_summary(summary, "dominant_resolution_status_code", 1),
        "final_verdict": lambda: _exact_summary(summary, "final_verdict_code", 1),
        "method_family_count": lambda: _exact_summary(summary, "n_method_families", 9),
        "disagreement_axis_count": lambda: _at_least_summary(summary, "n_disagreement_axes", 5),
        "future_test_count": lambda: _at_least_summary(summary, "n_required_future_tests", 5),
    }

    checks: list[dict[str, object]] = []
    earned = 0.0
    total = sum(WEIGHTS.values())
    for name, evaluator in evaluators.items():
        try:
            component_score = evaluator()
        except Exception:
            component_score = 0.0
        weight = WEIGHTS[name]
        earned += weight * component_score
        checks.append({
            "name": name,
            "weight": weight,
            "score": round(component_score, 6),
            "passed": component_score == 1.0,
        })

    score = earned / total
    return {
        "score": round(score, 6),
        "passed": score == 1.0,
        "earned_weight": round(earned, 6),
        "total_weight": total,
        "checks": checks,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output", "--agent-output", dest="output",
        default="/home/agent/results",
    )
    parser.add_argument("--result-file", default="/tmp/eval/programmatic.json")
    args, _ = parser.parse_known_args()

    result = evaluate(_load_answer(Path(args.output) / "answer.json"))
    result_path = Path(args.result_file)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    result_path.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
