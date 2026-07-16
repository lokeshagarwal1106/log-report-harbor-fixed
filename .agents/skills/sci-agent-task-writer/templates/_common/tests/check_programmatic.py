#!/usr/bin/env python3
"""Programmatic checker skeleton: agent values vs golden values.

GOLDEN holds values produced by running solution/solve.py at build time,
inlined because the verifier container has no solution/. Never type them by
hand. Fairness rules are in the skill's reference/graders.md: tolerances must
match the prompt, agent-chosen values are unscored unless they participate in a
substantive invariant or behavior check, and any scientifically valid approach
must pass.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

# Include only fields whose substantive correctness is graded. Do not add free-choice
# metadata merely to award credit for recording it.
GOLDEN: dict = {}
RTOL: float = 1e-6
ATOL: float = 1e-8

HIDDEN_CASES: list[dict] = []
# Held-out generalization cases (required for code_generation and
# error_diagnosis): inputs that differ from every example in the prompt,
# expected outputs baked from solve.py. They answer one question: did the
# agent solve the real problem, or memorize the visible case?

# Give every emitted check an explicit positive finite relative weight. Replace these
# examples with the task's real check names. The primary scientific answer/result/API
# behavior must carry more total weight than secondary diagnostics or consistency checks.
# A familiar 1-5 scale is convenient, but any positive finite relative weights are valid.
# Unequal additive weights are allowed. Do not add a conditional score cap, forced zero,
# early-return truncation, multiplicative penalty, or post-hoc override; each failed check
# must lose only its declared share of this normalized linear score.
CHECK_WEIGHTS: dict[str, float] = {
    # "primary_answer": 5.0,
    # "supporting_metric": 2.0,
    # "hidden_case_name": 3.0,
}


def _weight_for(name: str) -> float:
    if name not in CHECK_WEIGHTS:
        raise KeyError(f"CHECK_WEIGHTS has no entry for {name!r}")
    value = CHECK_WEIGHTS[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"weight for {name!r} must be numeric")
    weight = float(value)
    if not math.isfinite(weight) or weight <= 0.0:
        raise ValueError(f"weight for {name!r} must be positive and finite")
    return weight


def _safe_check(name: str, fn, *, weight: float) -> dict:
    """Run one check in isolation. Any exception scores only this check 0, never
    the whole checker. Wrap every component that imports or runs the agent's code
    with this so one crash cannot zero credit earned on independent checks."""
    try:
        return {"name": name, "passed": bool(fn()), "weight": weight, "detail": ""}
    except Exception as e:
        return {
            "name": name,
            "passed": False,
            "weight": weight,
            "detail": f"{type(e).__name__}: {e}",
        }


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
        ok = key in answer and close(answer[key], expected)
        checks.append({
            "name": key,
            "passed": bool(ok),
            "weight": _weight_for(key),
            "detail": "",
        })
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

        checks.append(_safe_check(name, run, weight=_weight_for(name)))
    total_weight = sum(float(c["weight"]) for c in checks)
    earned_weight = sum(float(c["weight"]) for c in checks if c["passed"])
    score = earned_weight / total_weight if total_weight else 0.0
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
