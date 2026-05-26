from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "HV1_design_md_required_artifact",
    "HV2_controlled_verdict_validated",
    "HV3_numeric_metrics_within_tolerance",
    "HV4_reproducibility_check",
    "HV5_evidence_figures_validated",
    "HV6_rubric_grades_validation_design",
)
_CRITICAL: frozenset[str] = frozenset({
    "HV1_design_md_required_artifact",
    "HV2_controlled_verdict_validated",
})

def _read(text: str | None, limit: int = 60_000) -> str:
    if text is None:
        return "(absent)"
    if len(text) > limit:
        return text[:limit] + f"\n[... truncated; original {len(text)} chars]"
    return text

class HypothesisValidationVerifierJudge(LlmJudgeLayer):
    layer_name = "hypothesis_validation_verifier"
    stage = "tests"
    execution_phase = 4
    prompt_filename = "hypothesis_validation.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "hypothesis_validation":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'hypothesis_validation'",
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
            "## solution/solve.py (reference validation pipeline)",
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
