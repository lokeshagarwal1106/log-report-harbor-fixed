"""Second-chance pass on items validity dropped: re-judge each in isolation against the full golden_solution.md, restoring satisfied items."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "golden_recheck.md").read_text(encoding="utf-8")

def _check_one(item: RubricItem, golden_full: str) -> tuple[RubricItem, bool, dict, int, int]:
    """Single per-item LLM call. Returns (item, restored?, raw_verdict, in_tok, out_tok)."""
    prompt = (PROMPT_TMPL
              .replace("{golden_full}", golden_full)
              .replace("{title}", item.criterion)
              .replace("{check_prompt}", item.description))
    resp = llm.call(prompt)
    try:
        obj = llm.parse_json(resp.text)
    except Exception as e:
        obj = {"verdict": "parse_error", "reason": str(e)[:200]}
    verdict = (obj.get("verdict") or "").strip()
    restored = verdict == "satisfies"
    return item, restored, obj, resp.input_tokens, resp.output_tokens

def run(dropped_items: list[RubricItem], golden_full: str,
        *, max_parallel: int = 8) -> StageResult:
    """Re-check each validity-dropped item against golden_solution.md text.

    Returns (restored_items, stats). Caller folds `restored_items` back into
    the surviving rubric.
    """
    stats: dict = {
        "calls": 0, "input": len(dropped_items), "output": 0,
        "restored": 0, "confirmed_dropped": 0, "parse_errors": 0,
        "input_tokens": 0, "output_tokens": 0,
        "verdicts": [],
    }
    if not dropped_items:
        return StageResult(items=[], stats=stats)

    if len(dropped_items) == 1:
        results = [_check_one(dropped_items[0], golden_full)]
    else:
        with ThreadPoolExecutor(max_workers=max_parallel) as ex:
            results = list(ex.map(lambda it: _check_one(it, golden_full), dropped_items))

    restored: list[RubricItem] = []
    for item, was_restored, raw, in_tok, out_tok in results:
        stats["calls"] += 1
        stats["input_tokens"] += in_tok
        stats["output_tokens"] += out_tok
        verdict = raw.get("verdict", "?")
        if was_restored:
            stats["restored"] += 1
            item.transformations.append("golden_recheck:restored")
            restored.append(item)
        elif verdict == "parse_error":
            stats["parse_errors"] += 1
        else:
            stats["confirmed_dropped"] += 1
        stats["verdicts"].append({
            "id": item.id,
            "title": item.criterion[:140],
            "verdict": verdict,
            "evidence": (raw.get("evidence") or "")[:240],
            "reason": (raw.get("reason") or "")[:240],
        })

    stats["output"] = len(restored)
    return StageResult(items=restored, stats=stats)
