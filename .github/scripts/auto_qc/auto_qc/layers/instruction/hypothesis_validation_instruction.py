from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "HI1_hypothesis_provided_not_invented",
    "HI2_design_md_required",
    "HI3_controlled_verdict_vocabulary",
    "HI4_execution_or_simulation_required",
    "HI5_bounded_design_freedom",
    "HI6_evidence_figures_required",
    "HI7_uncertainty_appropriate_to_task",
    "HI8_source_grounding_bounded",
)
_CRITICAL: frozenset[str] = frozenset({
    "HI1_hypothesis_provided_not_invented",
    "HI2_design_md_required",
    "HI3_controlled_verdict_vocabulary",
    "HI4_execution_or_simulation_required",
})

class HypothesisValidationInstructionJudge(LlmJudgeLayer):
    layer_name = "hypothesis_validation_instruction"
    stage = "instruction"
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
            f"=== solution/solve.py (reference validation pipeline) ===\n```python\n{solve_py}\n```\n\n"
            f"=== data/ inventory ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
