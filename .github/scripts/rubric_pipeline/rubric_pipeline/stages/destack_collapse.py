"""Collapses over-decomposed destack sibling atoms (Jaccard pre-screen, LLM verdict, merged atom inherits total weight)."""
from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult
from ..rubric import renumber

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "destack_collapse.md").read_text(encoding="utf-8")

SIM_THRESHOLD = 0.75
MIN_GROUP_SIZE = 3
MAX_PARALLEL_DEFAULT = 4

_TOKEN_RE = re.compile(r"[A-Za-z0-9_./\-]{2,}")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def _avg_jaccard(items: list[RubricItem]) -> float:
    """Average pairwise Jaccard similarity over description tokens."""
    if len(items) < 2:
        return 0.0
    sets = [_tokens(it.description or it.criterion) for it in items]
    pairs = 0
    total = 0.0
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            a, b = sets[i], sets[j]
            if not a or not b:
                continue
            union = len(a | b)
            if union > 0:
                total += len(a & b) / union
                pairs += 1
    return total / pairs if pairs > 0 else 0.0

def _format_atoms_block(items: list[RubricItem]) -> str:
    lines = []
    for i, it in enumerate(items, 1):
        lines.append(f"### Atom {i} (id={it.id})")
        lines.append(f"- title: {it.criterion}")
        lines.append(f"- check_prompt: {it.description}")
        lines.append("")
    return "\n".join(lines)

def _judge_group(group: list[RubricItem]) -> tuple[dict, object]:
    # Prompt placeholders: {loss_bucket} <- category, {severity} <- weight-derived,
    # {n_atoms}, {atoms_block}.
    severity = "critical" if group[0].weight >= 5 else "major" if group[0].weight >= 3 else "minor"
    body = (PROMPT_TMPL
            .replace("{loss_bucket}", group[0].category or "(unset)")
            .replace("{severity}", severity)
            .replace("{n_atoms}", str(len(group)))
            .replace("{atoms_block}", _format_atoms_block(group)))
    resp = llm.call(body, max_tokens=2048)
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"verdict": "parse_error", "reason": f"non-dict: {resp.text[:200]}"}
    except Exception as exc:
        obj = {"verdict": "parse_error", "reason": f"{str(exc)[:200]}"}
    return obj, resp

def _build_collapsed(group: list[RubricItem], collapsed: dict) -> RubricItem:
    title = (collapsed.get("title") or "").strip() or group[0].criterion
    check = (collapsed.get("check_prompt") or "").strip() or group[0].description
    origin = group[0].origin_id if group[0].origin_id is not None else group[0].id
    return RubricItem(
        id=group[0].id,  # placeholder; caller will renumber
        category=group[0].category,
        weight=sum(it.weight for it in group),
        criterion=title,
        description=check,
        source=group[0].source,
        origin_id=origin,
        transformations=group[0].transformations + [
            f"destack_collapse:merged_{len(group)}_to_1"],
    )

def run(items: list[RubricItem], *,
        max_parallel: int = MAX_PARALLEL_DEFAULT) -> StageResult:
    stats: dict = {
        "input": len(items), "output": 0,
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "groups_scanned": 0, "groups_above_sim_threshold": 0,
        "groups_judged": 0, "groups_collapsed": 0, "groups_kept_separate": 0,
        "atoms_removed": 0, "parse_errors": 0, "decisions": [],
    }

    # Group by origin_id (siblings from one destack parent).
    by_origin: dict[int, list[RubricItem]] = defaultdict(list)
    for it in items:
        oid = it.origin_id if it.origin_id is not None else it.id
        by_origin[oid].append(it)

    # Pre-screen: large-enough groups, same category + weight, high Jaccard sim.
    candidates: list[list[RubricItem]] = []
    for oid, group in by_origin.items():
        if len(group) < MIN_GROUP_SIZE:
            continue
        stats["groups_scanned"] += 1
        if len({it.category for it in group}) > 1 or len({it.weight for it in group}) > 1:
            continue
        if _avg_jaccard(group) < SIM_THRESHOLD:
            continue
        stats["groups_above_sim_threshold"] += 1
        candidates.append(group)

    if not candidates:
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    with ThreadPoolExecutor(max_workers=min(max_parallel, len(candidates))) as ex:
        results = list(ex.map(_judge_group, candidates))

    drop_ids: set[int] = set()
    replacements_by_origin: dict[int, RubricItem] = {}

    for group, (v, resp) in zip(candidates, results):
        stats["calls"] += 1
        stats["input_tokens"] += resp.input_tokens
        stats["output_tokens"] += resp.output_tokens
        stats["groups_judged"] += 1

        origin = group[0].origin_id if group[0].origin_id is not None else group[0].id
        verdict = v.get("verdict")

        if verdict == "parse_error":
            stats["parse_errors"] += 1
            stats["decisions"].append({"origin_id": origin, "verdict": "parse_error",
                                       "reason": (v.get("reason") or "")[:300]})
            continue

        if verdict == "collapse" and v.get("collapsed"):
            merged = _build_collapsed(group, v["collapsed"])
            replacements_by_origin[origin] = merged
            for it in group:
                drop_ids.add(it.id)
            stats["groups_collapsed"] += 1
            stats["atoms_removed"] += len(group) - 1
            stats["decisions"].append({
                "origin_id": origin, "verdict": "collapse",
                "atom_ids": [it.id for it in group],
                "new_title": merged.criterion[:200],
                "reason": (v.get("reason") or "")[:300],
            })
        else:
            stats["groups_kept_separate"] += 1
            stats["decisions"].append({
                "origin_id": origin, "verdict": "keep_separate",
                "atom_ids": [it.id for it in group],
                "reason": (v.get("reason") or "")[:300],
            })

    # Splice replacements at the position of the first dropped atom of each group.
    out: list[RubricItem] = []
    inserted_for_origin: set[int] = set()
    for it in items:
        oid = it.origin_id if it.origin_id is not None else it.id
        if it.id in drop_ids:
            if oid in replacements_by_origin and oid not in inserted_for_origin:
                out.append(replacements_by_origin[oid])
                inserted_for_origin.add(oid)
            continue
        out.append(it)

    renumber(out)
    stats["output"] = len(out)
    return StageResult(items=out, stats=stats)
