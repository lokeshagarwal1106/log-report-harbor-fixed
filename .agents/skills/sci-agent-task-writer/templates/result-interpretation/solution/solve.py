"""Deterministic oracle for {{TASK_NAME}} (Result Interpretation).

Runs the bounded calculations against the precomputed artifacts in data/ and
writes solution/answer.json. Must be fully deterministic: fixed seed, no wall
clock, no network. Every expected HIDDEN_CASES value in tests/check_programmatic.py is generated from
this script, never typed by hand.

Output figures are OPTIONAL (solution/figures/*.png); input figures live in data/ and
are interpreted, not recreated.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import scipy.stats

SEED = 12345
SOLUTION_DIR = Path(__file__).resolve().parent
_LOCAL_DATA = SOLUTION_DIR.parent / "environment" / "data"
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else _LOCAL_DATA


def compute_bounded_stats() -> dict:
    """Bounded calculations named in instruction.md, from the artifacts in DATA_DIR."""
    rng = np.random.default_rng(SEED)
    raise NotImplementedError


def build_answer() -> dict:
    stats = compute_bounded_stats()
    return {
        "primary_conclusion": "{{ONE_SENTENCE_CONCLUSION}}",
        "claim_verdict": "supported",
        "key_effects": {
            "{{EFFECT_NAME}}": {
                "estimate": 0.0,
                "interval_low": 0.0,
                "interval_high": 0.0,
                "units": "{{UNITS}}",
                "practical_interpretation": "{{WHAT_THE_EFFECT_MEANS_IN_PRACTICE}}",
            }
        },
        "strongest_evidence": [
            {
                "source_artifact": "data/{{FILE}}",
                "computed_value": "{{STATISTIC_AND_VALUE}}",
                "interpretation": "{{WHY_THIS_SUPPORTS_THE_VERDICT}}",
            }
        ],
        "uncertainty_checks": {
            "statistical_uncertainty": "{{CI_OR_VARIABILITY_STATEMENT}}",
            "sensitivity_or_robustness": "{{ROBUSTNESS_CHECK_RESULT}}",
            "scope_limit": "{{CONDITIONS_THE_RESULTS_DO_NOT_COVER}}",
        },
        "alternative_explanations": ["{{CONFOUNDER_OR_ALTERNATIVE}}"],
        "main_limitation": "{{EVIDENCE_TIED_LIMITATION}}",
        "recommended_follow_up": ["{{CONCRETE_NEXT_CHECK}}"],
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
