"""Step 1: split bundled items by deletion-only, drop the ones that can't.

One LLM call per iteration over the whole rubric. Iterates up to MAX_ITER.
"""
from __future__ import annotations

from pathlib import Path

import llm
from rubric import RubricItem, to_llm_view


MAX_ITER = 3
PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "destack.md").read_text()


def _split_into(item: RubricItem, atomics: list[dict], iter_idx: int) -> list[RubricItem]:
    valid = [a for a in atomics if (a.get("criterion") or "").strip()]
    n = len(valid)
    if n == 0:
        return []

    # Distribute item.weight exactly. When weight < n the tail sub-items get
    # weight 0 and are filtered out — preserving the sum is preferred over
    # keeping every atomic (the alternative inflated the total).
    base = item.weight // n
    remainder = item.weight % n
    weights = [base + (1 if i < remainder else 0) for i in range(n)]
    origin = item.origin_id if item.origin_id is not None else item.id

    kept = [(w, a) for w, a in zip(weights, valid) if w > 0]
    return [
        RubricItem(
            id=item.id,
            category=item.category,
            weight=w,
            criterion=(a.get("criterion") or "").strip(),
            description=(a.get("description") or item.description or "").strip(),
            source=item.source,
            origin_id=origin,
            transformations=(
                item.transformations
                + [f"destack:split_{i+1}_of_{len(kept)}@iter{iter_idx}"]
            ),
            grader_inputs=list(item.grader_inputs),
        )
        for i, (w, a) in enumerate(kept)
    ]


def _one_pass(items: list[RubricItem], iter_idx: int, stats: dict) -> tuple[list[RubricItem], bool]:
    resp = llm.call(PROMPT.format(rubric_json=to_llm_view(items)))
    stats["calls"] += 1
    stats["input_tokens"]  += resp.input_tokens
    stats["output_tokens"] += resp.output_tokens

    obj = llm.parse_json(resp.text)
    verdicts = obj.get("items") if isinstance(obj, dict) else None
    if not verdicts:
        return items, False

    by_id = {v["id"]: v for v in verdicts if isinstance(v, dict) and "id" in v}
    new_items: list[RubricItem] = []
    changed = False

    for item in items:
        verdict = by_id.get(item.id) or {"action": "keep"}
        action = verdict.get("action", "keep")

        if action == "drop":
            stats["dropped"] += 1
            changed = True
            continue

        if action == "split":
            replacements = _split_into(item, verdict.get("atomic_items") or [], iter_idx)
            if len(replacements) >= 2:
                stats["splits"] += 1
                new_items.extend(replacements)
                changed = True
                continue

        new_items.append(item)

    return new_items, changed


def run(items: list[RubricItem]) -> tuple[list[RubricItem], dict]:
    stats = {
        "calls": 0, "iterations": 0, "splits": 0, "dropped": 0,
        "input": len(items), "output": 0,
        "input_tokens": 0, "output_tokens": 0,
    }

    for it_idx in range(1, MAX_ITER + 1):
        stats["iterations"] = it_idx
        items, changed = _one_pass(items, it_idx, stats)
        if not changed:
            break

    stats["output"] = len(items)
    return items, stats
