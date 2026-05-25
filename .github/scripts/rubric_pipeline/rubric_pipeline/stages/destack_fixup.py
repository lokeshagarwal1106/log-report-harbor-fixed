"""Rewrites per-atom descriptions in destack split groups so siblings stop sharing the parent's now-stale description."""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "destack_fixup.md").read_text(encoding="utf-8")
MAX_PARALLEL_DEFAULT = 6

def _find_split_groups(items: list[RubricItem]) -> dict[int, list[RubricItem]]:
    """Return {origin_id: [atom, atom, ...]} for every origin with >1 atom."""
    by_origin: dict[int, list[RubricItem]] = {}
    for it in items:
        oid = it.origin_id if it.origin_id is not None else it.id
        by_origin.setdefault(oid, []).append(it)
    return {oid: atoms for oid, atoms in by_origin.items() if len(atoms) > 1}

def _render_group(oid: int, atoms: list[RubricItem]) -> str:
    """Render one split group as the LLM input — atoms numbered for response keying."""
    parent_desc = atoms[0].description  # any atom carries the inherited parent description
    lines = [
        f"## Split group: parent origin_id={oid}",
        f"- Parent's inherited description (for context only — do NOT echo): {parent_desc}",
        f"- Atoms ({len(atoms)}):",
    ]
    for a in atoms:
        lines.append(f"  - id: {a.id}")
        lines.append(f"    title: {a.criterion}")
        lines.append(f"    check_prompt: {a.description}")
    return "\n".join(lines)

def _process_group(oid: int, atoms: list[RubricItem]
                   ) -> tuple[dict[int, str], object, str | None]:
    """One LLM call per split group.

    Returns (id -> new_description, raw_response, parse_error_or_None).
    A non-None parse_error means the LLM response was malformed; the caller
    counts it in stats and surfaces a warning rather than silently treating
    it as "0 atoms rewritten".
    """
    prompt = PROMPT_TMPL.replace("{groups}", _render_group(oid, atoms))
    resp = llm.call(prompt, max_tokens=1024)
    by_id: dict[int, str] = {}
    try:
        obj = llm.parse_json(resp.text)
    except Exception as exc:
        return by_id, resp, f"parse_json failed: {str(exc)[:160]}"
    if not isinstance(obj, dict):
        return by_id, resp, f"non-dict response: {str(obj)[:160]}"
    rationales = obj.get("rationales")
    if not isinstance(rationales, list):
        return by_id, resp, "missing or non-list `rationales` key"
    for r in rationales:
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        new_desc = (r.get("rationale") or "").strip()
        if rid is None or not new_desc:
            continue
        try:
            by_id[int(rid)] = new_desc
        except (ValueError, TypeError):
            continue
    return by_id, resp, None

def run(items: list[RubricItem], *,
        max_parallel: int = MAX_PARALLEL_DEFAULT) -> StageResult:
    """Find split groups, regenerate per-atom descriptions."""
    stats: dict = {
        "input": len(items), "output": len(items),
        "split_groups_found": 0, "atoms_rewritten": 0,
        "calls": 0, "parse_errors": 0,
        "input_tokens": 0, "output_tokens": 0,
    }
    groups = _find_split_groups(items)
    stats["split_groups_found"] = len(groups)
    if not groups:
        return StageResult(items=items, stats=stats)

    items_groups = list(groups.items())
    if len(items_groups) == 1:
        results = [_process_group(*items_groups[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(max_parallel, len(items_groups))) as ex:
            results = list(ex.map(
                lambda oa: _process_group(oa[0], oa[1]), items_groups))

    rewrites: dict[int, str] = {}
    for (oid, _), (by_id, resp, parse_err) in zip(items_groups, results):
        stats["calls"] += 1
        stats["input_tokens"]  += resp.input_tokens
        stats["output_tokens"] += resp.output_tokens
        if parse_err:
            stats["parse_errors"] += 1
            print(f"WARN [destack_fixup]: origin_id={oid}: {parse_err}",
                  file=sys.stderr)
        rewrites.update(by_id)

    for it in items:
        if it.id in rewrites:
            it.description = rewrites[it.id]
            it.transformations.append("destack_fixup:description_regenerated")
            stats["atoms_rewritten"] += 1

    return StageResult(items=items, stats=stats)
