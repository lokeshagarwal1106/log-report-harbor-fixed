#!/usr/bin/env python3
"""Rubric merit reviewer — LLM-as-judge that evaluates every item of the
synth-generated rubric on TWELVE quality dimensions (A–L) plus four
cross-rubric dimensions (W1–W4), per
`prompt/rubric_quality_review.md`.

This is the SciCode adaptation of the rubric-item-QC framework originally
authored for the code-onboarding benchmark project. Critical dimensions —
single score ≤ 5 drops the recommendation to REJECT — are:

    K (Validity — expert satisfies)
    E (Atomic — single fact / stacking)
    I (Grader-Decidable from artifacts + trajectory)
    J (Specific and Testable)

Usage:
    python3 rubric_quality_check.py <task_dir>

Reads:
    <task_dir>/tests/synth/rubric.json
    <task_dir>/tests/synth/rubric_eval.json
    <task_dir>/instruction.md
    <task_dir>/golden_solution.md
    <task_dir>/tests/check_programmatic.py  (optional)
    <task_dir>/tests/check_structural.py    (optional)
    .github/scripts/rubric_synth/prompt/rubric_quality_review.md

Writes:
    <task_dir>/tests/synth/rubric_quality.json
    Also prints the JSON to stdout. Calibration soft-warns via ::warning::.

Env:
    ANTHROPIC_API_KEY  (or OPENAI_API_KEY if --model is a gpt-* model)
"""
from __future__ import annotations
import argparse, json, os, re, sys
from pathlib import Path

DEFAULT_MODEL = "claude-sonnet-4-6"
CRITICAL_DIMENSIONS = (
    "K_validity_expert_satisfies",
    "E_atomic_single_fact",
    "I_grader_decidable",
    "J_specific_and_testable",
)
PROMPT_FILE = Path(__file__).parent / "prompt" / "rubric_quality_review.md"


def read_or_empty(p: Path, limit: int = 60_000) -> str:
    if not p.is_file():
        return f"(no {p.name})"
    txt = p.read_text(encoding="utf-8", errors="replace")
    if len(txt) > limit:
        txt = txt[:limit] + f"\n\n... [truncated; original {len(txt)} chars]"
    return txt


def _find_trajectory(task_dir: Path) -> Path | None:
    """Find the first eval/*/run/trajectory.json — prefer gpt-5 then gpt-5.5."""
    for model in ("gpt-5", "gpt-5.5"):
        p = task_dir / "eval" / model / "run" / "trajectory.json"
        if p.is_file():
            return p
    # Fallback: any eval/<model>/run/trajectory.json
    for p in sorted((task_dir / "eval").glob("*/run/trajectory.json")) if (task_dir / "eval").is_dir() else []:
        return p
    return None


def _task_level(task_dir: Path) -> str:
    """Extract declared task level from task.toml so the wide W6 dim has the hint."""
    toml = task_dir / "task.toml"
    if not toml.is_file():
        return "(no task.toml)"
    try:
        txt = toml.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return "(unreadable task.toml)"
    import re as _re
    m = _re.search(r"^\s*level\s*=\s*(\d+)", txt, _re.MULTILINE)
    return m.group(1) if m else "(level not set)"


def build_prompt(task_dir: Path) -> str:
    if not PROMPT_FILE.is_file():
        sys.exit(f"missing prompt file: {PROMPT_FILE}")
    review_prompt = PROMPT_FILE.read_text(encoding="utf-8")

    rubric_json = task_dir / "tests" / "synth" / "rubric.json"
    if not rubric_json.is_file():
        sys.exit(f"missing {rubric_json}")

    traj_path = _find_trajectory(task_dir)
    traj_block = read_or_empty(traj_path, limit=80_000) if traj_path else "(no trajectory.json found — score C and W8 as best-effort and note 'no trajectory' in feedback)"

    parts = [
        review_prompt,
        "",
        "# Task Context",
        "",
        f"## Declared task level (from task.toml): {_task_level(task_dir)}",
        "",
        "## instruction.md",
        f"<instruction>\n{read_or_empty(task_dir / 'instruction.md')}\n</instruction>",
        "",
        "## golden_solution.md (the EXPERT'S solution — must satisfy every valid rubric item)",
        f"<golden_solution>\n{read_or_empty(task_dir / 'golden_solution.md')}\n</golden_solution>",
        "",
        "## Deterministic checks (rubric items must COMPLEMENT, not duplicate these)",
        f"<check_programmatic>\n{read_or_empty(task_dir / 'tests' / 'check_programmatic.py')}\n</check_programmatic>",
        f"<check_structural>\n{read_or_empty(task_dir / 'tests' / 'check_structural.py')}\n</check_structural>",
        "",
        "## TRAJECTORY (compressed — for dimensions C, W8, K signal-checking)",
        f"<trajectory>\n{traj_block}\n</trajectory>",
        "",
        "## Rubric being reviewed",
        f"<rubric>\n{read_or_empty(rubric_json, limit=120_000)}\n</rubric>",
        "",
        "Now produce the JSON output as specified.",
    ]
    return "\n".join(parts)


