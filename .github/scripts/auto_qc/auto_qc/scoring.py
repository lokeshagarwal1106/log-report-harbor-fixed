from __future__ import annotations

from typing import Iterable, Literal

Verdict = Literal["APPROVE", "NEEDS_REVIEW", "REJECT", "SKIPPED", "ERROR"]

REJECT_BAND = 5
APPROVE_BAND = 7.0

def compute_verdict(
    dimensions: Iterable["DimensionScore"],  # noqa: F821
    *,
    reject_band: int = REJECT_BAND,
    approve_band: float = APPROVE_BAND,
) -> tuple[Verdict, float]:
    """REJECT on any critical dim <= reject_band; NEEDS_REVIEW on any dim <="""
    dims = list(dimensions)
    if not dims:
        return "ERROR", 0.0
    mean = sum(d.score for d in dims) / len(dims)
    if any(d.critical and d.score <= reject_band for d in dims):
        return "REJECT", mean
    if any(d.score <= reject_band for d in dims) or mean < approve_band:
        return "NEEDS_REVIEW", mean
    return "APPROVE", mean
