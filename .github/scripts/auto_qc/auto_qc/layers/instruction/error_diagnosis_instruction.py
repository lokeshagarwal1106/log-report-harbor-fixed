from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
    "ED1_symptom_without_root_cause",
    "ED2_reproducible_symptom_command",
    "ED3_bug_is_scientifically_meaningful",
    "ED4_diagnostic_scope_bounded",
    "ED5_allowed_disallowed_fixes_specified",
    "ED6_deliverables_include_patched_code_and_report",
    "ED7_no_upstream_replacement_shortcut",
)
_CRITICAL: frozenset[str] = frozenset({
    "ED1_symptom_without_root_cause",
    "ED2_reproducible_symptom_command",
    "ED3_bug_is_scientifically_meaningful",
    "ED7_no_upstream_replacement_shortcut",
})

class ErrorDiagnosisInstructionJudge(LlmJudgeLayer):
    layer_name = "error_diagnosis_instruction"
    stage = "instruction"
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
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        data_listing = "\n".join(f"  - {p}" for p in inputs.data_inventory) or "  (empty)"
        broken_present = any(
            "broken" in p.lower() for p in inputs.data_inventory
        )
        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== browsing_sources.md (reviewer-only: upstream provenance, "
            f"injected bug notes) ===\n"
            f"{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"=== golden_solution.md (reviewer-only: expected diagnostic "
            f"path) ===\n"
            f"{inputs.golden_solution_text or '(absent)'}\n\n"
            f"=== data/ inventory (broken_project sub-dir present: "
            f"{broken_present}) ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
