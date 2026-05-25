from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "EV1_verifier_executes_patched_artifact",
    "EV2_hidden_generalization_case_present",
    "EV3_no_exact_line_or_patch_text_scoring",
    "EV4_no_credit_for_plausible_report_alone",
    "EV5_rubric_grades_root_cause_reasoning",
    "EV6_answer_json_schema_validated",
)
_CRITICAL: frozenset[str] = frozenset({
    "EV1_verifier_executes_patched_artifact",
    "EV2_hidden_generalization_case_present",
    "EV3_no_exact_line_or_patch_text_scoring",
})

def _read(text: str | None, limit: int = 60_000) -> str:
    if text is None:
        return "(absent)"
    if len(text) > limit:
        return text[:limit] + f"\n[... truncated; original {len(text)} chars]"
    return text

class ErrorDiagnosisVerifierJudge(LlmJudgeLayer):
    layer_name = "error_diagnosis_verifier"
    stage = "tests"
    execution_phase = 4
    prompt_filename = "error_diagnosis.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "error_diagnosis":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'error_diagnosis'",
            )
        if not inputs.tests_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="tests/ absent or empty",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        tf = inputs.tests_files
        solve_py = inputs.solution_files.get("solution/solve.py")
        return "\n".join([
            "## instruction.md",
            f"<instruction>\n{_read(inputs.instruction_text)}\n</instruction>",
            "",
            "## task.toml",
            f"<task_toml>\n{_read(inputs.task_toml_text)}\n</task_toml>",
            "",
            "## golden_solution.md (reviewer-only: expected diagnostic path)",
            f"<golden>\n{_read(inputs.golden_solution_text)}\n</golden>",
            "",
            "## solution/solve.py (reference patch)",
            f"<solve_py>\n{_read(solve_py)}\n</solve_py>",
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
            "## tests/llm_judge.py",
            f"<llm_judge>\n{_read(tf.get('tests/llm_judge.py'), limit=20_000)}\n</llm_judge>",
            "",
            "## tests/rubric.json",
            f"<rubric>\n{_read(tf.get('tests/rubric.json'), limit=30_000)}\n</rubric>",
            "",
            "Now produce the JSON output as specified in the system prompt.",
        ])

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
