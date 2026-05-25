from __future__ import annotations

from ..base import Layer
from .error_diagnosis_instruction import ErrorDiagnosisInstructionJudge
from .instruction_qc import InstructionQc
from .instruction_static import InstructionStatic
from .literature_synthesis_instruction import LiteratureSynthesisInstructionJudge
from .tool_orchestration_instruction import ToolOrchestrationInstructionJudge

INSTRUCTION_LAYERS: list[type[Layer]] = [
    InstructionStatic,
    InstructionQc,
    LiteratureSynthesisInstructionJudge,
    ToolOrchestrationInstructionJudge,
    ErrorDiagnosisInstructionJudge,
]

__all__ = [
    "ErrorDiagnosisInstructionJudge",
    "INSTRUCTION_LAYERS",
    "InstructionQc",
    "InstructionStatic",
    "LiteratureSynthesisInstructionJudge",
    "ToolOrchestrationInstructionJudge",
]
