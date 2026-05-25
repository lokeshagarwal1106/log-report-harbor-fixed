"""Each item declares its minimum grader inputs; drop or rewrite vague items.

One LLM call over the whole rubric. The LLM's reasoning about grader inputs
shapes the keep/rewrite/drop verdict; we use the verdict but don't persist
the inputs themselves (no downstream stage consumes them).
"""
from __future__ import annotations

from pathlib import Path

from ..infra import llm
from ..models import RubricItem, StageResult
from ..rubric import to_llm_view

PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "graderability.md").read_text()


def _apply_rewrite(item: RubricItem, verdict: dict) -> RubricItem:
    fixed = (verdict.get("fixed_criterion") or "").strip() or item.criterion
    return RubricItem(
        id=item.id,
        category=item.category,
        weight=item.weight,
        criterion=fixed,
        description=item.description,
        source=item.source,
        origin_id=item.origin_id,
        transformations=item.transformations + ["graderability:rewrite"],
    )


def run(items: list[RubricItem]) -> StageResult:
    stats = {
        "calls": 0, "rewritten": 0, "dropped": 0,
        "input": len(items), "output": 0,
        "input_tokens": 0, "output_tokens": 0,
    }

    resp = llm.call(PROMPT.format(rubric_json=to_llm_view(items)))
    stats["calls"] = 1
    stats["input_tokens"]  = resp.input_tokens
    stats["output_tokens"] = resp.output_tokens

    obj = llm.parse_json(resp.text)
    verdicts = obj.get("items") if isinstance(obj, dict) else None
    by_id = {v["id"]: v for v in (verdicts or []) if isinstance(v, dict) and "id" in v}

    out: list[RubricItem] = []
    for item in items:
        verdict = by_id.get(item.id) or {"action": "keep"}
        action = verdict.get("action", "keep")

        if action == "drop":
            stats["dropped"] += 1
            continue
        if action == "rewrite":
            stats["rewritten"] += 1
            out.append(_apply_rewrite(item, verdict))
            continue
        out.append(item)

    stats["output"] = len(out)
    return StageResult(items=out, stats=stats)
