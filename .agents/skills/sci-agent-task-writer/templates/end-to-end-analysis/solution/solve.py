"""Deterministic oracle for {{TASK_NAME}} (End-to-end Analysis).

Runs the reference pipeline over solution/../data and writes solution/answer.json.
Must be fully deterministic: fixed seed, no wall clock, no network. Every value
in answer.json is produced by this script, never typed by hand. The pipeline
audit fields (counts, seed, baseline) must reflect the actual run so the grader
can confirm the pipeline was not hardcoded.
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
    including the pipeline audit counts.
    """
    rng = np.random.default_rng(SEED)
    _ = pd  # load inputs from DATA_DIR with pandas
    raise NotImplementedError


def build_answer() -> dict:
    r = reference_pipeline()
    return {
        "dataset_summary": {
            "n_input_records": r["n_input_records"],
            "n_input_samples": r["n_input_samples"],
            "n_features_initial": r["n_features_initial"],
            "primary_groups": r["primary_groups"],
            "unit_conventions": r["unit_conventions"],
        },
        "qc_summary": {
            "n_records_after_qc": r["n_records_after_qc"],
            "n_samples_after_qc": r["n_samples_after_qc"],
            "n_features_after_qc": r["n_features_after_qc"],
            "excluded_sample_ids": r["excluded_sample_ids"],
            "excluded_record_count_by_reason": r["excluded_record_count_by_reason"],
        },
        "analysis_summary": {
            "method_family": r["method_family"],
            "primary_metric_name": r["primary_metric_name"],
            "primary_metric_value": r["primary_metric_value"],
            "baseline_metric_value": r["baseline_metric_value"],
            "effect_size": r["effect_size"],
            "uncertainty_interval": r["uncertainty_interval"],
        },
        "top_results": r["top_results"],
        "validation_summary": {
            "validation_type": r["validation_type"],
            "passed": r["validation_passed"],
            "key_validation_metric": r["key_validation_metric"],
            "sensitivity_result": r["sensitivity_result"],
            "train_size": r["train_size"],
            "holdout_size": r["holdout_size"],
            "random_seed": SEED,
        },
        "figures": r["figures"],
        "conclusion": {
            "primary_finding": r["primary_finding"],
            "confidence": r["confidence"],
            "main_limitation": r["main_limitation"],
            "recommended_next_check": r["recommended_next_check"],
        },
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
