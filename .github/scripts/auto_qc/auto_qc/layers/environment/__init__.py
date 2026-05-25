from __future__ import annotations

from ..base import Layer
from .environment_docker import EnvironmentDocker
from .environment_static import EnvironmentStatic

ENVIRONMENT_LAYERS: list[type[Layer]] = [
    EnvironmentStatic,
    EnvironmentDocker,
]

__all__ = [
    "ENVIRONMENT_LAYERS",
    "EnvironmentDocker",
    "EnvironmentStatic",
]
