#!/usr/bin/env python3
"""Structural checker skeleton: file existence and shape only, no science.

Fill in the REQUIRED_* constants for this task. Fairness rules are in the
skill's reference/graders.md: do not fail on harmless extras, and malformed
agent output scores 0 without crashing.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REQUIRED_FILES: list[str] = ["answer.json", "report.md"]
REQUIRED_ANSWER_KEYS: list[str] = []
REQUIRED_REPORT_SECTIONS: list[str] = []
MIN_REPORT_WORDS: int = 0
REQUIRED_FIGURES: list[str] = []

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def check(results_dir: Path) -> tuple[float, list[dict]]:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    for rel in REQUIRED_FILES:
        add(f"exists:{rel}", (results_dir / rel).is_file())

    answer: dict = {}
    answer_path = results_dir / "answer.json"
    if answer_path.is_file():
        try:
            answer = json.loads(answer_path.read_text())
            add("answer.json parses", isinstance(answer, dict))
        except json.JSONDecodeError as e:
            add("answer.json parses", False, str(e))
    for key in REQUIRED_ANSWER_KEYS:
        add(f"answer key:{key}", key in answer)

    report_path = results_dir / "report.md"
    if report_path.is_file():
        text = report_path.read_text(errors="replace")
        for section in REQUIRED_REPORT_SECTIONS:
            add(f"report section:{section}", section.lower() in text.lower())
        if MIN_REPORT_WORDS:
            add(f"report >= {MIN_REPORT_WORDS} words", len(text.split()) >= MIN_REPORT_WORDS)

    for fig in REQUIRED_FIGURES:
        p = results_dir / "figures" / fig
        ok = p.is_file() and p.stat().st_size > 0 and p.read_bytes()[:8] == PNG_MAGIC
        add(f"figure:{fig}", ok)

    passed = sum(1 for c in checks if c["passed"])
    score = passed / len(checks) if checks else 1.0
    return score, checks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, default=Path("/home/agent/results"))
    ap.add_argument("--result-file", type=Path, default=Path("/tmp/eval/structural.json"))
    args = ap.parse_args()

    try:
        score, checks = check(args.output)
        result = {"score": round(score, 4), "checks": checks}
    except Exception as e:
        result = {"score": 0.0, "error": f"{type(e).__name__}: {e}"}

    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
