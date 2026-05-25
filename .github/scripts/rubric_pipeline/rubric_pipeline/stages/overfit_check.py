"""Drops or rewrites criteria that overfit one valid implementation; records hidden_requirement spec-gap recommendations for the reviewer."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..infra import adapter
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "overfit_check.md").read_text(encoding="utf-8")
MAX_PARALLEL_DEFAULT = 6

def _render_environment(env_dir: Path, *, max_chars_per_file: int = 4000) -> str:
    if not env_dir.is_dir():
        return "(no environment/ directory)"
    parts: list[str] = []
    for path in sorted(env_dir.iterdir()):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            text = "(unreadable)"
        if len(text) > max_chars_per_file:
            text = text[:max_chars_per_file] + f"\n... ({len(text)-max_chars_per_file} more chars truncated)"
        parts.append(f"### {path.name}\n```\n{text}\n```")
    return "\n\n".join(parts) or "(empty)"

def _build_cached_prefix(task_dir: Path) -> str:
    """Build the per-task cached prompt prefix.

    Uses the rich golden context (writeup + solve.py + supporting files)
    rather than just golden_solution.md, so the overfit auditor can see the
    actual reference implementation when judging whether a check_prompt
    overfits to a specific path/value/mechanism.
    """
    instr_path = task_dir / "instruction.md"
    instr = instr_path.read_text(encoding="utf-8") if instr_path.is_file() else "(no instruction)"
    env = _render_environment(task_dir / "environment")
    verifier_path = task_dir / "tests" / "check_programmatic.py"
    verifier = verifier_path.read_text(encoding="utf-8") if verifier_path.is_file() else "(no verifier)"
    # Rich golden bundle (writeup + solve.py + solve.sh + figures listing + etc.)
    golden_sum = adapter.golden_context(
        task_dir,
        include_solution_code=True,
        include_verifier=False,           # already injected separately below
        include_structural_check=False,
        include_browsing_sources=False,
    )
    return (PROMPT_TMPL
            .replace("{instruction}", instr)
            .replace("{environment_summary}", env)
            .replace("{verifier}", verifier)
            .replace("{golden_summary}", golden_sum)
            .replace("{criterion}", "(see user message below)"))

def _audit_one(item: RubricItem, cached_prefix: str) -> tuple[dict, object]:
    """Single-criterion audit call."""
    suffix = ("\n\n# Now grade the criterion above. Output JSON only.\n"
              f"- id: {item.id}\n"
              f"- category: {item.category}\n"
              f"- title: {item.criterion}\n"
              f"- check_prompt: {item.description}")
    resp = llm.call_with_cache(
        system=cached_prefix,
        trajectory="",  # not used; the big cached block is in `system`
        batch=suffix,
        max_tokens=2048,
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

def _apply_one(item: RubricItem, verdict: dict) -> tuple[RubricItem | None, str]:
    """Apply the verdict's action. Returns (new_item_or_None_if_dropped, event_str)."""
    if "parse_error" in verdict:
        return item, "parse_error_keep"

    v = (verdict.get("verdict") or "").strip()
    action = (verdict.get("action") or "").strip()

    if v in ("appropriate", "environment_specified") or action == "keep":
        return item, f"{v}:keep"

    if action == "drop":
        return None, f"{v}:drop"

    if action == "generalize":
        rewrite = (verdict.get("suggested_rewrite") or "").strip()
        if not rewrite:
            return item, f"{v}:generalize_no_rewrite_keep"
        item.description = rewrite
        item.transformations.append(f"overfit_check:{v}->generalized")
        return item, f"{v}:generalize"

    if action in ("fix_instruction", "fix_environment"):
        return None, f"{v}:drop_pending_{action}"

    return item, f"{v}:unknown_action_{action}_keep"

def run(items: list[RubricItem], task_dir: Path, *,
        max_parallel: int = MAX_PARALLEL_DEFAULT) -> StageResult:
    """Audit + auto-apply. Returns (modified_items, stats)."""
    stats: dict = {
        "input": len(items), "output": 0,
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "cache_creation_tokens": 0, "cache_read_tokens": 0,
        "verdicts": [], "events": [],
        "appropriate": 0, "environment_specified": 0,
        "overfit_method": 0, "hidden_requirement": 0,
        "dropped": 0, "generalized": 0, "kept": 0,
        "pending_fix_instruction": [], "pending_fix_environment": [],
        "parse_errors": 0,
    }
    if not items:
        stats["output"] = 0
        return StageResult(items=items, stats=stats)

    cached_prefix = _build_cached_prefix(task_dir)

    # Warm cache with first item, then parallel.
    first_v, first_r = _audit_one(items[0], cached_prefix)
    stats["calls"] += 1
    stats["input_tokens"] += first_r.input_tokens
    stats["output_tokens"] += first_r.output_tokens
    stats["cache_creation_tokens"] += first_r.cache_creation_tokens
    stats["cache_read_tokens"] += first_r.cache_read_tokens
    raw_verdicts = [first_v]

    if len(items) > 1:
        with ThreadPoolExecutor(max_workers=max_parallel) as ex:
            results = list(ex.map(
                lambda it: _audit_one(it, cached_prefix), items[1:]))
        for v, r in results:
            stats["calls"] += 1
            stats["input_tokens"] += r.input_tokens
            stats["output_tokens"] += r.output_tokens
            stats["cache_creation_tokens"] += r.cache_creation_tokens
            stats["cache_read_tokens"] += r.cache_read_tokens
            raw_verdicts.append(v)

    out: list[RubricItem] = []
    verdict_by_id = {v.get("_id"): v for v in raw_verdicts}
    for item in items:
        verdict = verdict_by_id.get(str(item.id), {"parse_error": "no_verdict",
                                                     "_id": str(item.id)})
        new_item, event = _apply_one(item, verdict)

        v_key = verdict.get("verdict", "parse_error")
        if v_key in stats:
            stats[v_key] += 1
        if "parse_error" in verdict:
            stats["parse_errors"] += 1

        if new_item is None:
            stats["dropped"] += 1
        elif event.endswith(":generalize"):
            stats["generalized"] += 1
            out.append(new_item)
        else:
            stats["kept"] += 1
            out.append(new_item)

        if (verdict.get("action") == "fix_instruction"
                and verdict.get("instruction_fix")):
            stats["pending_fix_instruction"].append({
                "id": str(item.id), "title": item.criterion[:200],
                "fix": verdict["instruction_fix"],
                "reasoning": verdict.get("reasoning", "")[:300],
            })
        if (verdict.get("action") == "fix_environment"
                and verdict.get("environment_fix")):
            stats["pending_fix_environment"].append({
                "id": str(item.id), "title": item.criterion[:200],
                "fix": verdict["environment_fix"],
                "reasoning": verdict.get("reasoning", "")[:300],
            })

        stats["events"].append({"id": str(item.id), "event": event})

    stats["output"] = len(out)
    stats["verdicts"] = raw_verdicts
    return StageResult(items=out, stats=stats)
