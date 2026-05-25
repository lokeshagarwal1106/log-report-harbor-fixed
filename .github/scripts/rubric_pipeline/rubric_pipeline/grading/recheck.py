"""Per-failed-criterion blind re-grade with an evidence-first prompt to reduce first_pass bias; reuses trajectory cache."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..infra import llm
from ..models import CachedResponse


RECHECK_SYSTEM = (
    Path(__file__).resolve().parent.parent / "prompts" / "recheck.md"
).read_text(encoding="utf-8")


def _format_single(criterion: dict) -> str:
    """Single-criterion user content."""
    lines = ["# Criterion under review", ""]
    lines.append(f"- id: {criterion['id']}")
    lines.append(f"- title: {criterion.get('title', '')}")
    lines.append(f"- check_prompt: {criterion.get('check_prompt', '')}")
    if criterion.get("evidence_required"):
        lines.append(f"- evidence_required: {criterion['evidence_required']}")
    lines.append("")
    lines.append("Follow the 4-step process and output the JSON object now.")
    return "\n".join(lines)


def _recheck_one(trajectory: str, criterion: dict, *, model: str,
                 thinking_budget: int = 0) -> tuple[dict, CachedResponse]:
    """Single per-criterion recheck call. Returns (verdict_dict, raw_response)."""
    body = _format_single(criterion)
    resp = llm.call_with_cache(
        model=model,
        system=RECHECK_SYSTEM,
        trajectory=trajectory,
        batch=body,
        max_tokens=2048,
        thinking_budget=thinking_budget,
    )
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"parse_error": "non-dict JSON"}
        else:
            obj.setdefault("id", criterion["id"])
    except Exception as exc:
        obj = {"parse_error": str(exc)[:200], "raw": resp.text[:400],
               "id": criterion["id"]}
    return obj, resp


def recheck_failures(trajectory: str, failed_criteria: list[dict], *,
                     model: str | None = None,
                     thinking_budget: int = 0,
                     max_parallel: int = 8) -> dict:
    """Recheck every criterion the first pass failed.

    Returns {"verdicts": {id: recheck_verdict}, "stats": {...}}.
    """
    stats = {
        "calls": 0, "criteria": len(failed_criteria),
        "input_tokens": 0, "output_tokens": 0,
        "cache_creation_tokens": 0, "cache_read_tokens": 0,
        "parse_errors": 0,
    }
    verdicts: dict[str, dict] = {}
    raw_calls: list[dict] = []
    if not failed_criteria:
        return {"verdicts": verdicts, "stats": stats, "raw_calls": raw_calls}

    # Warm cache with first criterion sequentially.
    first_v, first_r = _recheck_one(trajectory, failed_criteria[0],
                                    model=model, thinking_budget=thinking_budget)
    stats["calls"] += 1
    stats["input_tokens"] += first_r.input_tokens
    stats["output_tokens"] += first_r.output_tokens
    stats["cache_creation_tokens"] += first_r.cache_creation_tokens
    stats["cache_read_tokens"] += first_r.cache_read_tokens
    if "parse_error" in first_v:
        stats["parse_errors"] += 1
    verdicts[first_v.get("id", failed_criteria[0]["id"])] = first_v
    raw_calls.append({"id": failed_criteria[0]["id"], "text": first_r.text,
                      "tokens_in": first_r.input_tokens,
                      "tokens_out": first_r.output_tokens,
                      "cache_read": first_r.cache_read_tokens,
                      "cache_write": first_r.cache_creation_tokens})

    # Remaining in parallel.
    if len(failed_criteria) > 1:
        with ThreadPoolExecutor(max_workers=min(max_parallel, len(failed_criteria) - 1)) as ex:
            results = list(ex.map(
                lambda c: _recheck_one(trajectory, c, model=model,
                                       thinking_budget=thinking_budget),
                failed_criteria[1:],
            ))
        for c, (v, r) in zip(failed_criteria[1:], results):
            stats["calls"] += 1
            stats["input_tokens"] += r.input_tokens
            stats["output_tokens"] += r.output_tokens
            stats["cache_creation_tokens"] += r.cache_creation_tokens
            stats["cache_read_tokens"] += r.cache_read_tokens
            if "parse_error" in v:
                stats["parse_errors"] += 1
            verdicts[v.get("id", c["id"])] = v
            raw_calls.append({"id": c["id"], "text": r.text,
                              "tokens_in": r.input_tokens,
                              "tokens_out": r.output_tokens,
                              "cache_read": r.cache_read_tokens,
                              "cache_write": r.cache_creation_tokens})

    return {"verdicts": verdicts, "stats": stats, "raw_calls": raw_calls}
