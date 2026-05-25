"""Shared types — the canonical home for every dataclass the pipeline passes around."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RubricItem:
    """One row of a rubric. Carries the expert-author fields plus pipeline audit metadata."""
    id: int
    category: str
    weight: int
    criterion: str
    description: str = ""
    source: str = ""

    # Audit trail: which expert item this came from, and what each stage did to it.
    origin_id: int | None = None
    transformations: list[str] = field(default_factory=list)

    # golden_prune stage records the expert solution's pass rate against this
    # item (0-1). None = stage didn't run or judge schema unparseable.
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
        if self.golden_pass_rate is not None:
            out["golden_pass_rate"] = round(self.golden_pass_rate, 3)
        return out


@dataclass
class LLMResponse:
    """Normalized LLM response across Anthropic / OpenRouter providers."""
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0


# Alias for call sites that want to read "cache hit" — shape is identical.
CachedResponse = LLMResponse


@dataclass
class StageResult:
    """Per-stage return: items (possibly modified), stats dict, optional audit payload dumped as <stage>_audit.json."""
    items: list[RubricItem]
    stats: dict
    audit: dict | list | None = None
