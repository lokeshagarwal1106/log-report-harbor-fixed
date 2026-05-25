"""Per-criterion title + description polish, preserving pass-condition semantics; can also inline-split a criterion the LLM finds is actually multiple atoms."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "alignment_polish.md").read_text(encoding="utf-8")
MAX_PARALLEL_DEFAULT = 6
BRITTLENESS_KEYS = (
    "temporal_window_ambiguous",
    "requires_specific_string",
    "single_step_requirement",
    "broad_category_trigger",
)

def _polish_one(item: RubricItem) -> tuple[dict, object]:
    severity = "critical" if item.weight >= 5 else "major" if item.weight >= 3 else "minor"
    # Static rules + schema in cached prefix; per-item criterion in batch.
    per_item = (
        "# Now polish this criterion\n"
        f"- category: {(item.category or '').strip() or '(unset)'}\n"
        f"- severity: {severity}\n"
        f"## Current title\n{item.criterion}\n\n"
        f"## Current check_prompt\n{item.description}"
    )
    resp = llm.call_with_cache(
        system="You polish rubric criteria. Output JSON only.",
        trajectory=PROMPT_TMPL,
        batch=per_item,
        max_tokens=3072,
        thinking_budget=0,
    )
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"parse_error": "non-dict", "raw": resp.text[:400]}
    except Exception as exc:
        obj = {"parse_error": str(exc)[:200], "raw": resp.text[:400]}
    obj["_id"] = str(item.id)
    return obj, resp

def _build_split_items(parent: RubricItem, atomics: list[dict]) -> list[RubricItem]:
    """Distribute parent.weight across N atomics, drop any that round to 0."""
    valid = [a for a in atomics
             if isinstance(a, dict)
             and (a.get("title") or "").strip()
             and (a.get("check_prompt") or "").strip()]
    n = len(valid)
    if n < 2:
        return []
    base = parent.weight // n
    rem = parent.weight % n
    weights = [base + (1 if i < rem else 0) for i in range(n)]
    kept = [(w, a) for w, a in zip(weights, valid) if w > 0]
    if len(kept) < 2:
        return []

    origin = parent.origin_id if parent.origin_id is not None else parent.id
    out: list[RubricItem] = []
    for i, (w, a) in enumerate(kept):
        out.append(RubricItem(
            id=parent.id,  # placeholder; caller renumbers
            category=parent.category,
            weight=w,
            criterion=(a.get("title") or "").strip(),
            description=(a.get("check_prompt") or "").strip(),
            source=parent.source,
            origin_id=origin,
            transformations=parent.transformations + [
                f"alignment_polish:split_{i+1}_of_{len(kept)}"],
        ))
    return out

def run(items: list[RubricItem], *,
        max_parallel: int = MAX_PARALLEL_DEFAULT) -> StageResult:
    stats: dict = {
        "input": len(items), "output": 0,
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "polished_title": 0, "polished_check_prompt": 0,
        "kept_all": 0,
        "residual_stacks_flagged": 0,
        "residual_stacks_split_applied": 0,
        "sub_items_added": 0,
        "brittleness_total": 0,
        "brittleness_by_kind": {k: 0 for k in BRITTLENESS_KEYS},
        "parse_errors": 0,
        "decisions": [],
    }
    if not items:
        return StageResult(items=items, stats=stats)

    with ThreadPoolExecutor(max_workers=min(max_parallel, len(items))) as ex:
        results = list(ex.map(_polish_one, items))

    out: list[RubricItem] = []
    for it, (v, resp) in zip(items, results):
        stats["calls"] += 1
        stats["input_tokens"] += resp.input_tokens
        stats["output_tokens"] += resp.output_tokens

        if "parse_error" in v:
            stats["parse_errors"] += 1
            out.append(it)
            stats["decisions"].append({"id": str(it.id), "action": "parse_error_keep"})
            continue

        # Residual stack: inline split.
        residual = v.get("residual_stack")
        if isinstance(residual, dict) and residual.get("atomics"):
            stats["residual_stacks_flagged"] += 1
            sub_items = _build_split_items(it, residual["atomics"])
            if sub_items:
                stats["residual_stacks_split_applied"] += 1
                stats["sub_items_added"] += len(sub_items) - 1  # -1 because parent went away
                out.extend(sub_items)
                stats["decisions"].append({
                    "id": str(it.id), "action": "split",
                    "n_sub": len(sub_items),
                })
                continue

        # Apply title / check_prompt rewrites.
        polished_title = (v.get("polished_title") or "").strip()
        polished_check = (v.get("polished_check_prompt") or "").strip()
        title_changed = polished_title and polished_title != it.criterion
        check_changed = polished_check and polished_check != it.description
        if title_changed:
            it.criterion = polished_title
            stats["polished_title"] += 1
        if check_changed:
            it.description = polished_check
            stats["polished_check_prompt"] += 1
        if title_changed or check_changed:
            it.transformations.append("alignment_polish:rewrote")
        else:
            stats["kept_all"] += 1

        # Brittleness flags (just count + record; not auto-fixed).
        for k in BRITTLENESS_KEYS:
            if v.get(k):
                stats["brittleness_by_kind"][k] += 1
                stats["brittleness_total"] += 1
        out.append(it)
        stats["decisions"].append({"id": str(it.id), "action": "polish_or_keep"})

    stats["output"] = len(out)
    return StageResult(items=out, stats=stats)
