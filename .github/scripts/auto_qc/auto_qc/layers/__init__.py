from __future__ import annotations

from .base import (
    Applicability,
    Applies,
    CheckResult,
    DimensionScore,
    Layer,
    LayerResult,
    LlmJudgeLayer,
    ProgrammaticLayer,
)
from .environment import ENVIRONMENT_LAYERS
from .instruction import INSTRUCTION_LAYERS
from .integration import INTEGRATION_LAYERS
from .solution import SOLUTION_LAYERS
from .sourcing import SOURCING_LAYERS
from .tests import TESTS_LAYERS

LAYERS: list[type[Layer]] = [
    *SOURCING_LAYERS,
    *INSTRUCTION_LAYERS,
    *ENVIRONMENT_LAYERS,
    *SOLUTION_LAYERS,
    *TESTS_LAYERS,
    *INTEGRATION_LAYERS,
]

__all__ = [
    "Applicability",
    "Applies",
    "CheckResult",
    "DimensionScore",
    "ENVIRONMENT_LAYERS",
    "INSTRUCTION_LAYERS",
    "INTEGRATION_LAYERS",
    "LAYERS",
    "Layer",
    "LayerResult",
    "LlmJudgeLayer",
    "ProgrammaticLayer",
    "SOLUTION_LAYERS",
    "SOURCING_LAYERS",
    "TESTS_LAYERS",
]
