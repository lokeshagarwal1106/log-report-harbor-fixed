from __future__ import annotations

import json
import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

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

class RubricPreRefinementQc(LlmJudgeLayer):
    layer_name = "rubric_pre_refinement_qc"
    stage = "tests"
    execution_phase = 4
    prompt_filename = "rubric_pre_refinement_qc.md"

    dimension_ids: tuple[str, ...] = (
        "criterion_clarity",
        "category_distribution",
        "weight_calibration",
        "self_containment",
    )
    critical_dimensions: frozenset[str] = frozenset()  # Advisory

    def applicability(self, inputs: TaskInputs) -> Applies:
        if "tests/rubric.json" not in inputs.tests_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="tests/rubric.json absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        return (
            "## instruction.md\n"
            f"{inputs.instruction_text or '(absent)'}\n\n"
            "## tests/rubric.json (writer's draft)\n"
            f"```json\n{inputs.tests_files['tests/rubric.json']}\n```\n\n"
            "Produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        dims_block = parsed.get("dimensions") or {}
        out: list[DimensionScore] = []
        for dim_id in self.dimension_ids:
            block = dims_block.get(dim_id) or {}
            score = block.get("score")
            if not isinstance(score, (int, float)):
                score = 5
            rationale = (
                block.get("feedback") or block.get("reasoning") or ""
            )
            out.append(DimensionScore(
                id=dim_id,
                score=max(1, min(10, int(score))),
                rationale=str(rationale)[:4000],
                critical=False,
            ))
        return out
