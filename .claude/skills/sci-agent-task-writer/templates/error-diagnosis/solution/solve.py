"""Deterministic oracle for {{TASK_NAME}} (Error Diagnosis).

Represents the PATCHED reference behavior of the broken project and writes
solution/answer.json. Must be fully deterministic: fixed seed, no wall clock,
no network. Every expected HIDDEN_CASES value in tests/check_programmatic.py is generated from this
script, never typed by hand.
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
BROKEN_PROJECT = DATA_DIR / "broken_project"


def patched_run() -> dict:
    """Run the project with the reference patch applied.

    Reproduces what data/broken_project/ computes once the injected bug is
    fixed, on both the visible reproduction inputs and the held-out HIDDEN_CASES inputs.
    """
    rng = np.random.default_rng(SEED)
    raise NotImplementedError


def build_answer() -> dict:
    results = patched_run()
    return {
        "bug_file": "{{BUG_FILE}}",
        "bug_location": "{{BUG_LOCATION}}",
        "root_cause_summary": "{{ROOT_CAUSE_SUMMARY}}",
        "affected_functions": ["{{AFFECTED_FUNCTION}}"],
        "bug_type": "indexing|orientation|unit_conversion|statistical_formula|parser|sparse_access|numerical_stability|data_alignment|other",
        "symptom_reproduced": True,
        "broken_reproduction_command": "{{REPRODUCTION_COMMAND}}",
        "patch_summary": "{{PATCH_SUMMARY}}",
        "changed_files": ["{{CHANGED_FILE}}"],
        "visible_tests_before": "fail",
        "visible_tests_after": "pass",
        "hidden_generalization_claim": "{{HIDDEN_GENERALIZATION_CLAIM}}",
        "scientific_impact": "{{SCIENTIFIC_IMPACT}}",
        "fixed": True,
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
