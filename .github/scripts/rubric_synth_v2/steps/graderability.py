"""Step 3: each item declares its grader inputs, drop or rewrite vague items.

One LLM call over the whole rubric.
"""
from __future__ import annotations

from pathlib import Path

import llm
from rubric import RubricItem, to_llm_view


PROMPT = (Path(__file__).resolve().parent.parent / "prompts" / "graderability.md").read_text()


def _clean_inputs(raw: list) -> list[str]:
    return [s.strip() for s in (raw or []) if isinstance(s, str) and s.strip()]


def _apply_rewrite(item: RubricItem, verdict: dict, inputs: list[str]) -> RubricItem:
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
        grader_inputs=inputs or item.grader_inputs,
    )


def _apply_keep(item: RubricItem, inputs: list[str]) -> RubricItem:
    return RubricItem(
        **{**item.__dict__, "grader_inputs": inputs or item.grader_inputs},
    )


def run(items: list[RubricItem]) -> tuple[list[RubricItem], dict]:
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
        verdict = by_id.get(item.id) or {"action": "keep", "grader_inputs": ["answer.json"]}
        action = verdict.get("action", "keep")
        inputs = _clean_inputs(verdict.get("grader_inputs"))

        if action == "drop":
            stats["dropped"] += 1
            continue

        if action == "rewrite":
            stats["rewritten"] += 1
            out.append(_apply_rewrite(item, verdict, inputs))
            continue

        out.append(_apply_keep(item, inputs))

    stats["output"] = len(out)
    return out, stats
