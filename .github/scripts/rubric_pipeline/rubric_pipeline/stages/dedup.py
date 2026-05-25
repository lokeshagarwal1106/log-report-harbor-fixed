"""Step 4: prune duplicate / overlapping items. One LLM call per iteration."""
from __future__ import annotations

from pathlib import Path

from ..infra import llm
from ..models import RubricItem, StageResult
from ..rubric import to_llm_view

MAX_ITER = 3
# If a single pass tries to prune more than this fraction of the rubric, we
# reject the response. Above this rate the LLM is merging on topic overlap,
# not logical implication.
MAX_PRUNE_FRACTION = 0.30
PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "dedup.md").read_text()

def _pick_keeper(group: dict, by_id: dict[int, RubricItem]) -> int:
    ids = [int(x) for x in (group.get("items") or []) if int(x) in by_id]
    if not ids:
        return -1

    llm_keep = group.get("keep")
    if isinstance(llm_keep, int) and llm_keep in ids:
        return llm_keep

    # Tiebreaker: higher weight, then earlier id.
    return max(ids, key=lambda i: (by_id[i].weight, -i))

def _one_pass(items: list[RubricItem], iter_idx: int, stats: dict) -> tuple[list[RubricItem], bool]:
    resp = llm.call(PROMPT.format(rubric_json=to_llm_view(items)))
    stats["calls"] += 1
    stats["input_tokens"]  += resp.input_tokens
    stats["output_tokens"] += resp.output_tokens

    obj = llm.parse_json(resp.text)
    groups = obj.get("duplicate_groups") if isinstance(obj, dict) else None
    if not groups:
        return items, False

    by_id = {it.id: it for it in items}
    keeper_of: dict[int, list[int]] = {}
    drop: set[int] = set()

    for group in groups:
        keeper = _pick_keeper(group, by_id)
        if keeper < 0:
            continue
        members = [int(x) for x in group.get("items", []) if int(x) in by_id]
        merged = [m for m in members if m != keeper]
        if not merged:
            continue
        drop.update(merged)
        keeper_of.setdefault(keeper, []).extend(merged)

    if not drop:
        return items, False

    if len(drop) > MAX_PRUNE_FRACTION * len(items):
        stats["guardrail_blocked"] = stats.get("guardrail_blocked", 0) + 1
        print(
            f"WARN [dedup iter {iter_idx}]: LLM proposed pruning {len(drop)} "
            f"of {len(items)} items ({len(drop)/len(items):.0%}), exceeds "
            f"{MAX_PRUNE_FRACTION:.0%} cap. Rejecting this pass.",
            flush=True,
        )
        return items, False

    new_items: list[RubricItem] = []
    for it in items:
        if it.id in drop:
            stats["pruned"] += 1
            continue
        merged_from = keeper_of.get(it.id)
        if merged_from:
            it = RubricItem(**{
                **it.__dict__,
                "transformations": it.transformations + [
                    f"dedup:merged_from={merged_from}@iter{iter_idx}"
                ],
            })
        new_items.append(it)

    return new_items, True

def run(items: list[RubricItem]) -> StageResult:
    stats = {
        "calls": 0, "iterations": 0, "pruned": 0, "guardrail_blocked": 0,
        "input": len(items), "output": 0,
        "input_tokens": 0, "output_tokens": 0,
    }

    for it_idx in range(1, MAX_ITER + 1):
        stats["iterations"] = it_idx
        items, changed = _one_pass(items, it_idx, stats)
        if not changed:
            break

    stats["output"] = len(items)
    return StageResult(items=items, stats=stats)
