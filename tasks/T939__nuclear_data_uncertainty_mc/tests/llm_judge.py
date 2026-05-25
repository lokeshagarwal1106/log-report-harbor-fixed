#!/usr/bin/env python3
"""LLM-as-judge evaluation for PHYS-LIT-2026-002 — Nuclear-Data Error Budget Synthesis.

Reads the agent's report.md, answer.json, and the two required figures, invokes
Claude Sonnet 4.6 multimodally with the rubric criteria, and produces a weighted
binary (PASS/FAIL) score. Fails closed (FAIL on every criterion, score 0.0) when
ANTHROPIC_API_KEY is missing or the anthropic SDK is unavailable, so CI never
silently substitutes a different grader.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from pathlib import Path

_INVALID_JSON_ESCAPE = re.compile(r'\\(?!["\\/bfnrtu]|u[0-9A-Fa-f]{4})')


def _safe_json_loads(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return json.loads(_INVALID_JSON_ESCAPE.sub(r"\\\\", text))
        except json.JSONDecodeError:
            return json.loads(text.replace("\\", ""))


try:
    from anthropic import Anthropic
except ImportError:
    print("Warning: anthropic package not installed. LLM judge fails closed.", file=sys.stderr)
    Anthropic = None


GRADING_PROMPT = """\
You are an expert reactor-physics evaluator grading an AI agent's literature-synthesis \
report. The agent was asked to integrate three primary source papers on nuclear-data \
uncertainty, sensitivity, and representation in Monte Carlo neutron transport (all three bundled \
with the task); the agent had to extract \
every fact, equation, numeric value, citation, and limitation from those papers itself. \
Do NOT assume any specific paper content, formula, value, or conclusion in this framing — \
judge only what the agent's deliverables actually contain, against the rubric criteria \
below. Each rubric criterion states its own pass condition and the specific evidence it \
requires; treat those criteria as the sole source of truth for what is correct.

The agent's deliverables are:
  * report.md — six sections (Scope, Methods Across Sources, Findings, Disagreements, Gaps, \
Future Work) then ## References, >= 2000 words, >= 8 distinct (author, year) citations.
  * answer.json — keys papers / computed_metrics / evidence.
  * figures/methodology_comparison.png and figures/error_budget_map.png.

## Agent's Report (truncated to 60k chars):
{report_text}

## Agent's answer.json:
{answer_text}

## Rubric Criteria:
{rubric_text}

For EACH criterion return a binary PASS or FAIL. Award PASS only when the agent's \
deliverables explicitly satisfy every sub-check in the criterion. A criterion that \
names a specific technique is satisfied by any technique that solves the same \
underlying problem, but the cross-paper reasoning, derivations, and numeric results it \
asks for must be present and correct.

Strict grading rules:
  * No partial credit. If a criterion requires a derivation and a numeric verification \
and only one is present, it is FAIL.
  * Do not infer from nearby text; the report, answer.json, or figure must contain the \
requested evidence explicitly.
  * A criterion requiring cross-paper reasoning must compare at least two anchor papers \
or derive a value from multiple sources, not merely list paper-by-paper facts.
  * For figure criteria, PASS only if the visible image contains the requested rows, \
groupings, or disagreement cues.

Return your evaluation as a JSON object with this exact structure:
{{
  "criteria_results": [
    {{"criterion_number": <int>, "verdict": "PASS" | "FAIL", "explanation": "<<= 80 words>"}}
  ]
}}

