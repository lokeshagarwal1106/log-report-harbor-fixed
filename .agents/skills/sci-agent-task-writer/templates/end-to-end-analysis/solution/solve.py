"""Deterministic oracle for {{TASK_NAME}} (End-to-end Analysis).

Runs the reference pipeline over solution/../data and writes solution/answer.json.
Must be fully deterministic: fixed seed, no wall clock, no network. Every final
answer in answer.json is produced by this script, never typed by hand. Supporting
diagnostics belong in reproducible evidence artifacts rather than answer fields.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 12345
SOLUTION_DIR = Path(__file__).resolve().parent
_LOCAL_DATA = SOLUTION_DIR.parent / "environment" / "data"
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else _LOCAL_DATA


def reference_pipeline() -> dict:
    """Golden ingest -> clean -> transform -> analyze -> validate pipeline.

    Loads every file from DATA_DIR, applies QC, fits the analysis on a training
    split, and validates the primary result on held-out data. Returns the
    intermediate quantities that build_answer() reshapes into answer.json,
    including evidence used in the report and figures.
    """
    rng = np.random.default_rng(SEED)
    _ = pd  # load inputs from DATA_DIR with pandas
    raise NotImplementedError


def build_answer() -> dict:
    r = reference_pipeline()
    return {
        "primary_result": r["primary_result"],
        "verdict": r["verdict"],
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
