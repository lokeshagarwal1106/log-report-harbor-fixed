"""Step 2: drop MAJOR-invalid items, repair FIXABLE ones with minimal edits.

One LLM call over the whole rubric. Reads the task spec + the EXPERT's
writeup (`golden_solution.md`).
"""
from __future__ import annotations

from pathlib import Path

from ..infra import llm
from ..models import RubricItem, StageResult
from ..rubric import to_llm_view

PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "validity.md").read_text()

def _apply_fix(item: RubricItem, verdict: dict) -> RubricItem:
    fixed = (verdict.get("fixed_criterion") or "").strip() or item.criterion
    fixed_desc = (verdict.get("fixed_description") or item.description or "").strip()

    return RubricItem(
        id=item.id,
        category=item.category,
        weight=item.weight,
        criterion=fixed,
        description=fixed_desc,
        source=item.source,
        origin_id=item.origin_id,
        transformations=item.transformations + ["validity:fixed"],
    )

def run(items: list[RubricItem], instruction: str, trajectory: str) -> StageResult:
    stats = {
        "calls": 0, "fixed": 0, "dropped": 0,
        "input": len(items), "output": 0,
        "input_tokens": 0, "output_tokens": 0,
    }

    resp = llm.call(PROMPT.format(
        instruction=instruction or "(missing)",
        trajectory=trajectory or "(missing, judge from spec alone)",
        rubric_json=to_llm_view(items),
    ))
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

        if action == "fix":
            stats["fixed"] += 1
            out.append(_apply_fix(item, verdict))
            continue

        out.append(item)

    stats["output"] = len(out)
    return StageResult(items=out, stats=stats)