def call_claude(prompt: str, model: str) -> str:
    import anthropic
    client = anthropic.Anthropic()
    # 32K is enough for ~50 rubric items at 600 tokens each. SciCode rubrics
    # should be 10-15 items so this is generous, but expert-written rubrics
    # (which the bot ones are calibrated against) can run 30+.
    #
    # The Anthropic SDK forces streaming for any request whose max_tokens
    # could plausibly exceed the 10-minute non-streaming ceiling; large
    # outputs hit that easily.
    chunks: list[str] = []
    with client.messages.stream(
        model=model,
        max_tokens=32_000,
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
        max_completion_tokens=32_000,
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


def calibration_block(task_dir: Path) -> dict:
    re_path = task_dir / "tests" / "synth" / "rubric_eval.json"
    out = {"baseline_score": None, "in_range": None, "range": [0.4, 0.6], "note": ""}
    if not re_path.is_file():
        out["note"] = f"missing {re_path}"
        return out
    try:
        d = json.loads(re_path.read_text())
    except Exception as e:
        out["note"] = f"parse error: {e}"
        return out
    summary = d.get("summary") or {}
    score = summary.get("average_score_fraction")
    if score is None and d.get("runs"):
        score = (d["runs"][0] or {}).get("score_fraction")
    if not isinstance(score, (int, float)):
        out["note"] = "no average_score_fraction available"
        return out
    out["baseline_score"] = round(float(score), 4)
    out["in_range"] = 0.4 <= score <= 0.6
    return out


def _safe_score(d: dict, key: str) -> int:
    v = (d.get(key) or {}).get("score")
    return v if isinstance(v, int) else 0


def recompute_summary(parsed: dict) -> dict:
    """Recompute summary numbers from the per-item dimensions so downstream
    consumers don't have to trust the LLM's own aggregation."""
    items = parsed.get("items") or []
    s = {
        "n_items": len(items),
        "items_passed": 0,
        "items_needs_revision": 0,
        "items_rejected": 0,
        "stacked_items": 0,
        "items_with_overlap": 0,
        "items_expert_fails": 0,
        "items_with_vague_terms": 0,
        "items_duplicating_programmatic": 0,
        "rewrites_suggested": 0,
    }
    for it in items:
        rec = (it.get("recommendation") or "").upper()
        if rec == "PASS": s["items_passed"] += 1
        elif rec == "NEEDS_REVISION": s["items_needs_revision"] += 1
        elif rec == "REJECT": s["items_rejected"] += 1

        dims = it.get("dimensions") or {}
        if _safe_score(dims, "E_atomic_single_fact") <= 7:
            s["stacked_items"] += 1
        if it.get("overlapping_with"):
            s["items_with_overlap"] += 1
        if (dims.get("K_validity_expert_satisfies") or {}).get("expert_satisfies") is False:
            s["items_expert_fails"] += 1
        if (dims.get("J_specific_and_testable") or {}).get("vague_terms"):
            s["items_with_vague_terms"] += 1
        if _safe_score(dims, "L_no_programmatic_overlap") <= 5:
            s["items_duplicating_programmatic"] += 1
        rw = (it.get("suggested_rewrite") or "").strip().lower()
        if rw and rw != "no rewrite needed":
            s["rewrites_suggested"] += 1
    return s


def main():
    ap = argparse.ArgumentParser(description="12-dimension rubric merit reviewer + calibration soft-check.")
    ap.add_argument("task_dir", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL,
                    help=f"Anthropic or OpenAI model (default: {DEFAULT_MODEL}).")
    ap.add_argument("--provider", choices=("anthropic", "openai"), default=None,
                    help="Override provider auto-detection.")
    ap.add_argument("--output", type=Path, default=None,
                    help="Output path. Defaults to <task_dir>/tests/synth/rubric_quality.json.")
    args = ap.parse_args()

    task_dir = args.task_dir.resolve()
    if not task_dir.is_dir():
        sys.exit(f"not a directory: {task_dir}")

    output_path = args.output or (task_dir / "tests" / "synth" / "rubric_quality.json")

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
        debug_path = output_path.with_suffix(".raw.txt")
        debug_path.parent.mkdir(parents=True, exist_ok=True)
        debug_path.write_text(raw)
        sys.exit(f"failed to parse LLM JSON output: {e}\nraw saved to {debug_path}")

    # Recompute summary deterministically (don't trust LLM aggregation).
    parsed["summary"] = recompute_summary(parsed)

    # Calibration block.
    parsed["calibration"] = calibration_block(task_dir)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(parsed, indent=2, ensure_ascii=False) + "\n")

    cal = parsed["calibration"]
    if cal.get("in_range") is False:
        print(
            f"::warning title=Rubric calibration::baseline_score={cal['baseline_score']} "
            f"outside target range {cal['range']}",
            file=sys.stderr,
        )

    s = parsed.get("summary", {})
    print(
        f"rubric_quality: {s.get('n_items', '?')} items reviewed; "
        f"PASS={s.get('items_passed', 0)} "
        f"NEEDS_REVISION={s.get('items_needs_revision', 0)} "
        f"REJECT={s.get('items_rejected', 0)} | "
        f"stacked={s.get('stacked_items', 0)} "
        f"overlap={s.get('items_with_overlap', 0)} "
        f"expert_fails={s.get('items_expert_fails', 0)} "
        f"vague={s.get('items_with_vague_terms', 0)} "
        f"dup_programmatic={s.get('items_duplicating_programmatic', 0)} "
        f"rewrites={s.get('rewrites_suggested', 0)} | "
        f"calibration={cal.get('baseline_score')} (in_range={cal.get('in_range')})",
        file=sys.stderr,
    )
    print(json.dumps(parsed, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
