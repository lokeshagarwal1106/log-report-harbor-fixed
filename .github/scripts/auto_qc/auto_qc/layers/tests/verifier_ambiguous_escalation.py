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

class VerifierAmbiguousEscalation(LlmJudgeLayer):
    layer_name = "verifier_ambiguous_escalation"
    stage = "tests"
    execution_phase = 4
    prompt_filename = "ambiguous_escalation.md"

    dimension_ids: tuple[str, ...] = (
        "score_cap_adjudication",
        "module_load_argv_adjudication",
    )
    critical_dimensions: frozenset[str] = frozenset({"score_cap_adjudication"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not any(
            p.startswith("tests/check_") and p.endswith(".py")
            for p in inputs.tests_files
        ):
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="no tests/check_*.py present",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        check_blocks = []
        for path, text in inputs.tests_files.items():
            if path.startswith("tests/check_") and path.endswith(".py"):
                check_blocks.append(f"--- {path} ---\n{text}")
        if "tests/llm_judge.py" in inputs.tests_files:
            check_blocks.append(
                f"--- tests/llm_judge.py ---\n{inputs.tests_files['tests/llm_judge.py']}"
            )
        return (
            "## verifier code under review\n\n"
            + "\n\n".join(check_blocks)
            + "\n\nProduce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        out: list[DimensionScore] = []
        for dim_id in self.dimension_ids:
            block = parsed.get(dim_id) or {}
            verdict = (block.get("verdict") or "").upper()
            # CLEAN = no issue, SUSPICIOUS = needs review, BUG = real bug
            score = {"CLEAN": 9, "SUSPICIOUS": 6, "BUG": 1}.get(verdict, 6)
            out.append(DimensionScore(
                id=dim_id,
                score=score,
                rationale=str(block.get("reasoning") or "")[:4000],
                critical=dim_id in self.critical_dimensions,
            ))
        return out
