"""Deterministic oracle for {{TASK_NAME}} (Literature Synthesis).

Writes solution/answer.json and the required synthesis figures. Keep answer.json
to difficult final decisions; intermediate extraction may be used internally to
build evidence figures. Must be deterministic: fixed seed, no wall clock/network.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

SEED = 12345
SOLUTION_DIR = Path(__file__).resolve().parent
_LOCAL_DATA = SOLUTION_DIR.parent / "environment" / "data"  # holds the source PDFs (P1, P2, ...)
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else _LOCAL_DATA


def build_evidence() -> dict:
    """Return source-grounded intermediate evidence used for figures and report."""
    raise NotImplementedError


def build_answer() -> dict:
    return {
        "synthesis_verdict": "{{CONCLUSION}}",
        "subclaim_verdicts": {"{{CLAIM_ID}}": "supported|mixed|unsupported|indeterminate"},
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    evidence = build_evidence()
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))
    # REQUIRED: generate figures/*.png from `evidence` so they communicate the
    # source relationships used to justify `answer` without prescribing a layout.


if __name__ == "__main__":
    main()
