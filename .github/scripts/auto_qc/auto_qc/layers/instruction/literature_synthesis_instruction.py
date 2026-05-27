from __future__ import annotations

from ...inputs import TaskInputs
from .._json_parsing import parse_dimensions
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer
from ._prompt_dimensions import PromptDimensionContractMixin


class LiteratureSynthesisInstructionJudge(PromptDimensionContractMixin, LlmJudgeLayer):
    layer_name = "literature_synthesis_instruction"
    stage = "instruction"
    execution_phase = 4
    prompt_filename = "literature_synthesis.md"

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "literature_synthesis":
            return Applies(
                Applicability.HIDDEN,
                reason=f"task_type is {inputs.task_type!r}, not 'literature_synthesis'",
            )
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        pdfs = [p for p in inputs.data_inventory if p.lower().endswith(".pdf")]
        data_listing = "\n".join(f"  - {p}" for p in inputs.data_inventory) or "  (empty)"
        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== browsing_sources.md ===\n"
            f"{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"=== golden_solution.md ===\n"
            f"{inputs.golden_solution_text or '(absent)'}\n\n"
            f"=== data/ inventory ({len(pdfs)} PDFs) ===\n{data_listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

    def parse_response(self, raw: str) -> list[DimensionScore]:
        return parse_dimensions(raw, self.dimension_ids, self.critical_dimensions)
