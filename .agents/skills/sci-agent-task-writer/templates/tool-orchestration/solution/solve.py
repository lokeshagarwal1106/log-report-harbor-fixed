"""Deterministic oracle for {{TASK_NAME}} (Tool Orchestration).

Runs the FULL reference workflow offline against data/ and writes
solution/answer.json. QC runs this script with networking DISABLED, twice, and
compares the two answer.json outputs — so it must not import a network library or
make a live call, and must be seeded with no wall-clock dependence. Every value in
answer.json is produced by replaying the workflow, never typed by hand.

Do not hide the workflow inside one opaque helper: keep the stages separate so
each handoff is auditable.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SEED = 12345
SOLUTION_DIR = Path(__file__).resolve().parent
_LOCAL_DATA = SOLUTION_DIR.parent / "environment" / "data"
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else _LOCAL_DATA


def load_input(name: str) -> dict:
    """Load a workflow input from DATA_DIR. Every input the workflow needs is local."""
    return json.loads((DATA_DIR / name).read_text())


def stage_1_select() -> dict:
    """Stage 1: run the first tool over its inputs; return what stage 2 needs.

    Its output must be LOAD-BEARING: if this stage is skipped or mis-parameterized,
    the final answer must come out demonstrably wrong. Otherwise the stage is
    decoration and the task is not Tool Orchestration.
    """
    raise NotImplementedError


def stage_2_normalize(stage_1_output: dict) -> dict:
    """Stage 2: normalize IDs / units from stage 1 into the downstream schema."""
    raise NotImplementedError


def stage_3_analyze(stage_2_output: dict) -> dict:
    """Stage 3: run the analysis tool on the normalized record; return results."""
    raise NotImplementedError


def build_answer() -> dict:
    s1 = stage_1_fetch()
    s2 = stage_2_normalize(s1)
    s3 = stage_3_analyze(s2)
    return {
        "workflow_status": "completed",
        "tools_used": [
            {
                "name": "<tool>",
                "version": None,
                "role": "input_fetch",
                "fallback_used": False,
            }
        ],
        "workflow_steps": [
            {
                "step_id": "S1",
                "tool": "<tool>",
                "inputs": [],
                "outputs": [],
                "key_parameters": {},
                "validation": "",
            }
        ],
        "primary_results": {},
        "intermediate_checks": {},
        "quality_controls": {},
        "limitations": [],
    }


def main() -> None:
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION_DIR
    results.mkdir(parents=True, exist_ok=True)
    answer = build_answer()
    (results / "answer.json").write_text(json.dumps(answer, indent=2))
    # Also write the intermediate handoff artifacts the agent must produce
    # (fetched records, normalized tables, per-stage logs) so the reference
    # workflow is auditable stage by stage.


if __name__ == "__main__":
    main()
