#!/usr/bin/env python3
"""Verifier QC — LLM-as-judge that evaluates a SciCode task's verifier
code (`tests/check_programmatic.py`, `tests/check_structural.py`,
`tests/test.sh`, optionally `tests/llm_judge.py`) against ten quality
dimensions, per `prompt.md`.

The aim is to catch verifiers that don't actually check what the
`instruction.md` asks the agent to produce — over-tight tolerances, missing
schema coverage, spurious checks, tests the golden solution would fail.

Usage:
    python3 judge.py <task_dir>

Outputs:
    <task_dir>/tests/synth/verifier_quality.json  (default — workflow-artifact only)
    Also prints the JSON to stdout. Issues are written into the same file
    plus surfaced as ::warning::/::error:: annotations.

Critical dimensions (single score ≤ 5 forces REJECT):
    A — Coverage of Required Outputs
    C — Tolerance Reasonableness
    G — Golden Solution Passes
    J — Anchored to Real Schema

Env:
    ANTHROPIC_API_KEY  (or OPENAI_API_KEY if --model is gpt-*)
"""
from __future__ import annotations
import argparse, json, os, re, sys
from pathlib import Path

DEFAULT_MODEL = "claude-sonnet-4-6"
CRITICAL_DIMENSIONS = (
    "A_coverage_of_required_outputs",
    "C_tolerance_reasonableness",
    "G_golden_solution_passes",
    "J_anchored_to_real_schema",
)
PROMPT_FILE = Path(__file__).parent / "prompt.md"


def read_or_empty(p: Path | None, limit: int = 60_000) -> str:
    if p is None or not p.is_file():
        return f"(no {p.name if p else 'file'})"
    txt = p.read_text(encoding="utf-8", errors="replace")
    if len(txt) > limit:
        txt = txt[:limit] + f"\n\n... [truncated; original {len(txt)} chars]"
    return txt


def build_prompt(task_dir: Path) -> str:
    if not PROMPT_FILE.is_file():
        sys.exit(f"missing prompt file: {PROMPT_FILE}")
    review = PROMPT_FILE.read_text(encoding="utf-8")

    tests = task_dir / "tests"
    if not (tests / "check_structural.py").is_file():
        sys.exit(f"missing required {tests/'check_structural.py'}")
    if not (tests / "test.sh").is_file():
        sys.exit(f"missing required {tests/'test.sh'}")

    solution_answer = task_dir / "solution" / "answer.json"
    parts = [
        review,
        "",
        "# Task Context",
        "",
        "## instruction.md",
        f"<instruction>\n{read_or_empty(task_dir / 'instruction.md')}\n</instruction>",
        "",
        "## task.toml",
        f"<task_toml>\n{read_or_empty(task_dir / 'task.toml')}\n</task_toml>",
        "",
        "## golden_solution.md",
        f"<golden_solution>\n{read_or_empty(task_dir / 'golden_solution.md')}\n</golden_solution>",
        "",
        "## solution/answer.json (concrete golden output the verifier should accept)",
        f"<solution_answer_json>\n{read_or_empty(solution_answer, limit=40_000)}\n</solution_answer_json>",
        "",
        "## tests/check_programmatic.py",
        f"<check_programmatic>\n{read_or_empty(tests / 'check_programmatic.py')}\n</check_programmatic>",
        "",
        "## tests/check_structural.py",
        f"<check_structural>\n{read_or_empty(tests / 'check_structural.py')}\n</check_structural>",
        "",
        "## tests/test.sh",
        f"<test_sh>\n{read_or_empty(tests / 'test.sh')}\n</test_sh>",
        "",
        "## tests/llm_judge.py (optional context — not the primary review target)",
        f"<llm_judge>\n{read_or_empty(tests / 'llm_judge.py', limit=20_000)}\n</llm_judge>",
        "",
        "Now produce the JSON output as specified.",
    ]
    return "\n".join(parts)


