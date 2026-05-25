from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "TO1_genuine_orchestration_required",
    "TO2_multi_stage_workflow",
    "TO3_approved_api_surface_only",
    "TO4_live_api_fallback_present",
    "TO5_handoff_specs_defined",
    "TO6_workflow_described_without_solving",
    "TO7_intermediate_validation_required",
    "TO8_no_benchmark_private_mcp",
)
_CRITICAL: frozenset[str] = frozenset({
    "TO1_genuine_orchestration_required",
    "TO2_multi_stage_workflow",
    "TO3_approved_api_surface_only",
    "TO4_live_api_fallback_present",
    "TO8_no_benchmark_private_mcp",
})

class ToolOrchestrationInstructionJudge(LlmJudgeLayer):
    layer_name = "tool_orchestration_instruction"
    stage = "instruction"
    execution_phase = 4
    prompt_filename = "tool_orchestration.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "tool_orchestration":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'tool_orchestration'",
            )
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        # Include solve.py so the judge can see whether the reference
        solve_py = inputs.solution_files.get("solution/solve.py", "(absent)")
        data_listing = "\n".join(f"  - {p}" for p in inputs.data_inventory) or "  (empty)"
        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== browsing_sources.md ===\n"
            f"{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"=== golden_solution.md ===\n"
            f"{inputs.golden_solution_text or '(absent)'}\n\n"
            f"=== solution/solve.py (reference workflow) ===\n```python\n{solve_py}\n```\n\n"
            f"=== data/ inventory ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
