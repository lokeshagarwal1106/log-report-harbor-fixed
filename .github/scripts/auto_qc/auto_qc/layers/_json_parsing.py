from __future__ import annotations

import json
import re
from typing import Any

from .base import DimensionScore

# Rationale compression is now centralized in LlmJudgeLayer.run_async — it
# runs as a post-process step on dims with score < 7 AND len > 1200. parse
# functions store the raw rationale (capped at 4000 chars for safety).

def extract_json(text: str) -> dict[str, Any] | None:
    """Extract the first JSON object from an LLM response."""
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None

def parse_dimensions(
    raw: str,
    dimension_ids: tuple[str, ...],
    critical_dimensions: frozenset[str],
    *,
    container_keys: tuple[str, ...] = ("dimensions", "rubrics", "scores"),
) -> list[DimensionScore]:
    """Parse an LLM response into DimensionScore objects."""
    parsed = extract_json(raw)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response did not contain a JSON object")

    block_container: dict[str, Any] = {}
    for key in container_keys:
        candidate = parsed.get(key)
        if isinstance(candidate, dict):
            block_container = candidate
            break
    # Fallback: top-level keys directly are dimensions.
    if not block_container:
        block_container = parsed

    out: list[DimensionScore] = []
    for dim_id in dimension_ids:
        block = block_container.get(dim_id)
        if not isinstance(block, dict):
            short = dim_id.split("_", 1)[0]
            block = block_container.get(short)
        if not isinstance(block, dict):
            prefix = dim_id.split("_", 1)[0] + "_"
            for key, val in block_container.items():
                if isinstance(key, str) and key.startswith(prefix) and isinstance(val, dict):
                    block = val
                    break
        if not isinstance(block, dict):
            out.append(DimensionScore(
                id=dim_id,
                score=1,
                rationale="missing from LLM response",
                critical=dim_id in critical_dimensions,
            ))
            continue
        score = block.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            score = 1
        rationale = (
            block.get("reasoning")
            or block.get("rationale")
            or block.get("feedback")
            or block.get("explanation")
            or ""
        )
        out.append(DimensionScore(
            id=dim_id,
            score=max(1, min(10, int(score))),
            rationale=str(rationale)[:4000],
            critical=dim_id in critical_dimensions,
        ))
    return out
