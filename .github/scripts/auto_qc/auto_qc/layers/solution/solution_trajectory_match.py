from __future__ import annotations

import json
import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_TRAJECTORY_CHAR_CAP = 30_000

def _extract_json(text: str) -> dict | None:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None

class SolutionTrajectoryMatch(LlmJudgeLayer):
    layer_name = "solution_trajectory_match"
    stage = "solution"
    execution_phase = 4
    prompt_filename = "trajectory_match.md"

    dimension_ids: tuple[str, ...] = ("trajectory_matches_instruction",)
    critical_dimensions: frozenset[str] = frozenset({"trajectory_matches_instruction"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not (inputs.task_dir / "golden_trajectory.json").is_file():
            return Applies(
                Applicability.HIDDEN,
                reason="golden_trajectory.json not present (optional artifact)",
            )
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        traj_path = inputs.task_dir / "golden_trajectory.json"
        traj_text = traj_path.read_text(encoding="utf-8", errors="replace")
        if len(traj_text) > _TRAJECTORY_CHAR_CAP:
            traj_text = traj_text[:_TRAJECTORY_CHAR_CAP] + "\n[... truncated ...]"
        return (
            "## instruction.md (the task definition)\n"
            f"{inputs.instruction_text}\n\n"
            "## golden_trajectory.json (the recorded reference attempt)\n"
            f"```json\n{traj_text}\n```\n\n"
            "Produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        verdict = (parsed.get("verdict") or "").upper()
        # NEEDS_REVIEW > REJECT_BAND so critical-dim doesn't auto-REJECT.
        score = {"APPROVE": 9, "NEEDS_REVIEW": 6, "REJECT": 1}.get(verdict, 1)
        return [DimensionScore(
            id="trajectory_matches_instruction",
            score=score,
            rationale=str(parsed.get("reasoning") or "")[:4000],
            critical=True,
        )]
