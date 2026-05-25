"""Detect-only: flag pairs of criteria with conflicting requirements on the same artifact. Audit JSON drives contradiction_resolve."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent

from ..infra import llm
from ..models import RubricItem, StageResult

PROMPT_TMPL = (THIS_DIR.parent / "prompts" / "contradiction_check.md").read_text(encoding="utf-8")
MAX_PAIRS = 40
MAX_PARALLEL_DEFAULT = 6

_ARTIFACT_REGEXES = [
    re.compile(r"/[a-zA-Z0-9_.\-/]+\.[a-zA-Z]{1,8}\b"),
    re.compile(r"/(?:etc|opt|usr|var|srv|run|boot|sys)/[a-zA-Z0-9_.\-/]+"),
    re.compile(r"https?://[^\s,)'\"]+"),
    re.compile(r"\b[A-Z][A-Z0-9_]{3,}\b"),
    re.compile(r"`([^`\n]{2,})`"),
    re.compile(r"'([A-Za-z0-9_.\-/]{3,})'"),
    re.compile(r'"([A-Za-z0-9_.\-/]{3,})"'),
]

_STOPWORDS = {
    "true", "false", "null", "none", "json", "yaml", "http", "https",
    "post", "get", "put", "trajectory", "agent",
    "pass", "fail", "rubric", "criterion", "check", "task", "model",
    "file", "files", "step", "steps", "after", "before",
}

def _extract_artifacts(item: RubricItem) -> set[str]:
    text = f"{item.criterion}\n{item.description}"
    artifacts: set[str] = set()
    for rx in _ARTIFACT_REGEXES:
        for m in rx.findall(text):
            tok = m if isinstance(m, str) else (m[0] if m else "")
            tok = tok.strip().rstrip(".,;:)\"'")
            if len(tok) < 3 or tok.lower() in _STOPWORDS:
                continue
            artifacts.add(tok)
    return artifacts

def _generate_pairs(items: list[RubricItem]
                    ) -> list[tuple[RubricItem, RubricItem, list[str]]]:
    arts_by_item = {it.id: _extract_artifacts(it) for it in items}
    candidates: list[tuple[RubricItem, RubricItem, list[str]]] = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            shared = arts_by_item[a.id] & arts_by_item[b.id]
            if not shared:
                continue
            candidates.append((a, b, sorted(shared)))
    candidates.sort(key=lambda t: -len(t[2]))
    return candidates[:MAX_PAIRS]

def _check_pair(pair: tuple[RubricItem, RubricItem, list[str]]
                ) -> tuple[dict, object]:
    a, b, shared = pair
    body = (PROMPT_TMPL
            .replace("{bucket_a}", a.category or "(unset)")
            .replace("{bucket_b}", b.category or "(unset)")
            .replace("{id_a}", str(a.id))
            .replace("{id_b}", str(b.id))
            .replace("{title_a}", a.criterion)
            .replace("{title_b}", b.criterion)
            .replace("{check_prompt_a}", a.description)
            .replace("{check_prompt_b}", b.description))
    resp = llm.call_with_cache(
        system=("You audit rubric criteria for logical contradictions. "
                "You output strict JSON: one of 'compatible', "
                "'contradiction', or 'overlap' as the verdict, plus a "
                "short explanation. No prose outside the JSON object."),
        trajectory="",
        batch=body,
        max_tokens=512,
        thinking_budget=0,
    )
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"verdict": "parse_error",
                   "explanation": f"non-dict: {resp.text[:200]}"}
    except Exception as exc:
        obj = {"verdict": "parse_error", "explanation": str(exc)[:200]}
    obj["_pair"] = {"id_a": a.id, "id_b": b.id, "shared_artifacts": shared}
    return obj, resp

def run(items: list[RubricItem], *,
        max_parallel: int = MAX_PARALLEL_DEFAULT
        ) -> StageResult:
    """Detect contradictions. Items unchanged. Returns (items, stats, audit)."""
    stats: dict = {
        "input": len(items), "output": len(items),
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "pairs_generated": 0, "pairs_checked": 0,
        "contradictions_found": 0, "overlaps_found": 0,
        "compatible_count": 0, "parse_errors": 0,
    }
    audit: dict = {"pairs": [], "contradictions": [], "overlaps": []}

    if len(items) < 2:
        return StageResult(items=items, stats=stats, audit=audit)

    pairs = _generate_pairs(items)
    stats["pairs_generated"] = len(pairs)
    if not pairs:
        return StageResult(items=items, stats=stats, audit=audit)

    with ThreadPoolExecutor(max_workers=min(max_parallel, len(pairs))) as ex:
        results = list(ex.map(_check_pair, pairs))

    for (a, b, shared), (v, resp) in zip(pairs, results):
        stats["calls"] += 1
        stats["input_tokens"] += resp.input_tokens
        stats["output_tokens"] += resp.output_tokens

        verdict = v.get("verdict")
        entry = {
            "id_a": a.id, "id_b": b.id,
            "category_a": a.category, "category_b": b.category,
            "title_a": a.criterion[:160], "title_b": b.criterion[:160],
            "shared_artifacts": shared,
            "verdict": verdict,
            "explanation": (v.get("explanation") or "")[:400],
            "suggested_resolution": (v.get("suggested_resolution") or "")[:400],
        }
        audit["pairs"].append(entry)

        if verdict == "contradiction":
            stats["contradictions_found"] += 1
            audit["contradictions"].append(entry)
        elif verdict == "overlap":
            stats["overlaps_found"] += 1
            audit["overlaps"].append(entry)
        elif verdict == "compatible":
            stats["compatible_count"] += 1
        else:
            stats["parse_errors"] += 1

    stats["pairs_checked"] = len(pairs)
    return StageResult(items=items, stats=stats, audit=audit)
