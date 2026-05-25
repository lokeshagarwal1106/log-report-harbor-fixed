"""Pipeline stages. Each module exposes a `run(...)` returning `StageResult`.

The orchestrator iterates `ALL_STAGES` in order. Stage names are the on-disk
checkpoint suffixes: `rubric.after_<name>.json`.
"""
from __future__ import annotations

from . import (
    destack, destack_fixup, destack_collapse,
    validity, golden_recheck,
    graderability, dedup,
    overfit_check, artifact_grounding, golden_prune,
    alignment_polish,
    contradiction_check, contradiction_resolve, post_resolve_cleanup,
    grade_trajectories, calibrate,
)

# Ordered list of stage names. The orchestrator's --stop-after / --resume-from
# flags choose from this list, and the checkpoint files use these names.
ALL_STAGES: list[str] = [
    "destack",
    "destack_fixup",
    "destack_collapse",
    "validity",
    "golden_recheck",
    "graderability",
    "dedup",
    "overfit_check",
    "artifact_grounding",
    "golden_prune",
    "alignment_polish",
    "contradiction_check",
    "contradiction_resolve",
    "post_resolve_cleanup",
    "grade_trajectories",
    "calibrate",
]

# Stages that modify item counts (drops or splits) and need a weight rescale
# to preserve the expert's total. Everything else either rewrites in place or
# sets weights itself.
NORMALIZE_AFTER: frozenset = frozenset({
    "destack", "destack_fixup", "destack_collapse",
    "validity", "golden_recheck", "graderability", "dedup",
    "overfit_check", "golden_prune", "post_resolve_cleanup",
})

__all__ = [
    "destack", "destack_fixup", "destack_collapse",
    "validity", "golden_recheck",
    "graderability", "dedup",
    "overfit_check", "artifact_grounding", "golden_prune",
    "alignment_polish",
    "contradiction_check", "contradiction_resolve", "post_resolve_cleanup",
    "grade_trajectories", "calibrate",
    "ALL_STAGES", "NORMALIZE_AFTER",
]
