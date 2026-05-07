#!/usr/bin/env python3
"""LLM-as-judge evaluation for DATASCI-CODE-2026-019 — DeepSeek MoE Evolution Synthesis.

Reads the agent's report.md plus the two required figures, invokes
Claude Sonnet 4.6 multimodally with the rubric criteria, and produces
a weighted score. Falls back to FAIL on every criterion when the
ANTHROPIC_API_KEY is missing or the anthropic SDK is not installed,
so the test harness still terminates cleanly.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from pathlib import Path

# Pre-compile a regex used to defang unescaped backslashes that Claude
# sometimes emits when its response quotes LaTeX from the agent's report
# (e.g., "\alpha", "\mathcal{L}"). These are not valid JSON escapes and
# crash json.loads with "Invalid \escape" — see the failure mode that
# made every rubric criterion FAIL when the report contained LaTeX.
_INVALID_JSON_ESCAPE = re.compile(r'\\(?!["\\/bfnrtu]|u[0-9A-Fa-f]{4})')


def _safe_json_loads(text: str) -> dict:
    """json.loads with a fallback that doubles invalid backslash escapes.

    LLM responses that echo LaTeX often contain raw `\\alpha`, `\\mathcal`,
    etc. inside string fields, which makes the response invalid JSON.
    First try strict parse; on failure, escape any backslash that is not
    followed by a valid JSON escape character and retry. As a last
    resort, strip backslashes entirely so we still get the verdicts.
    """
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
    print(
        "Warning: anthropic package not installed. LLM judge will return default scores.",
        file=sys.stderr,
    )
    Anthropic = None


GRADING_PROMPT = """\
You are an expert scientific evaluator grading an AI agent's literature-synthesis \
report. The agent was asked to integrate three primary anchor papers from the \
DeepSeek series — DeepSeek-V2 (arXiv:2405.04434), DeepSeek-V3 (arXiv:2412.19437), \
and the DeepSeek-V4 preview — and produce a thematic synthesis covering \
(i) KV-cache compression in attention, (ii) MoE routing and load balancing, and \
(iii) residual-topology constraints for trillion-parameter stability.

The agent's deliverables are:
  * report.md — six required sections (Scope, Methods Across Sources, Findings, \
    Disagreements, Gaps, Future Work) followed by ## References, >= 2500 words \
    body, >= 10 distinct (author, year) citations.
  * figures/methodology_comparison.png — table-as-figure with three rows (one per \
    anchor paper) and at least seven design-axis columns.
  * figures/finding_map.png — bipartite/annotated diagram showing each paper's \
    innovations and at least two cross-paper *disagreements* visually flagged.
  * answer.json — exact JSON schema with `papers`, `hyperparameters`, \
    `computed_metrics`, and `evidence`; every evidence record must include \
    source, locator, claim, and value.

## Agent's Report (truncated to 60k chars):
{report_text}

## Agent's answer.json:
{answer_text}

## Rubric Criteria:
{rubric_text}

For EACH criterion, return a binary PASS or FAIL. This is an all-or-nothing \
rubric. Award PASS only when the agent's deliverables explicitly satisfy every \
sub-check in the criterion. Award FAIL when any required number, mechanism, \
locator, field, equation, figure feature, or cross-paper explanation is \
missing, wrong, unsupported, or only implied.

Strict grading rules:
  * Do not give partial credit. A criterion with four required constants and \
    three correct constants is FAIL.
  * Do not infer from nearby text. The report.md, answer.json, or figure must \
    contain the requested evidence explicitly.
  * Broad paper-level citations such as "(DeepSeek-AI, 2026)" are insufficient \
    for criteria that require section, table, equation, or figure locators.
  * A criterion that requires source evidence must include both the requested \
    value and a specific locator in the relevant source paper.
  * A criterion that requires cross-paper reasoning must compare at least two \
    anchor papers or derive a value from multiple sources, not merely list \
    paper-by-paper facts.
  * For figure criteria, PASS only if the visible image itself contains the \
    requested rows, links, labels, or disagreement cues.
  * If the relevant section of report.md is absent or truncated and answer.json \
    does not contain the missing evidence, return FAIL.

Return your evaluation as a JSON object with this exact structure:
{{
  "criteria_results": [
    {{
      "criterion_number": <int>,
      "verdict": "PASS" | "FAIL",
      "explanation": "<brief reason citing concrete evidence or the missing sub-check, <= 80 words>"
    }}
  ]
}}