Return ONLY the JSON object, no other text. Inside the explanation strings, write all \
math in plain ASCII (e.g., 'a = b / c', 'x_crit = x_0 * f') and DO NOT include raw LaTeX \
or backslashes; backslashes break JSON parsing.
"""


FIGURE_LABELS = {
    "methodology_comparison.png":
        "Figure 1: Methodology comparison table (one row per source paper; at least six "
        "columns covering the error budget characterized, mechanism, single-calculation/"
        "efficiency claim, degradation regime, benchmark, and headline magnitude).",
    "error_budget_map.png":
        "Figure 2: Error-budget map grouping the three methods by the error budget they "
        "address (physical uncertainty vs numerical representation) and flagging at least "
        "two cross-paper contrasts with a distinct visual cue.",
}


def format_rubric(rubrics: list) -> str:
    lines = []
    for r in rubrics:
        lines.append(f"{r['id']}. [{r['category']}] (weight {r['weight']}): {r['criterion']}")
        lines.append(f"   Check description: {r['description']}")
        lines.append("")
    return "\n".join(lines)


def run_llm_judge(report_text: str, answer_text: str, rubrics: list, figure_paths: dict) -> dict:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or Anthropic is None:
        return {
            "criteria_results": [
                {"criterion_number": r["id"], "verdict": "FAIL",
                 "explanation": "LLM judge unavailable (no API key or anthropic SDK)."}
                for r in rubrics
            ],
            "error": "LLM judge unavailable",
        }

    client = Anthropic(api_key=api_key)
    rubric_text = format_rubric(rubrics)
    prompt_text = GRADING_PROMPT.format(
        report_text=report_text[:60000],
        answer_text=answer_text[:20000],
        rubric_text=rubric_text,
    )

    content = []
    if figure_paths:
        content.append({"type": "text", "text": "The agent produced the following figures:"})
        for fname, label in FIGURE_LABELS.items():
            fpath = figure_paths.get(fname)
            if fpath and Path(fpath).exists():
                img_data = base64.standard_b64encode(Path(fpath).read_bytes()).decode("utf-8")
                content.append({"type": "text", "text": f"\n{label}:"})
                content.append({"type": "image",
                                "source": {"type": "base64", "media_type": "image/png", "data": img_data}})
            else:
                content.append({"type": "text", "text": f"\n{label}: [MISSING]"})
    content.append({"type": "text", "text": prompt_text})

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=12288,
            messages=[{"role": "user", "content": content}],
        )
        response_text = response.content[0].text.strip()
        if response_text.startswith("```"):
            response_text = response_text.split("```")[1]
            if response_text.startswith("json"):
                response_text = response_text[4:]
        return _safe_json_loads(response_text)
    except Exception as exc:
        return {
            "criteria_results": [
                {"criterion_number": r["id"], "verdict": "FAIL",
                 "explanation": f"LLM judge error: {str(exc)[:120]}"}
                for r in rubrics
            ],
            "error": str(exc),
        }


def compute_score(criteria_results: list, rubrics: list) -> dict:
    rubric_map = {r["id"]: r for r in rubrics}
    total_weight = sum(r["weight"] for r in rubrics)
    weighted = 0.0
    for cr in criteria_results:
        cid = cr.get("criterion_number")
        if cid not in rubric_map:
            continue
        if str(cr.get("verdict", "")).upper() == "PASS" or cr.get("verdict") is True:
            weighted += rubric_map[cid]["weight"]
    frac = weighted / total_weight if total_weight > 0 else 0.0
    return {"total_score": weighted, "max_score": float(total_weight), "score_fraction": frac}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-output", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    output_dir = Path(args.agent_output)
    rubrics = json.loads(Path(args.rubric).read_text())["rubrics"]

    report_path = output_dir / "report.md"
    report_text = report_path.read_text() if report_path.is_file() else "(No report found)"
    answer_path = output_dir / "answer.json"
    answer_text = answer_path.read_text() if answer_path.is_file() else "(No answer.json found)"

    figure_dir = output_dir / "figures"
    figure_paths = {f: str(figure_dir / f) for f in FIGURE_LABELS if (figure_dir / f).is_file()}

    judge_result = run_llm_judge(report_text, answer_text, rubrics, figure_paths)
    criteria_results = judge_result.get("criteria_results", [])
    score_info = compute_score(criteria_results, rubrics)

    result = {
        "criteria_results": criteria_results,
        "total_score": score_info["total_score"],
        "max_score": score_info["max_score"],
        "score_fraction": score_info["score_fraction"],
    }
    if "error" in judge_result:
        result["error"] = judge_result["error"]
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"LLM judge score: {score_info['score_fraction']:.2f} "
          f"({score_info['total_score']}/{score_info['max_score']})")


if __name__ == "__main__":
    main()
