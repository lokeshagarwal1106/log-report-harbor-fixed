"""Deterministic oracle for {{TASK_NAME}} (Literature Synthesis).

Writes solution/answer.json and the REQUIRED synthesis figures. Must be fully
deterministic: fixed seed, no wall clock, no network. The extraction is the
writer's golden reading of the papers in data/; every structured value comes
from this script, never typed into answer.json by hand.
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


def extract_sources() -> list[dict]:
    """Golden per-paper extraction for the papers in DATA_DIR.

    Return one dict per paper matching the sources[] schema in instruction.md
    (source_id, title, year, venue_or_archive, methodology, dataset_or_corpus,
    dataset_assumptions, evaluation_protocol, key_findings, limitations).
    """
    raise NotImplementedError


def build_answer() -> dict:
    return {
        "sources": extract_sources(),
        "cross_source_findings": [
            {
                "finding_id": "F1",
                "claim": "{{CLAIM}}",
                "supporting_sources": ["P1", "P2"],
                "conflicting_sources": [],
                "evidence_type": "direct|cross_source_inference|extrapolation",
                "confidence": "high|medium|low",
            }
        ],
        "assumption_applicability": [
            {
                "assumption": "{{ASSUMPTION}}",
                "source_ids": ["P1"],
                "status": "directly_supported|cross_source_inferred|extrapolated|unsupported",
                "applicability_to_target": "{{APPLICABILITY}}",
                "risk_if_wrong": "{{RISK}}",
                "validation_needed": "{{VALIDATION}}",
            }
        ],
        "disagreements": [
            {
                "topic": "{{TOPIC}}",
                "sources": ["P1", "P2"],
                "nature_of_disagreement": "{{NATURE}}",
                "likely_reason": "different_dataset|different_metric|different_assumption|true_conflict|unclear",
                "synthesis_resolution": "{{RESOLUTION}}",
            }
        ],
        "gaps": ["{{GAP}}"],
        "recommended_next_validation": ["{{NEXT_VALIDATION}}"],
        "synthesis_conclusion": "{{CONCLUSION}}",
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))
    # REQUIRED: also generate the synthesis figures (*.png) into results/figures/,
    # built from the structured data in `answer`, e.g. an evidence map
    # (findings x sources), an assumption-transfer matrix (assumption status x
    # target applicability), and a disagreement map. No decorative diagrams.


if __name__ == "__main__":
    main()
