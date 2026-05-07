#!/usr/bin/env python3
"""LLM-as-Judge driver for CHEM-2026-001.

Loads tests/rubric.json, sends the agent's report + code + figure (as base64)
to Claude Sonnet 4.6 per rubric item, and aggregates a weighted 0.0-1.0
score as `score_fraction`.

Required env: ANTHROPIC_API_KEY. Model: claude-sonnet-4-6.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path

try:
    from anthropic import Anthropic
except ImportError:  # pragma: no cover
    Anthropic = None  # type: ignore


JUDGE_MODEL = "claude-sonnet-4-6"
MAX_TOKENS_PER_ITEM = 400


PER_ITEM_TEMPLATE = """You are evaluating whether an AI agent's response to a computational chemistry / numerical methods task
satisfies a specific rubric criterion. Answer YES or NO, with a one-sentence justification.

Criterion (category: {category}, weight: {weight}):
{criterion}

Description / verification guidance:
{description}

{source_block}

Agent artifacts follow. Judge the criterion strictly - if the criterion requires a
specific value or structure, confirm that value or structure is present.
Respond in this exact format:

VERDICT: YES
JUSTIFICATION: <one sentence>

or

VERDICT: NO
JUSTIFICATION: <one sentence>
"""


def _encode_png(path: Path) -> dict | None:
    if not path.exists():
        return None
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": data},
    }


def _load_text(path: Path, limit_chars: int = 25_000) -> str:
    if not path.exists():
        return "(file missing)"
    text = path.read_text(errors="replace")
    if len(text) > limit_chars:
        text = text[:limit_chars] + "\n...[truncated]..."
    return text


def _judge_one(client, item: dict, report_text: str, code_text: str, figure_block: dict | None) -> dict:
    source = item.get("source") or ""
    source_block = f"Source for verification: {source}" if source else "Source for verification: (none)"
    prompt = PER_ITEM_TEMPLATE.format(
        category=item["category"],
        weight=item["weight"],
        criterion=item["criterion"],
        description=item.get("description", ""),
        source_block=source_block,
    )
    content: list = [
        {"type": "text", "text": prompt},
        {"type": "text", "text": f"--- report.md ---\n{report_text}"},
        {"type": "text", "text": f"--- spin_mint_pipeline.py ---\n{code_text}"},
    ]
    if figure_block is not None:
        content.append({"type": "text", "text": "--- energy_drift.png (image below) ---"})
        content.append(figure_block)

    try:
        resp = client.messages.create(
            model=JUDGE_MODEL,
            max_tokens=MAX_TOKENS_PER_ITEM,
            messages=[{"role": "user", "content": content}],
        )
        raw = resp.content[0].text if resp.content else ""
    except Exception as exc:  # pragma: no cover
        return {"verdict": "ERROR", "justification": repr(exc), "awarded": False}

    verdict = "NO"
    justification = raw.strip()
    for line in raw.splitlines():
        line_stripped = line.strip()
        if line_stripped.upper().startswith("VERDICT:"):
            verdict = "YES" if "YES" in line_stripped.upper() else "NO"
        elif line_stripped.upper().startswith("JUSTIFICATION:"):
            justification = line_stripped.split(":", 1)[1].strip()
    return {"verdict": verdict, "justification": justification, "awarded": verdict == "YES"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-output", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    rubric = json.loads(Path(args.rubric).read_text())["rubrics"]
    root = Path(args.agent_output)
    report_text = _load_text(root / "report.md")
    code_text = _load_text(root / "code" / "spin_mint_pipeline.py")
    figure_block = _encode_png(root / "figures" / "energy_drift.png")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    per_item: list[dict] = []
    total_weight = 0
    awarded_weight = 0

    if Anthropic is None or not api_key:
        # Graceful degradation: keyword heuristic when no API key.
        for item in rubric:
            total_weight += item["weight"]
            hit = any(
                kw.lower() in report_text.lower()
                for kw in item["criterion"].split()[:4]
                if len(kw) > 4
            )
            per_item.append(
                {
                    "id": item["id"],
                    "category": item["category"],
                    "weight": item["weight"],
                    "verdict": "YES" if hit else "NO",
                    "justification": "Fallback heuristic (no ANTHROPIC_API_KEY or anthropic SDK).",
                    "awarded": bool(hit),
                }
            )
            if hit:
                awarded_weight += item["weight"]
    else:
        client = Anthropic(api_key=api_key)
        for item in rubric:
            total_weight += item["weight"]
            judged = _judge_one(client, item, report_text, code_text, figure_block)
            per_item.append({"id": item["id"], "category": item["category"], "weight": item["weight"], **judged})
            if judged["awarded"]:
                awarded_weight += item["weight"]

    score = (awarded_weight / total_weight) if total_weight else 0.0
    out = {
        "score_fraction": round(score, 4),
        "awarded_weight": awarded_weight,
        "total_weight": total_weight,
        "per_item": per_item,
    }
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
