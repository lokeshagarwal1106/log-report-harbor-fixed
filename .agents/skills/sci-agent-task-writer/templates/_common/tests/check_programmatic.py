#!/usr/bin/env python3
"""Programmatic checker skeleton: agent values vs golden values.

GOLDEN holds values produced by running solution/solve.py at build time,
inlined because the verifier container has no solution/. Never type them by
hand. Fairness rules are in the skill's reference/graders.md: tolerances must
match the prompt, agent-chosen values are presence-checked only, and any
scientifically valid approach must pass.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

GOLDEN: dict = {}
RTOL: float = 1e-6
ATOL: float = 1e-8
RECORDED_ONLY: set[str] = set()

HIDDEN_CASES: list[dict] = []
# Held-out generalization cases (required for code_generation and
# error_diagnosis): inputs that differ from every example in the prompt,
# expected outputs baked from solve.py. They answer one question: did the
# agent solve the real problem, or memorize the visible case?


def _safe_check(name: str, fn) -> dict:
    """Run one check in isolation. Any exception scores only this check 0, never
    the whole checker. Wrap every component that imports or runs the agent's code
    with this so one crash cannot zero credit earned on independent checks."""
    try:
        return {"name": name, "passed": bool(fn()), "detail": ""}
    except Exception as e:
        return {"name": name, "passed": False, "detail": f"{type(e).__name__}: {e}"}


def close(a: object, b: object) -> bool:
    if isinstance(b, bool) or isinstance(b, str):
        return a == b
    if isinstance(b, (int, float)):
        return isinstance(a, (int, float)) and math.isclose(
            float(a), float(b), rel_tol=RTOL, abs_tol=ATOL
        )
    if isinstance(b, list):
        return (
            isinstance(a, list)
            and len(a) == len(b)
            and all(close(x, y) for x, y in zip(a, b))
        )
    if isinstance(b, dict):
        return isinstance(a, dict) and all(k in a and close(a[k], v) for k, v in b.items())
    return a == b


def check(results_dir: Path) -> tuple[float, list[dict]]:
    answer = json.loads((results_dir / "answer.json").read_text())
    checks: list[dict] = []
    for key, expected in GOLDEN.items():
        if key in RECORDED_ONLY:
            ok = key in answer
            detail = "presence only"
        else:
            ok = key in answer and close(answer[key], expected)
            detail = ""
        checks.append({"name": key, "passed": bool(ok), "detail": detail})
    for i, case in enumerate(HIDDEN_CASES):
        # Exercise the agent's work on this held-out case, isolated via _safe_check
        # so a crash on one case (or bad agent code) fails only this case.
        # code_generation: import the module from results_dir / "code" (e.g.
        #   importlib) and call the public entry point with case["inputs"].
        # error_diagnosis: run the patched project command (subprocess) with
        #   case["inputs"] and parse the output it produces.
        name = case.get("name", f"hidden_case_{i}")

        def run(case=case) -> bool:
            actual = None  # TODO: actual = run_entry_point(results_dir, case["inputs"])
            return close(actual, case["expected"])

        checks.append(_safe_check(name, run))
    passed = sum(1 for c in checks if c["passed"])
    score = passed / len(checks) if checks else 0.0
    return score, checks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, default=Path("/home/agent/results"))
    ap.add_argument("--result-file", type=Path, default=Path("/tmp/eval/programmatic.json"))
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
