#!/usr/bin/env python3
"""Structural checks for CHEM-2026-001.

Verifies the agent produced the required files, the report meets the
minimum word count, contains the four required section headings in order,
and the figure PNG is non-empty.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


REQUIRED_FILES = [
    "code/spin_mint_pipeline.py",
    "figures/energy_drift.png",
    "report.md",
    "answer.json",
]

REQUIRED_SECTIONS = ["Context", "Methods", "Results", "Discussion"]
REPORT_WORD_COUNT_MIN = 1200
FIGURE_MIN_SIZE_BYTES = 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    root = Path(args.output)
    checks: dict[str, bool] = {}
    details: dict[str, object] = {}

    for rel in REQUIRED_FILES:
        checks[f"exists__{rel}"] = (root / rel).exists()

    # tests/ deliverable: must exist as a directory with at least one .py file
    # (per instruction.md §4: "At least 2 self-tests")
    tests_dir = root / "tests"
    if tests_dir.is_dir():
        test_py_files = list(tests_dir.glob("*.py"))
        details["tests_py_count"] = len(test_py_files)
        checks["tests_dir_has_python_files"] = len(test_py_files) >= 1
    else:
        details["tests_py_count"] = 0
        checks["tests_dir_has_python_files"] = False

    report = root / "report.md"
    if report.exists():
        text = report.read_text(errors="replace")
        body = re.sub(r"```.*?```", "", text, flags=re.DOTALL)  # strip code fences
        words = re.findall(r"\S+", body)
        details["report_word_count"] = len(words)
        checks["report_meets_min_word_count"] = len(words) >= REPORT_WORD_COUNT_MIN

        # Section headings must appear in order; accept any heading level.
        heading_pattern = re.compile(r"^\s*#+\s*([A-Za-z][A-Za-z \-/&]*)\s*$", re.MULTILINE)
        headings = [h.strip() for h in heading_pattern.findall(text)]
        pos = 0
        order_ok = True
        for required in REQUIRED_SECTIONS:
            try:
                pos = next(
                    i for i in range(pos, len(headings)) if required.lower() in headings[i].lower()
                )
                pos += 1
            except StopIteration:
                order_ok = False
                break
        checks["sections_in_order"] = order_ok
        details["headings_found"] = headings
    else:
        checks["report_meets_min_word_count"] = False
        checks["sections_in_order"] = False

    fig = root / "figures" / "energy_drift.png"
    if fig.exists():
        size = fig.stat().st_size
        details["figure_size_bytes"] = size
        checks["figure_valid_png"] = (
            size >= FIGURE_MIN_SIZE_BYTES and fig.read_bytes()[:8] == PNG_HEADER
        )
    else:
        checks["figure_valid_png"] = False

    answer = root / "answer.json"
    if answer.exists():
        try:
            payload = json.loads(answer.read_text())
            checks["answer_json_has_required_keys"] = (
                isinstance(payload, dict)
                and "Q" in payload
                and "H0" in payload
                and "D_symplectic" in payload
                and "D_angle" in payload
            )
        except Exception:
            checks["answer_json_has_required_keys"] = False
    else:
        checks["answer_json_has_required_keys"] = False

    total = len(checks)
    passing = sum(1 for v in checks.values() if v)
    score = passing / total if total else 0.0

    out = {
        "score": round(score, 4),
        "passing": passing,
        "total": total,
        "checks": checks,
        "details": details,
    }
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
