from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "RI1_starts_from_provided_artifacts",
    "RI2_bounded_interpretive_calculations",
    "RI3_not_hypothesis_validation",
    "RI4_interpretation_questions_present",
    "RI5_limitations_and_followup_required",
    "RI6_figures_evidentiary",
    "RI7_no_broad_literature_search",
)
_CRITICAL: frozenset[str] = frozenset({
    "RI1_starts_from_provided_artifacts",
    "RI3_not_hypothesis_validation",
})

class ResultInterpretationInstructionJudge(LlmJudgeLayer):
    layer_name = "result_interpretation_instruction"
    stage = "instruction"
    execution_phase = 4
    prompt_filename = "result_interpretation.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "result_interpretation":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'result_interpretation'",
            )
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        data_listing = "\n".join(f"  - {p}" for p in inputs.data_inventory) or "  (empty)"
        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== browsing_sources.md ===\n"
            f"{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"=== golden_solution.md ===\n"
            f"{inputs.golden_solution_text or '(absent)'}\n\n"
            f"=== data/ inventory (should contain result artifacts: tables, "
            f"figures, model outputs) ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
