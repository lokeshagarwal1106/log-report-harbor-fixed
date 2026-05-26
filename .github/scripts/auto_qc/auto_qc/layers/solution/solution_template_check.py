from __future__ import annotations

import json
import re
from pathlib import Path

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

class SolutionTemplateCheck(LlmJudgeLayer):
    layer_name = "solution_template_check"
    stage = "solution"
    execution_phase = 4
    prompt_filename = "template_check.md"

    dimension_ids: tuple[str, ...] = ("template_quality",)
    critical_dimensions: frozenset[str] = frozenset({"template_quality"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        # Disabled: this check was designed to flag agent-visible scaffold
        # files that secretly contain the full solution. In the current task
        # layout, solution/code/ is part of the EXPERT'S golden reference
        # (not visible to the agent), so flagging it for "looking like a
        # full solution" is a guaranteed false positive — it IS the full
        # solution. Re-enable (and re-target to instruction-referenced
        # scaffold paths) once that pattern is actually in use.
        return Applies(
            Applicability.HIDDEN,
            reason="no agent-visible scaffold convention in current task layout",
        )

    def build_user_message(self, inputs: TaskInputs) -> str:
        solve_py = inputs.solution_files.get("solution/solve.py", "")
        pre_placed_blocks: list[str] = []
        for p in inputs.solution_inventory:
            if p.startswith("solution/code/") and p.endswith((".py", ".sh")):
                text = inputs.solution_files.get(p)
                if text is None:
                    full =  inputs.task_dir / p
                    text = full.read_text(encoding="utf-8", errors="replace") if full.is_file() else "(unreadable)"
                pre_placed_blocks.append(f"--- {p} ---\n{text}")
        return (
            "## solution/solve.py (the full reference implementation)\n"
            f"```python\n{solve_py}\n```\n\n"
            "## pre-placed starter code under solution/code/\n\n"
            + "\n\n".join(pre_placed_blocks)
            + "\n\nProduce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        verdict = (parsed.get("verdict") or "").upper()
        # APPROVE = template is correctly a skeleton; REJECT = full solution leaked
        score = {"APPROVE": 9, "NEEDS_REVIEW": 6, "REJECT": 1}.get(verdict, 1)
        return [DimensionScore(
            id="template_quality",
            score=score,
            rationale=str(parsed.get("reasoning") or "")[:4000],
            critical=True,
        )]
