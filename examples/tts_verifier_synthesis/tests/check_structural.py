#!/usr/bin/env python3
"""Minimal objective artifact checks for the literature-synthesis deliverable.

Literature Synthesis structural scoring is all-or-nothing: this grader only
confirms that the required artifacts are present, parseable, and non-empty. It
does NOT judge content quality, source grounding, citation faithfulness, or any
scientific substance — the rubric / LLM judge owns all of that. The reward math
in test.sh awards the fixed 0.15 iff score == 1.0 (every required check passes).

Checks:
  - report.md exists and is readable non-empty text
  - answer.json exists and parses as JSON
  - each required figure exists and is non-empty (figures are required for tts)
  - each required code file exists and is non-empty (code ships with this task)

Never raises on missing/broken files: a failed check scores 0 and the run still
writes a result file. Invoked as:
    check_structural.py --output <dir> --result-file <path>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REQUIRED_FIGURES = [
    "figures/method_evidence_matrix.png",
    "figures/scaling_failure_map.png",
]
REQUIRED_CODE_FILES = [
    "code/build_synthesis.py",
]


def _exists_nonempty(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _readable_text(path: Path) -> bool:
    try:
        return path.is_file() and len(path.read_text(errors="strict").strip()) > 0
    except (OSError, UnicodeDecodeError):
        return False


def _parses_json(path: Path) -> bool:
    try:
        json.loads(path.read_text())
        return True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", "--agent-output", dest="output", default="/home/agent/results")
    ap.add_argument("--result-file", default="/tmp/eval/structural.json")
    args, _ = ap.parse_known_args()
    out = Path(args.output)

    checks: list[dict] = []

    def record(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    report_path = out / "report.md"
    record(
        "report_md_readable_text",
        _readable_text(report_path),
        f"{report_path} exists and is readable non-empty text",
    )

    answer_path = out / "answer.json"
    record(
        "answer_json_parses",
        _parses_json(answer_path),
        f"{answer_path} exists and parses as JSON",
    )

    for rel in REQUIRED_FIGURES:
        p = out / rel
        record(f"figure_present_{rel}", _exists_nonempty(p), f"{p} exists and is non-empty")

    for rel in REQUIRED_CODE_FILES:
        p = out / rel
        record(f"code_present_{rel}", _exists_nonempty(p), f"{p} exists and is non-empty")

    passed = sum(1 for c in checks if c["passed"])
    total = len(checks)
    score = 1.0 if passed == total else (passed / total if total else 0.0)

    result = {"score": score, "passed": passed == total, "checks": checks}
    rf = Path(args.result_file)
    rf.parent.mkdir(parents=True, exist_ok=True)
    rf.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
