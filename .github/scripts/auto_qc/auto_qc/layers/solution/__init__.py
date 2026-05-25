from __future__ import annotations

from ..base import Layer
from .solution_docker import SolutionDocker
from .solution_static import SolutionStatic
from .solution_template_check import SolutionTemplateCheck
from .solution_trajectory_match import SolutionTrajectoryMatch

SOLUTION_LAYERS: list[type[Layer]] = [
    SolutionStatic,
    SolutionDocker,
    SolutionTemplateCheck,
    SolutionTrajectoryMatch,
]

__all__ = [
    "SOLUTION_LAYERS",
    "SolutionDocker",
    "SolutionStatic",
    "SolutionTemplateCheck",
    "SolutionTrajectoryMatch",
]
