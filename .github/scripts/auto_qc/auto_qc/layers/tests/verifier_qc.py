from __future__ import annotations

import json
import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "A_coverage_of_required_outputs",
    "B_no_duplicate_checks",
    "C_tolerance_reasonableness",
    "D_critical_checks_load_bearing",
    "E_calibrated_to_task_complexity",
    "F_within_task_scope",
    "G_golden_solution_passes",
    "H_determinism",
    "I_discriminating_power",
    "J_anchored_to_real_schema",
)
_CRITICAL: frozenset[str] = frozenset({
    "A_coverage_of_required_outputs",
    "C_tolerance_reasonableness",
    "G_golden_solution_passes",
    "J_anchored_to_real_schema",
})

# Max file char budget for prompt inlining. Verifier sources are small;
_FILE_CHAR_LIMIT = 60_000

def _read(text: str | None, limit: int = _FILE_CHAR_LIMIT) -> str:
    if text is None:
        return "(absent)"
    if len(text) > limit:
        return text[:limit] + f"\n\n... [truncated; original {len(text)} chars]"
    return text

def _extract_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object found in LLM response")
    return json.loads(text[start : end + 1])

class VerifierQc(LlmJudgeLayer):
    layer_name = "verifier_qc"
    stage = "tests"
    execution_phase = 4
    prompt_filename = "verifier_qc.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        # Verifier QC needs at least check_structural.py + test.sh present.
        has_struct = "tests/check_structural.py" in inputs.tests_files
        has_test_sh = "tests/test.sh" in inputs.tests_files
        if not (has_struct and has_test_sh):
            missing = []
            if not has_struct:
                missing.append("tests/check_structural.py")
            if not has_test_sh:
                missing.append("tests/test.sh")
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason=f"missing: {', '.join(missing)}",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        tf = inputs.tests_files
        return "\n".join([
            "# Task Context",
            "",
            "## instruction.md",
            f"<instruction>\n{_read(inputs.instruction_text)}\n</instruction>",
            "",
            "## task.toml",
            f"<task_toml>\n{_read(inputs.task_toml_text)}\n</task_toml>",
            "",
            "## golden_solution.md",
            f"<golden_solution>\n{_read(inputs.golden_solution_text)}\n</golden_solution>",
            "",
            "## solution/answer.json (concrete golden output the verifier should accept)",
            f"<solution_answer_json>\n{_read(inputs.solution_files.get('solution/answer.json'), limit=40_000)}\n</solution_answer_json>",
            "",
            "## tests/check_programmatic.py",
            f"<check_programmatic>\n{_read(tf.get('tests/check_programmatic.py'))}\n</check_programmatic>",
            "",
            "## tests/check_structural.py",
            f"<check_structural>\n{_read(tf.get('tests/check_structural.py'))}\n</check_structural>",
            "",
            "## tests/test.sh",
            f"<test_sh>\n{_read(tf.get('tests/test.sh'))}\n</test_sh>",
            "",
            "## tests/llm_judge.py (optional context — not the primary review target)",
            f"<llm_judge>\n{_read(tf.get('tests/llm_judge.py'), limit=20_000)}\n</llm_judge>",
            "",
            "Now produce the JSON output as specified.",
        ])

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        dims_block = parsed.get("dimensions") or {}
        out: list[DimensionScore] = []
        for dim_id in self.dimension_ids:
            block = dims_block.get(dim_id)
            if not isinstance(block, dict):
                # Try short-form keys (e.g. "A" instead of "A_coverage...").
                short = dim_id.split("_", 1)[0]
                block = dims_block.get(short)
            if not isinstance(block, dict):
                # Prefix match — LLM may have rephrased the suffix.
                prefix = dim_id.split("_", 1)[0] + "_"
                for key, val in dims_block.items():
                    if key.startswith(prefix) and isinstance(val, dict):
                        block = val
                        break
            if not isinstance(block, dict):
                # Missing dimension — score 1 with a placeholder rationale so
                out.append(DimensionScore(
                    id=dim_id,
                    score=1,
                    rationale=f"missing from LLM response",
                    critical=dim_id in self.critical_dimensions,
                ))
                continue
            score = block.get("score")
            if not isinstance(score, (int, float)):
                score = 1
            rationale = (
                block.get("reasoning") or block.get("rationale")
                or block.get("feedback") or ""
            )
            out.append(DimensionScore(
                id=dim_id,
                score=max(1, min(10, int(score))),
                rationale=str(rationale)[:4000],
                critical=dim_id in self.critical_dimensions,
            ))
        return out
