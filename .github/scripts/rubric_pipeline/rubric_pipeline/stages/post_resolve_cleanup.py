"""Re-runs dedup + destack_collapse until stable; needed because contradiction_resolve and alignment_polish can create new duplicates."""
from __future__ import annotations

from .. import rubric
from ..models import RubricItem, StageResult
from . import dedup, destack_collapse

def run(items: list[RubricItem], *,
        max_passes: int = 2) -> StageResult:
    """Run dedup + destack_collapse repeatedly until stable or max_passes hit."""
    stats: dict = {
        "input": len(items), "output": 0,
        "passes_run": 0,
        "per_pass": [],
    }
    cur = items

    for p in range(1, max_passes + 1):
        pre = len(cur)
        dd = dedup.run(cur)
        cur = dd.items
        rubric.renumber(cur)
        dc = destack_collapse.run(cur)
        cur = dc.items
        rubric.renumber(cur)
        post = len(cur)
        stats["per_pass"].append({
            "pass": p,
            "input": pre, "output": post,
            "dedup": dd.stats,
            "destack_collapse": {k: v for k, v in dc.stats.items()
                                  if k not in ("decisions",)},
        })
        stats["passes_run"] = p
        if post == pre:
            break  # stable, no further work to do

    stats["output"] = len(cur)
    return StageResult(items=cur, stats=stats)
