"""Deterministic oracle for {{TASK_NAME}} (Hypothesis Validation).

Runs the golden validation and writes solution/answer.json. Must be fully
deterministic: fixed seed, no wall clock, no network. Every verdict, metric,
and interval in the answer is computed by this script, never typed by hand.
This script should also write the 1-3 required evidence figures into results/figures/
(effect estimate with uncertainty, baseline comparison, sensitivity curve),
where `results` is the output dir passed as argv[1] (see main()).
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


def run_validation() -> dict:
    """Execute the pre-registered validation from solution/design.md.

    Loads the data, computes the primary metric, the uncertainty interval,
    the controls or baselines, and the sensitivity checks. Preserve intermediate
    evidence for the report and figures; return the final verdicts for answer.json.
    """
    rng = np.random.default_rng(SEED)
    raise NotImplementedError


def build_answer() -> dict:
    results = run_validation()
    return {
        "hypothesis_verdict": results["hypothesis_verdict"],
        "subclaim_verdicts": results["subclaim_verdicts"],
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
