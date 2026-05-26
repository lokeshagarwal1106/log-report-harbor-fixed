from __future__ import annotations

__test__ = False  # pytest: do not collect this package

from ..base import Layer
from .code_generation_static import CodeGenerationStatic
from .code_generation_verifier import CodeGenerationVerifierJudge
from .error_diagnosis_static import ErrorDiagnosisStatic
from .error_diagnosis_verifier import ErrorDiagnosisVerifierJudge
from .hypothesis_validation_static import HypothesisValidationStatic
from .hypothesis_validation_verifier import HypothesisValidationVerifierJudge
from .literature_synthesis_static import LiteratureSynthesisStatic
from .literature_synthesis_verifier import LiteratureSynthesisVerifierJudge
from .result_interpretation_static import ResultInterpretationStatic
from .result_interpretation_verifier import ResultInterpretationVerifierJudge
from .rubric_pre_refinement_qc import RubricPreRefinementQc
from .rubric_structure import RubricStructure
from .tool_orchestration_static import ToolOrchestrationStatic
from .tool_orchestration_verifier import ToolOrchestrationVerifierJudge
from .verifier_ambiguous_escalation import VerifierAmbiguousEscalation
from .verifier_contract import VerifierContract
from .verifier_docker import VerifierDocker
from .verifier_qc import VerifierQc
from .verifier_static import VerifierStatic

TESTS_LAYERS: list[type[Layer]] = [
    # Universal programmatic
    RubricStructure,
    VerifierStatic,
    VerifierContract,
    VerifierDocker,
    # Task-type structural (programmatic)
    LiteratureSynthesisStatic,
    ToolOrchestrationStatic,
    ErrorDiagnosisStatic,
    CodeGenerationStatic,
    HypothesisValidationStatic,
    ResultInterpretationStatic,
    # Universal LLM
    VerifierQc,
    # Task-type LLM (verifier-side)
    LiteratureSynthesisVerifierJudge,
    ToolOrchestrationVerifierJudge,
    ErrorDiagnosisVerifierJudge,
    CodeGenerationVerifierJudge,
    HypothesisValidationVerifierJudge,
    ResultInterpretationVerifierJudge,
    # Universal LLM extras
    VerifierAmbiguousEscalation,
    RubricPreRefinementQc,
]

__all__ = [
    "CodeGenerationStatic",
    "CodeGenerationVerifierJudge",
    "ErrorDiagnosisStatic",
    "ErrorDiagnosisVerifierJudge",
    "HypothesisValidationStatic",
    "HypothesisValidationVerifierJudge",
    "LiteratureSynthesisStatic",
    "LiteratureSynthesisVerifierJudge",
    "ResultInterpretationStatic",
    "ResultInterpretationVerifierJudge",
    "RubricPreRefinementQc",
    "RubricStructure",
    "TESTS_LAYERS",
    "ToolOrchestrationStatic",
    "ToolOrchestrationVerifierJudge",
    "VerifierAmbiguousEscalation",
    "VerifierContract",
    "VerifierDocker",
    "VerifierQc",
    "VerifierStatic",
]
