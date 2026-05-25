"""Rubric file I/O and ID/weight utilities.

Functions only — the `RubricItem` type lives in `rubric_pipeline.models`.
"""
from __future__ import annotations

import json
from pathlib import Path

from .models import RubricItem


def load(path: Path) -> list[RubricItem]:
    """Accept both formats:
      - bare JSON list `[{...}, ...]` (expert-authored rubric)
      - wrapped object `{"rubrics": [{...}, ...]}` (what save() writes)
    """
    data = json.loads(path.read_text())
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = data.get("rubrics", [])
    else:
        raise ValueError(f"unsupported rubric format in {path}: {type(data).__name__}")
    return [RubricItem.from_dict(r) for r in rows]


def save(items: list[RubricItem], path: Path) -> None:
    payload = {"rubrics": [it.to_dict() for it in items]}
    path.write_text(json.dumps(payload, indent=2) + "\n")


def renumber(items: list[RubricItem]) -> None:
    """Reassign ids 1..N. Preserves origin_id when already set."""
    for new_id, it in enumerate(items, 1):
        if it.origin_id is None:
            it.origin_id = it.id
        it.id = new_id


def normalize_weights(items: list[RubricItem], target_total: int) -> None:
    """Rescale weights so they sum to `target_total`, preserving proportions."""
    current = sum(it.weight for it in items) or 1
    for it in items:
        it.weight = max(1, round(it.weight * target_total / current))


def to_llm_view(items: list[RubricItem]) -> str:
    """Compact JSON view of the rubric for inclusion in LLM prompts."""
    rows = [
        {
            "id": it.id,
            "category": it.category,
            "weight": it.weight,
            "criterion": it.criterion,
            "description": it.description,
        }
        for it in items
    ]
    return json.dumps({"rubrics": rows}, indent=2)
