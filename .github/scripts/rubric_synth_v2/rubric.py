"""Rubric data model. Adds `origin_id` + `transformations` for audit trail."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RubricItem:
    id: int
    category: str
    weight: int
    criterion: str
    description: str = ""
    source: str = ""

    origin_id: int | None = None
    transformations: list[str] = field(default_factory=list)
    grader_inputs: list[str] = field(default_factory=list)

    # Set by stage 5: the expert solution's pass-rate against this item (0-1).
    # None means stage 5 didn't run or couldn't parse the judge schema.
    golden_pass_rate: float | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "RubricItem":
        return cls(
            id=int(d["id"]),
            category=d.get("category", ""),
            weight=int(d.get("weight", 0)),
            criterion=d["criterion"],
            description=d.get("description", ""),
            source=d.get("source", ""),
            origin_id=d.get("origin_id"),
            transformations=list(d.get("transformations", [])),
            grader_inputs=list(d.get("grader_inputs", [])),
            golden_pass_rate=d.get("golden_pass_rate"),
        )

    def to_dict(self) -> dict:
        out: dict = {
            "id": self.id,
            "category": self.category,
            "weight": self.weight,
            "criterion": self.criterion,
        }
        if self.description:
            out["description"] = self.description
        if self.source:
            out["source"] = self.source

        out["origin_id"] = self.origin_id if self.origin_id is not None else self.id
        out["transformations"] = list(self.transformations)
        if self.grader_inputs:
            out["grader_inputs"] = list(self.grader_inputs)
        if self.golden_pass_rate is not None:
            out["golden_pass_rate"] = round(self.golden_pass_rate, 3)
        return out


def load(path: Path) -> list[RubricItem]:
    """Accept both formats:
      - bare JSON list: `[{...}, {...}]`  (typical expert-authored rubric)
      - wrapped object: `{"rubrics": [{...}, ...]}`  (what save() writes,
        and what v1's old synth output)
    Pipeline always re-saves as wrapped via save(), so once a task has
    been refined once, subsequent reads see the wrapped form.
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
    """Reassign ids 1..N. Preserves origin_id for items that already had one."""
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
