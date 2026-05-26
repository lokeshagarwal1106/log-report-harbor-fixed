from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "CG1_implementation_target_specific",
    "CG2_exact_api_contract",
    "CG3_deterministic_and_invalid_input_behavior",
    "CG4_self_tests_required",
    "CG5_answer_json_compact_and_deterministic",
    "CG6_report_not_literature_review",
    "CG7_figures_have_validation_value",
    "CG8_no_harness_boilerplate",
)
_CRITICAL: frozenset[str] = frozenset({
    "CG1_implementation_target_specific",
    "CG2_exact_api_contract",
    "CG8_no_harness_boilerplate",
})

class CodeGenerationInstructionJudge(LlmJudgeLayer):
    layer_name = "code_generation_instruction"
    stage = "instruction"
    execution_phase = 4
    prompt_filename = "code_generation.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "code_generation":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'code_generation'",
            )
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        solve_py = inputs.solution_files.get("solution/solve.py", "(absent)")
        data_listing = "\n".join(f"  - {p}" for p in inputs.data_inventory) or "  (empty)"
        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== browsing_sources.md ===\n"
            f"{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"=== golden_solution.md ===\n"
            f"{inputs.golden_solution_text or '(absent)'}\n\n"
            f"=== solution/solve.py (reference implementation) ===\n```python\n{solve_py}\n```\n\n"
            f"=== data/ inventory ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
