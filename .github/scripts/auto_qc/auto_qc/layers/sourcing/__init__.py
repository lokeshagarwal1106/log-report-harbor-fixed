from __future__ import annotations

from ..base import Layer
from .source_screeners import (
    DatasetScreener,
    ExpertScreener,
    GithubScreener,
    PaperScreener,
)
from .sourcing_static import SourcingStatic

SOURCING_LAYERS: list[type[Layer]] = [
    SourcingStatic,
    PaperScreener,
    DatasetScreener,
    GithubScreener,
    ExpertScreener,
]

__all__ = [
    "DatasetScreener",
    "ExpertScreener",
    "GithubScreener",
    "PaperScreener",
    "SOURCING_LAYERS",
    "SourcingStatic",
]
