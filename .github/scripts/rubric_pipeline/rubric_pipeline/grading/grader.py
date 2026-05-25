"""First-pass grader: per trajectory, batch criteria in groups of N, parallel
across batches with cache warming.

Sequencing pattern:
    1. Send batch 1 alone — writes cache prefix (system + trajectory).
    2. Fire batches 2..N in parallel — all hit warm cache.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..infra import llm
from ..models import CachedResponse


BATCH_SIZE_DEFAULT = 5

SYSTEM_PROMPT = (
    Path(__file__).resolve().parent.parent / "prompts" / "grade.md"
).read_text(encoding="utf-8")


def _format_batch(batch: list[dict]) -> str:
    """Render a batch of criteria as the per-call user content."""
    lines = ["# Criteria to grade", ""]
    for c in batch:
        lines.append(f"## {c['id']}")
        lines.append(f"- title: {c.get('title', '')}")
        lines.append(f"- check_prompt: {c.get('check_prompt', '')}")
        if c.get("evidence_required"):
            lines.append(f"- evidence_required: {c['evidence_required']}")
        lines.append("")
    lines.append("Output the JSON object now. Include one verdict per criterion id above, in order.")
    return "\n".join(lines)


def _grade_batch(trajectory: str, batch: list[dict], *, model: str,
                 thinking_budget: int = 0) -> tuple[dict, CachedResponse]:
    """Single batch call. Returns (parsed_verdicts_by_id, raw_response)."""
    batch_text = _format_batch(batch)
    resp = llm.call_with_cache(
        model=model,
        system=SYSTEM_PROMPT,
        trajectory=trajectory,
        batch=batch_text,
        max_tokens=4096,
        thinking_budget=thinking_budget,
    )
    by_id: dict[str, dict] = {}
    try:
        obj = llm.parse_json(resp.text)
        for v in obj.get("verdicts", []):
            if isinstance(v, dict) and "id" in v:
                by_id[v["id"]] = v
    except Exception as exc:
        # Capture parse errors per-batch; downstream marks missing ids so the
        # caller can decide retry policy.
        by_id["__parse_error__"] = {"error": str(exc)[:200], "raw": resp.text[:600]}
    return by_id, resp


def grade_trajectory(trajectory: str, criteria: list[dict], *,
                     model: str | None = None,
                     batch_size: int = BATCH_SIZE_DEFAULT,
                     thinking_budget: int = 0,
                     max_parallel: int = 8) -> dict:
    """Grade one trajectory against all criteria.

    Returns {"verdicts": {id: verdict}, "stats": {...}, "raw_batches": [...]}.
    """
    batches = [criteria[i:i + batch_size]
               for i in range(0, len(criteria), batch_size)]
    n_batches = len(batches)
    stats = {
        "calls": 0, "criteria": len(criteria), "batches": n_batches,
        "input_tokens": 0, "output_tokens": 0,
        "cache_creation_tokens": 0, "cache_read_tokens": 0,
        "parse_errors": 0, "missing_verdicts": [],
    }
    verdicts: dict[str, dict] = {}
    raw_batches: list[dict] = []

    if n_batches == 0:
        return {"verdicts": verdicts, "stats": stats, "raw_batches": raw_batches}

    # Warm cache with batch 1 sequentially so parallel batches hit.
    first_verdicts, first_resp = _grade_batch(
        trajectory, batches[0], model=model, thinking_budget=thinking_budget)
    stats["calls"] += 1
    stats["input_tokens"] += first_resp.input_tokens
    stats["output_tokens"] += first_resp.output_tokens
    stats["cache_creation_tokens"] += first_resp.cache_creation_tokens
    stats["cache_read_tokens"] += first_resp.cache_read_tokens
    raw_batches.append({"batch_idx": 0, "text": first_resp.text,
                        "tokens_in": first_resp.input_tokens,
                        "tokens_out": first_resp.output_tokens,
                        "cache_read": first_resp.cache_read_tokens,
                        "cache_write": first_resp.cache_creation_tokens})
    if "__parse_error__" in first_verdicts:
        stats["parse_errors"] += 1
        raw_batches[-1]["parse_error"] = first_verdicts.pop("__parse_error__")
    verdicts.update(first_verdicts)

    # Remaining batches in parallel — cache is warm.
    if n_batches > 1:
        with ThreadPoolExecutor(max_workers=min(max_parallel, n_batches - 1)) as ex:
            results = list(ex.map(
                lambda b: _grade_batch(trajectory, b, model=model,
                                       thinking_budget=thinking_budget),
                batches[1:],
            ))
        for i, (bv, br) in enumerate(results, start=1):
            stats["calls"] += 1
            stats["input_tokens"] += br.input_tokens
            stats["output_tokens"] += br.output_tokens
            stats["cache_creation_tokens"] += br.cache_creation_tokens
            stats["cache_read_tokens"] += br.cache_read_tokens
            entry = {"batch_idx": i, "text": br.text,
                     "tokens_in": br.input_tokens,
                     "tokens_out": br.output_tokens,
                     "cache_read": br.cache_read_tokens,
                     "cache_write": br.cache_creation_tokens}
            if "__parse_error__" in bv:
                stats["parse_errors"] += 1
                entry["parse_error"] = bv.pop("__parse_error__")
            raw_batches.append(entry)
            verdicts.update(bv)

    # Report missing criteria (parse failure or LLM omission).
    requested_ids = {c["id"] for c in criteria}
    got_ids = set(verdicts.keys())
    stats["missing_verdicts"] = sorted(requested_ids - got_ids)

    return {"verdicts": verdicts, "stats": stats, "raw_batches": raw_batches}