Return ONLY the JSON object, no other text. Inside the explanation \
strings, write all math, parameter symbols, and equations in plain ASCII \
(e.g., 'alpha_1 = 0.003', 'd_c = 512', 'B_l <= 1') and DO NOT include \
raw LaTeX or backslashes (no dollar-delimited math, no curly braces \
around math symbols). Backslash characters and unbalanced braces break \
JSON parsing of the response.
"""


def format_rubric(rubrics: list) -> str:
    """Format rubric criteria for the grading prompt."""
    lines = []
    for r in rubrics:
        lines.append(
            f"{r['id']}. [{r['category']}] (weight {r['weight']}): {r['criterion']}"
        )
        lines.append(f"   Check description: {r['description']}")
        lines.append("")
    return "\n".join(lines)


FIGURE_LABELS = {
    "methodology_comparison.png":
        "Figure 1: Methodology comparison table (3 rows for V2/V3/V4-Pro, "
        ">=7 design-axis columns; cells must be legible without overflow).",
    "finding_map.png":
        "Figure 2: Cross-paper finding map (3 anchor papers linked to their "
        "innovations and predecessor mechanisms; >=2 cross-paper disagreements "
        "visually flagged).",
}


def run_llm_judge(report_text: str, answer_text: str, rubrics: list, figure_paths: dict) -> dict:
    """Invoke Claude Sonnet 4.6 multimodally to grade against the rubric."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or Anthropic is None:
        return {
            "criteria_results": [
                {
                    "criterion_number": r["id"],
                    "verdict": "FAIL",
                    "explanation": "LLM judge unavailable (no API key or anthropic SDK).",
                }
                for r in rubrics
            ],
            "error": "LLM judge unavailable",
        }

    client = Anthropic(api_key=api_key)
    rubric_text = format_rubric(rubrics)
    # Lift the report-truncation cap from 16k to 60k chars. The report has
    # to be >= 2500 words (instruction.md), which is ~25-30k chars; previous
    # 16k cap silently chopped the Gaps and Future Work sections, causing
    # the judge to FAIL otherwise-passing criteria with "Cannot verify
    # because the relevant section is truncated." Anthropic's context
    # comfortably handles 60k chars + ~0.5 MB of base64 figure data.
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
                content.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": img_data},
                })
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
                {
                    "criterion_number": r["id"],
                    "verdict": "FAIL",
                    "explanation": f"LLM judge error: {str(exc)[:120]}",
                }
                for r in rubrics
            ],
            "error": str(exc),
        }


# Binary scoring: each criterion is judged PASS/FAIL.
# Final fraction = sum(weight for PASS criteria) / sum(weight).
# Legacy 0..4 scores are still accepted for archived judge runs, but only
# an exemplary 4 receives full credit under this all-or-nothing rubric.
MAX_SCORE_PER_CRITERION = 4


def compute_score(criteria_results: list, rubrics: list) -> dict:
    rubric_map = {r["id"]: r for r in rubrics}
    total_weight = sum(r["weight"] for r in rubrics)
    weighted_score_sum = 0.0
    for cr in criteria_results:
        cid = cr.get("criterion_number")
        if cid not in rubric_map:
            continue
        weight = rubric_map[cid]["weight"]
        verdict = str(cr.get("verdict", "")).upper()
        if verdict == "PASS":
            weighted_score_sum += weight
        elif "score" in cr:
            try:
                raw = int(cr["score"])
            except (TypeError, ValueError):
                raw = 0
            raw = max(0, min(MAX_SCORE_PER_CRITERION, raw))
            if raw == MAX_SCORE_PER_CRITERION:
                weighted_score_sum += weight
        elif cr.get("verdict") is True:
            # Defensive fallback for boolean PASS encodings.
            weighted_score_sum += weight
    score_fraction = weighted_score_sum / total_weight if total_weight > 0 else 0.0
    return {
        "total_score": weighted_score_sum,
        "max_score": float(total_weight),
        "score_fraction": score_fraction,
    }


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
    figure_paths = {
        fname: str(figure_dir / fname)
        for fname in FIGURE_LABELS
        if (figure_dir / fname).is_file()
    }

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
    print(
        f"LLM judge score: {score_info['score_fraction']:.2f} "
        f"({score_info['total_score']}/{score_info['max_score']})"
    )


if __name__ == "__main__":
    main()
