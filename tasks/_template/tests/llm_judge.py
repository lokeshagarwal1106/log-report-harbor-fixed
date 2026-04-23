#!/usr/bin/env python3
"""LLM-as-judge evaluation for PHYS-2025-001.

Reads the agent's report.md and code, invokes Claude to grade against
the rubric criteria, and produces a weighted score.
"""
import argparse
import json
import os
import sys
from pathlib import Path

try:
    from anthropic import Anthropic
except ImportError:
    print("Warning: anthropic package not installed. LLM judge will return default scores.", file=sys.stderr)
    Anthropic = None


GRADING_PROMPT = """\
You are an expert scientific evaluator grading an AI agent's work on a \
numerical linear algebra research task about randomized tensor GMRES methods \
with sketched Einstein products.

The agent was asked to:
1. Research tensor Krylov methods and randomized sketching
2. Implement sketched and exact GMRES algorithms
3. Compute a certification ratio comparing the two methods
4. Write a scientific report

## Agent's Report:
{report_text}

## Agent's Code:
{code_text}

## Rubric Criteria:
{rubric_text}

For EACH criterion, determine if it is satisfied (PASS) or not (FAIL).
Be strict but fair. A criterion is PASS only if the agent clearly demonstrates \
the required understanding or implementation.

Return your evaluation as a JSON object with this exact structure:
{{
  "criteria_results": [
    {{
      "criterion_number": <int>,
      "verdict": "PASS" or "FAIL",
      "explanation": "<brief reason>"
    }}
  ]
}}

Return ONLY the JSON object, no other text.
"""


def format_rubric(rubrics: list) -> str:
    """Format rubric criteria for the grading prompt."""
    lines = []
    for r in rubrics:
        lines.append(
            f"{r['id']}. [{r['category']}] (weight {r['weight']}): {r['criterion']}"
        )
        lines.append(f"   Description: {r['description']}")
        lines.append("")
    return "\n".join(lines)


def run_llm_judge(report_text: str, code_text: str, rubrics: list,
                  figure_paths: dict = None) -> dict:
    """Invoke Claude to grade the agent's work (multimodal: text + figures)."""
    import base64

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or Anthropic is None:
        return {
            "criteria_results": [
                {
                    "criterion_number": r["id"],
                    "verdict": "FAIL",
                    "explanation": "LLM judge unavailable (no API key or anthropic package)",
                }
                for r in rubrics
            ],
            "error": "LLM judge unavailable",
        }

    client = Anthropic(api_key=api_key)

    rubric_text = format_rubric(rubrics)
    prompt_text = GRADING_PROMPT.format(
        report_text=report_text[:10000],
        code_text=code_text[:6000],
        rubric_text=rubric_text,
    )

    # Build multimodal content: figures + grading prompt
    figure_labels = {
        "convergence.png": "Figure 1: Convergence plot (residual vs iteration, should use log scale)",
        "embedding_quality.png": "Figure 2: Embedding quality (epsilon vs sketch dimension)",
        "timing.png": "Figure 3: Wall-clock timing comparison",
        "certification.png": "Figure 4: Certification ratio vs sketch dimension",
    }

    content = []
    if figure_paths:
        content.append({"type": "text", "text": "The agent produced the following figures:"})
        for fname, label in figure_labels.items():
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
            max_tokens=8192,
            messages=[{"role": "user", "content": content}],
        )
        response_text = response.content[0].text.strip()

        # Parse JSON from response (handle potential markdown wrapping)
        if response_text.startswith("```"):
            response_text = response_text.split("```")[1]
            if response_text.startswith("json"):
                response_text = response_text[4:]
        result = json.loads(response_text)
        return result

    except Exception as e:
        return {
            "criteria_results": [
                {
                    "criterion_number": r["id"],
                    "verdict": "FAIL",
                    "explanation": f"LLM judge error: {str(e)[:100]}",
                }
                for r in rubrics
            ],
            "error": str(e),
        }


def compute_score(criteria_results: list, rubrics: list) -> dict:
    """Compute weighted score from criteria verdicts."""
    rubric_map = {r["id"]: r for r in rubrics}
    total_weight = sum(r["weight"] for r in rubrics)
    pass_weight = 0

    for cr in criteria_results:
        cid = cr.get("criterion_number")
        if cid in rubric_map and cr.get("verdict") == "PASS":
            pass_weight += rubric_map[cid]["weight"]

    return {
        "total_score": pass_weight,
        "max_score": total_weight,
        "score_fraction": pass_weight / total_weight if total_weight > 0 else 0.0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-output", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    output_dir = Path(args.agent_output)
    rubric_data = json.loads(Path(args.rubric).read_text())
    rubrics = rubric_data["rubrics"]

    # Read agent outputs
    report_path = output_dir / "report.md"
    code_path = output_dir / "code" / "tensor_gmres.py"

    figure_dir = output_dir / "figures"
    figure_names = ["convergence.png", "embedding_quality.png", "timing.png", "certification.png"]

    report_text = report_path.read_text() if report_path.exists() else "(No report found)"
    code_text = code_path.read_text() if code_path.exists() else "(No code found)"

    # Collect all figure paths
    fig_paths = {}
    for fname in figure_names:
        fpath = figure_dir / fname
        if fpath.exists():
            fig_paths[fname] = str(fpath)

    # Run LLM judge (multimodal: text + all figures)
    judge_result = run_llm_judge(report_text, code_text, rubrics, figure_paths=fig_paths)
    criteria_results = judge_result.get("criteria_results", [])

    # Compute score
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
    print(f"LLM judge score: {score_info['score_fraction']:.2f} ({score_info['total_score']}/{score_info['max_score']})")


if __name__ == "__main__":
    main()