def call_claude(prompt: str, model: str) -> str:
    import anthropic
    client = anthropic.Anthropic()
    chunks: list[str] = []
    with client.messages.stream(
        model=model,
        max_tokens=24_000,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        for text in stream.text_stream:
            chunks.append(text)
    return "".join(chunks)


def call_openai(prompt: str, model: str) -> str:
    from openai import OpenAI
    client = OpenAI()
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_completion_tokens=24_000,
    )
    return resp.choices[0].message.content or ""


def extract_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object found in model output")
    return json.loads(text[start : end + 1])


def derive_recommendation(parsed: dict) -> str:
    """Recompute recommendation from dimension scores so we don't trust LLM aggregation."""
    dims = parsed.get("dimensions") or {}
    scores = [(dims.get(k) or {}).get("score", 0) for k in dims.keys()]
    total = sum(s for s in scores if isinstance(s, int))
    parsed["total_score"] = total
    parsed["max_score"] = 100
    crit_low = any(
        isinstance((dims.get(k) or {}).get("score"), int) and dims[k]["score"] <= 5
        for k in CRITICAL_DIMENSIONS
    )
    crit_seven = any(
        (dims.get(k) or {}).get("score") == 7
        for k in CRITICAL_DIMENSIONS
    )
    if total < 70 or crit_low:
        rec = "REJECT"
    elif total < 80 or crit_seven:
        rec = "NEEDS_REVISION"
    else:
        rec = "PASS"
    parsed["recommendation"] = rec
    return rec


def emit_annotations(parsed: dict):
    """Surface critical issues as GitHub Actions annotations."""
    for issue in (parsed.get("issues") or []):
        sev = (issue.get("severity") or "info").lower()
        file_ = issue.get("file") or ""
        loc = issue.get("location") or ""
        msg = issue.get("issue") or ""
        if sev == "critical":
            print(f"::error file={file_}::{loc}: {msg}", file=sys.stderr)
        elif sev == "warning":
            print(f"::warning file={file_}::{loc}: {msg}", file=sys.stderr)
        else:
            print(f"::notice file={file_}::{loc}: {msg}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="Verifier QC (LLMaaJ on check_*.py + test.sh).")
    ap.add_argument("task_dir", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--provider", choices=("anthropic", "openai"), default=None)
    ap.add_argument("--output", type=Path, default=None,
                    help="Output path. Defaults to <task_dir>/tests/synth/verifier_quality.json.")
    args = ap.parse_args()

    task_dir = args.task_dir.resolve()
    if not task_dir.is_dir():
        sys.exit(f"not a directory: {task_dir}")

    output_path = args.output or (task_dir / "tests" / "synth" / "verifier_quality.json")

    prompt = build_prompt(task_dir)

    provider = args.provider or ("anthropic" if "claude" in args.model.lower() else "openai")
    try:
        if provider == "anthropic":
            if not os.environ.get("ANTHROPIC_API_KEY"):
                sys.exit("ANTHROPIC_API_KEY not set")
            raw = call_claude(prompt, args.model)
        else:
            if not os.environ.get("OPENAI_API_KEY"):
                sys.exit("OPENAI_API_KEY not set")
            raw = call_openai(prompt, args.model)
    except Exception as e:
        sys.exit(f"LLM call failed: {e}")

    try:
        parsed = extract_json(raw)
    except Exception as e:
        debug = output_path.with_suffix(".raw.txt")
        debug.parent.mkdir(parents=True, exist_ok=True)
        debug.write_text(raw)
        sys.exit(f"failed to parse LLM JSON output: {e}\nraw saved to {debug}")

    rec = derive_recommendation(parsed)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(parsed, indent=2, ensure_ascii=False) + "\n")

    emit_annotations(parsed)

    # Surface summary to action log.
    dims = parsed.get("dimensions") or {}
    crit_summary = " ".join(
        f"{k.split('_', 1)[0]}={(dims.get(k) or {}).get('score', '?')}"
        for k in CRITICAL_DIMENSIONS
    )
    print(
        f"verifier_quality: total={parsed.get('total_score')}/{parsed.get('max_score')} "
        f"recommendation={rec} | critical: {crit_summary} | "
        f"issues={len(parsed.get('issues') or [])}",
        file=sys.stderr,
    )
    print(json.dumps(parsed, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
