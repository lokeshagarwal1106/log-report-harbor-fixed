"""Resolves contradictions from contradiction_audit.json via per-pair LLM rewrite/merge/skip. Skips overlap entries (too risky to auto-fix)."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "contradiction_resolve.md").read_text(encoding="utf-8")
MAX_PARALLEL_DEFAULT = 3

def _severity(it: RubricItem) -> str:
    return "critical" if it.weight >= 5 else "major" if it.weight >= 3 else "minor"

def _find_item(items: list[RubricItem], int_id: int) -> RubricItem | None:
    for it in items:
        if it.id == int_id:
            return it
    return None

def _build_prompt(con: dict, item_a: RubricItem, item_b: RubricItem) -> str:
    return (PROMPT_TMPL
            .replace("{shared_artifact}", ", ".join(con.get("shared_artifacts") or []))
            .replace("{explanation}", con.get("explanation", ""))
            .replace("{suggested_resolution}", con.get("suggested_resolution", ""))
            .replace("{id_a}", str(item_a.id))
            .replace("{bucket_a}", item_a.category or "(unset)")
            .replace("{severity_a}", _severity(item_a))
            .replace("{title_a}", item_a.criterion)
            .replace("{check_prompt_a}", item_a.description)
            .replace("{id_b}", str(item_b.id))
            .replace("{bucket_b}", item_b.category or "(unset)")
            .replace("{severity_b}", _severity(item_b))
            .replace("{title_b}", item_b.criterion)
            .replace("{check_prompt_b}", item_b.description))

def _call_resolver(prompt: str) -> tuple[dict, object]:
    resp = llm.call_with_cache(
        system=("You resolve contradictions between rubric criteria by "
                "rewriting one (or merging both) so they no longer disagree. "
                "Output strict JSON. Be conservative — prefer narrow "
                "rewrites; choose `skip` if resolution needs task-design "
                "judgment."),
        trajectory="",
        batch=prompt,
        max_tokens=3072,
        thinking_budget=0,
    )
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"verdict": "parse_error", "reason": f"non-dict: {resp.text[:200]}"}
    except Exception as exc:
        obj = {"verdict": "parse_error", "reason": str(exc)[:200]}
    return obj, resp

def run(items: list[RubricItem], audit_path: Path, *,
        max_parallel: int = MAX_PARALLEL_DEFAULT
        ) -> StageResult:
    """Resolve contradictions flagged by contradiction_check.

    `audit_path` is the path to contradiction_audit.json from the prior
    contradiction_check stage. Returns (items, stats).
    """
    stats: dict = {
        "input": len(items), "output": 0,
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "contradictions_seen": 0, "contradictions_resolved": 0,
        "rewrites_applied": 0, "merges_applied": 0,
        "skips": 0, "parse_errors": 0, "decisions": [],
    }

    if not audit_path.is_file():
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
    except Exception as exc:
        stats["output"] = len(items)
        stats["audit_load_error"] = str(exc)[:200]
        return StageResult(items=items, stats=stats)

    contradictions = audit.get("contradictions") or []
    stats["contradictions_seen"] = len(contradictions)
    if not contradictions:
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    work = []
    for con in contradictions:
        a = _find_item(items, con.get("id_a"))
        b = _find_item(items, con.get("id_b"))
        if not a or not b:
            stats["decisions"].append({
                "id_a": con.get("id_a"), "id_b": con.get("id_b"),
                "verdict": "items_missing",
                "reason": "one or both items not found in current rubric",
            })
            continue
        work.append((con, a, b, _build_prompt(con, a, b)))

    if not work:
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    with ThreadPoolExecutor(max_workers=min(max_parallel, len(work))) as ex:
        results = list(ex.map(lambda w: _call_resolver(w[3]), work))

    rewrites_by_id: dict[int, dict] = {}
    drops: set[int] = set()

    for (con, a, b, _), (v, resp) in zip(work, results):
        stats["calls"] += 1
        stats["input_tokens"] += resp.input_tokens
        stats["output_tokens"] += resp.output_tokens

        verdict = v.get("verdict")
        rewrite = v.get("rewrite") or {}
        new_title = (rewrite.get("title") or "").strip()
        new_check = (rewrite.get("check_prompt") or "").strip()

        decision = {
            "id_a": a.id, "id_b": b.id,
            "verdict": verdict,
            "reason": (v.get("reason") or "")[:400],
        }

        if verdict == "rewrite_a" and new_title and new_check:
            rewrites_by_id[a.id] = {"criterion": new_title, "description": new_check}
            stats["rewrites_applied"] += 1
            stats["contradictions_resolved"] += 1
            decision.update({"target": a.id, "new_title": new_title[:200]})
        elif verdict == "rewrite_b" and new_title and new_check:
            rewrites_by_id[b.id] = {"criterion": new_title, "description": new_check}
            stats["rewrites_applied"] += 1
            stats["contradictions_resolved"] += 1
            decision.update({"target": b.id, "new_title": new_title[:200]})
        elif verdict == "merge" and new_title and new_check:
            rewrites_by_id[a.id] = {"criterion": new_title, "description": new_check}
            drops.add(b.id)
            stats["merges_applied"] += 1
            stats["contradictions_resolved"] += 1
            decision.update({"target_keep": a.id, "target_drop": b.id,
                             "new_title": new_title[:200]})
        elif verdict == "skip":
            stats["skips"] += 1
            decision["target"] = None
        else:
            stats["parse_errors"] += 1
            decision["verdict"] = verdict or "parse_error"

        stats["decisions"].append(decision)

    out: list[RubricItem] = []
    for it in items:
        if it.id in drops:
            continue
        rw = rewrites_by_id.get(it.id)
        if rw:
            it.criterion = rw["criterion"]
            it.description = rw["description"]
            it.transformations.append("contradiction_resolve:rewrite")
        out.append(it)

    stats["output"] = len(out)
    return StageResult(items=out, stats=stats)
