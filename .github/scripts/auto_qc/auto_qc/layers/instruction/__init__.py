from __future__ import annotations

from ..base import Layer
from .code_generation_instruction import CodeGenerationInstructionJudge
from .error_diagnosis_instruction import ErrorDiagnosisInstructionJudge
from .hypothesis_validation_instruction import HypothesisValidationInstructionJudge
from .instruction_qc import InstructionQc
from .instruction_static import InstructionStatic
from .literature_synthesis_instruction import LiteratureSynthesisInstructionJudge
from .result_interpretation_instruction import ResultInterpretationInstructionJudge
from .tool_orchestration_instruction import ToolOrchestrationInstructionJudge

INSTRUCTION_LAYERS: list[type[Layer]] = [
    InstructionStatic,
    InstructionQc,
    LiteratureSynthesisInstructionJudge,
    ToolOrchestrationInstructionJudge,
    ErrorDiagnosisInstructionJudge,
    CodeGenerationInstructionJudge,
    HypothesisValidationInstructionJudge,
    ResultInterpretationInstructionJudge,
]

__all__ = [
    "CodeGenerationInstructionJudge",
    "ErrorDiagnosisInstructionJudge",
    "HypothesisValidationInstructionJudge",
    "INSTRUCTION_LAYERS",
    "InstructionQc",
    "InstructionStatic",
    "LiteratureSynthesisInstructionJudge",
    "ResultInterpretationInstructionJudge",
    "ToolOrchestrationInstructionJudge",
]
