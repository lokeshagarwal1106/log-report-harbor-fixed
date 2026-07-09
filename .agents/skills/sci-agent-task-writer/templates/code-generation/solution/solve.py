"""Deterministic oracle for {{TASK_NAME}} (Code Generation).

Writes solution/answer.json. Must be fully deterministic: fixed seed, no wall
clock, no network. Every expected HIDDEN_CASES value in tests/check_programmatic.py is generated from
this script, never typed by hand.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

SEED = 12345
SOLUTION_DIR = Path(__file__).resolve().parent
_LOCAL_DATA = SOLUTION_DIR.parent / "environment" / "data"
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else _LOCAL_DATA


def reference_implementation() -> dict:
    """Golden implementation of the public API specified in instruction.md."""
    rng = np.random.default_rng(SEED)
    raise NotImplementedError


def build_answer() -> dict:
    results = reference_implementation()
    return {
        "status": "completed",
        "implementation": {
            "module_path": "results/code/<module>.py",
            "entry_points": [
                {"name": "function_name", "signature": "function_name(...) -> ..."}
            ],
            "dependencies": ["numpy"],
            "random_seed": SEED,
        },
        "validation": {
            "self_tests_passed": True,
            "tolerances": {"absolute": 1e-08, "relative": 1e-06},
            "reference_cases": [],
            "invariants_checked": [],
        },
        "artifacts": {"tests": ["results/tests/test_<module>.py"], "figures": []},
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
