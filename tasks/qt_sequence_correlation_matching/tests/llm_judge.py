#!/usr/bin/env python3
"""LLM-as-Judge driver for MATH-CODE-2026-007.

Loads tests/rubric.json, sends the agent's report + code + figure (as base64)
to Claude Sonnet 4.6 per rubric item, and aggregates a weighted 0.0--1.0
score as `score_fraction`.

Required env: ANTHROPIC_API_KEY. Model: claude-sonnet-4-6.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
from pathlib import Path

try:
    from anthropic import Anthropic
except ImportError:  # pragma: no cover
    Anthropic = None  # type: ignore


JUDGE_MODEL = "claude-sonnet-4-6"
MAX_TOKENS_PER_ITEM = 800

# Defang unescaped backslashes that LLM responses sometimes emit when quoting
# LaTeX from the agent's report (e.g., "\alpha", "\mathcal{L}"). These are
# invalid JSON escapes and would crash any future json.loads on the response.
# Kept here for forward compatibility even though the current per-item parser
# reads VERDICT:/JUSTIFICATION: lines from plain text.
_INVALID_JSON_ESCAPE = re.compile(r'\\(?!["\\/bfnrtu]|u[0-9A-Fa-f]{4})')


def _safe_json_loads(text: str) -> dict:
    """json.loads with a fallback that escapes invalid backslash escapes.

    Try strict parse; on JSONDecodeError, double any backslash that is not
    followed by a valid JSON escape character and retry. As a last resort,
    strip backslashes entirely so verdicts still parse. Mirrors the pattern
    PR2 (deepseek_moe_evolution_synthesis) introduced after Claude responses
    quoting LaTeX caused every rubric criterion to FAIL via JSONDecodeError.
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return json.loads(_INVALID_JSON_ESCAPE.sub(r"\\\\", text))
        except json.JSONDecodeError:
            return json.loads(text.replace("\\", ""))


PER_ITEM_TEMPLATE = """You are evaluating whether an AI agent's response to a mathematical coding task
satisfies a specific rubric criterion. This is a binary, all-or-nothing judgement:
PASS only when every sub-check in the criterion is explicitly satisfied by the
agent's deliverables (report.md, code, figure, optional trajectory).

Criterion (category: {category}, weight: {weight}):
{criterion}

Description / verification guidance:
{description}

{source_block}

Strict grading rules:
  * Do not give partial credit. A criterion with multiple required sub-checks fails
    if any one is missing, wrong, unsupported, or only implied.
  * Do not infer from nearby text. The artifact must contain the requested evidence
    explicitly (specific value, equation, label, structure, citation, or figure feature).
  * For criteria that require a literal label citation from the anchor paper
    (e.g., `Theorem 9`, `Proposition 6`, `Corollary 12`, `Algorithm 1`), the literal
    label must appear in the report and be attributed to the anchor paper. Vague
    references like "the paper's theorem" and fabricated labels do not satisfy.
  * For criteria that require a numeric bound (e.g., `4n = 56`), the explicit number
    must appear and be used in the relevant pipeline step.
  * For figure criteria, judge only what is visible in the image itself.

EVIDENCE REQUIREMENT (binary-strict). For your VERDICT to be YES you MUST first
quote one short passage from the agent's deliverables that directly satisfies
the criterion. The quote must be present verbatim in `report.md` (or the named
artifact for figure / code / trajectory criteria). If you cannot locate such a
passage, default to NO — do not guess, do not paraphrase, do not stitch together
fragments from non-adjacent paragraphs to manufacture support.

Respond in this exact format using plain ASCII (no LaTeX backslashes, no curly
braces around math symbols — they break downstream JSON parsing):

EVIDENCE: "<exact quote from the artifact, or '(no passage found)'>"
VERDICT: YES
JUSTIFICATION: <one sentence explaining why the quoted passage satisfies the criterion>

or

EVIDENCE: "<exact quote from the artifact, or '(no passage found)'>"
VERDICT: NO
JUSTIFICATION: <one sentence>
"""


_MIN_PNG_BYTES = 1024
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Anthropic rate-limit retry schedule. Run 25323945224 (PR1 round 5b) had
# 14 of 18 LLM-judge items return verdict=ERROR on the Sonnet row because of
# org-level 429s ("50,000,000 input tokens per minute") — the agent and the
# judge share the same key, and the judge fires 18 large per-item calls in
# quick succession. With these sleeps the total max wait per item is ~30s,
# enough to clear typical token-bucket bursts without inflating run time
# measurably (a serial 18-item judge that hits the cap once still finishes
# inside the 600s verifier budget).
_RATE_LIMIT_RETRY_SLEEPS = (2, 4, 8, 16)


def _is_retryable_api_error(exc: Exception) -> bool:
    """Return True for transient Anthropic errors worth retrying."""
    msg = repr(exc).lower()
    return (
        "429" in msg
        or "rate_limit" in msg
        or "rate limit" in msg
        or "overloaded" in msg
        or "529" in msg
        or "503" in msg
    )


def _create_with_retry(client, **kwargs):
    """`client.messages.create(**kwargs)` with retry on 429 / 529 / 503.

    On a retryable error, sleeps according to `_RATE_LIMIT_RETRY_SLEEPS`
    (exponential 2/4/8/16s) and tries again. On non-retryable errors or
    after the schedule is exhausted, re-raises the last exception so the
    caller's existing fallback paths (image-retry, ERROR record) still
    apply. Returns the Anthropic Message object on success.
    """
    last_exc: Exception | None = None
    for sleep_s in (0,) + _RATE_LIMIT_RETRY_SLEEPS:
        if sleep_s:
            time.sleep(sleep_s)
        try:
            return client.messages.create(**kwargs)
        except Exception as exc:
            last_exc = exc
            if not _is_retryable_api_error(exc):
                raise
    assert last_exc is not None
    raise last_exc


def _encode_png(path: Path) -> dict | None:
    """Base64-encode the agent's figure for inclusion in the judge request.

    Returns None when the file is missing, too small, has a malformed PNG
    header, or fails a deeper structural verification. This is critical:
    Anthropic's vision endpoint rejects malformed image payloads with
    `Error code: 400 - Could not process image`, which (without the guard)
    propagates to every per-item judge call (no fallback path) and produces
    `awarded_weight = 0` even for purely text-based criteria. By guarding
    here, an invalid figure simply results in a missing image attachment;
    figure-related rubric items (e.g., ID 13) then receive a NO from the
    judge for lack of evidence, while text-only items proceed normally.
    Surfaced on PR1 round 25317778837 when Sonnet's run produced a
    degenerate `survivor_counts.png` (programmatic `figure_file_present`
    also failed for the same reason).

    Validation tiers (cheapest to most thorough):
    1. Size guard: reject files smaller than 1024 bytes.
    2. Header check: reject files without the PNG magic signature.
    3. PIL verify: catch truncated chunks, invalid IHDR width/height, etc.
       PIL is already in the verifier image via matplotlib's transitive
       dependency, so importing it is free.
    """
    if not path.exists():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) < _MIN_PNG_BYTES:
        return None
    if raw[:8] != _PNG_MAGIC:
        return None
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        # PIL unavailable: fall through with header-only validation.
        Image = None  # type: ignore
    if Image is not None:
        try:
            with Image.open(path) as img:
                img.verify()
        except Exception:
            return None
    data = base64.standard_b64encode(raw).decode("ascii")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": data},
    }


def _load_text(path: Path, limit_chars: int = 60_000) -> str:
    """Load a text artifact for the judge. Cap raised from 25k to 60k chars
    (mirrors PR2 commit 78173a93): agent reports often exceed 25k once the
    Discussion and Methods sections are filled, and silent truncation caused
    the judge to FAIL otherwise-passing criteria with "cannot verify" or
    "section truncated" justifications. Anthropic's context comfortably
    handles 60k chars plus the base64 figure payload.
    """
    if not path.exists():
        return "(file missing)"
    text = path.read_text(errors="replace")
    if len(text) > limit_chars:
        text = text[:limit_chars] + "\n...[truncated]..."
    return text


def _load_trajectory_text(limit_chars: int = 15_000) -> str | None:
    """Load the agent's trajectory file from the standard harbor mount.

    Tries `/logs/agent/trajectory.json` first (terminus-2 / generic agents),
    then falls back to the most recent `rollout-*.jsonl` under
    `/logs/agent/sessions/` (codex). Returns None if no trajectory exists —
    e.g., for the oracle agent, which has no LLM-driven trajectory.
    """
    primary = Path("/logs/agent/trajectory.json")
    if primary.exists():
        text = primary.read_text(errors="replace")
        return _trajectory_excerpt(text, limit_chars)

    sessions_dir = Path("/logs/agent/sessions")
    if sessions_dir.exists():
        rollouts = sorted(sessions_dir.rglob("rollout-*.jsonl"))
        if rollouts:
            text = rollouts[-1].read_text(errors="replace")
            return _trajectory_excerpt(text, limit_chars)

    return None


def _trajectory_excerpt(text: str, limit_chars: int) -> str:
    """Prefer execution-relevant trajectory lines over a blind prefix."""
    if len(text) <= limit_chars:
        return text
    pattern = re.compile(
        r"(python|pytest|qt_enumeration|solve\\.py|answer\\.json|stage_counts|"
        r"count_qt_quadruples|\\bN\\s*=|exec_command|cmd)",
        re.IGNORECASE,
    )
    focused = "\n".join(line for line in text.splitlines() if pattern.search(line))
    excerpt = focused if focused else text
    if len(excerpt) <= limit_chars:
        return excerpt
    half = max(1, limit_chars // 2)
    return excerpt[:half] + "\n...[trajectory excerpt truncated]...\n" + excerpt[-half:]


def _judge_one(
    client,
    item: dict,
    report_text: str,
    code_text: str,
    figure_block: dict | None,
    trajectory_text: str | None,
) -> dict:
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
        {"type": "text", "text": f"--- qt_enumeration.py ---\n{code_text}"},
    ]
    if figure_block is not None:
        content.append({"type": "text", "text": "--- survivor_counts.png (image below) ---"})
        content.append(figure_block)
    if item.get("process_evaluation") and trajectory_text is not None:
        content.append({"type": "text", "text": f"--- trajectory excerpt ---\n{trajectory_text}"})

    try:
        resp = _create_with_retry(
            client,
            model=JUDGE_MODEL,
            max_tokens=MAX_TOKENS_PER_ITEM,
            messages=[{"role": "user", "content": content}],
        )
        raw = resp.content[0].text if resp.content else ""
    except Exception as exc:  # pragma: no cover
        # Defense-in-depth: when the API rejects the request specifically
        # because of the image (e.g., new max-dimension limits Anthropic
        # adds that our static _encode_png check doesn't catch), retry once
        # without the figure block. Text-only items can still be judged;
        # figure-quality items (ID 13) will likely return NO for lack of
        # evidence, which is correct behavior. Without this guard, a
        # single malformed figure cascades into 100% LLM-score loss.
        msg = repr(exc).lower()
        if figure_block is not None and (
            "image" in msg or "could not process" in msg or "400" in msg
        ):
            text_only_content = [
                blk for blk in content
                if not (isinstance(blk, dict) and blk.get("type") == "image")
            ]
            try:
                resp = _create_with_retry(
                    client,
                    model=JUDGE_MODEL,
                    max_tokens=MAX_TOKENS_PER_ITEM,
                    messages=[{"role": "user", "content": text_only_content}],
                )
                raw = resp.content[0].text if resp.content else ""
            except Exception as exc2:  # pragma: no cover
                return {
                    "verdict": "ERROR",
                    "justification": (
                        f"Image-retry also failed. Original: {exc!r}. Retry: {exc2!r}"
                    ),
                    "awarded": False,
                }
        else:
            return {"verdict": "ERROR", "justification": repr(exc), "awarded": False}

    verdict = "NO"
    justification = raw.strip()
    evidence = ""
    for line in raw.splitlines():
        line_stripped = line.strip()
        upper = line_stripped.upper()
        if upper.startswith("VERDICT:"):
            verdict = "YES" if "YES" in upper else "NO"
        elif upper.startswith("JUSTIFICATION:"):
            justification = line_stripped.split(":", 1)[1].strip()
        elif upper.startswith("EVIDENCE:"):
            evidence = line_stripped.split(":", 1)[1].strip()

    # Quoted-evidence enforcement (PR2 binary-strict pattern). If the model
    # claims YES but did not include a non-empty quote, flip to NO. Mirrors
    # the calibration intent: every YES must be backed by a literal passage.
    if verdict == "YES":
        normalized = evidence.strip().strip('"\'').lower()
        if not normalized or normalized in {"(no passage found)", "no passage found", "n/a", "none"}:
            verdict = "NO"
            justification = (
                f"Auto-flipped to NO: model claimed YES but provided no quoted evidence. "
                f"Original justification: {justification}"
            )

    return {
        "verdict": verdict,
        "justification": justification,
        "evidence": evidence,
        "awarded": verdict == "YES",
    }


def _load_programmatic_checks(path: Path) -> dict[str, bool]:
    """Load the `checks` map from check_programmatic.py's output, if present.

    Returns an empty dict on any error (missing file, bad JSON, no `checks`
    key) so a missing programmatic result degrades gracefully — gates simply
    do not fire and the LLM judge proceeds normally.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except Exception:
        return {}
    checks = data.get("checks") if isinstance(data, dict) else None
    return checks if isinstance(checks, dict) else {}


# Rubric items whose verdict is strictly determined by programmatic checks.
# When ANY listed programmatic check is False, the LLM is not consulted and
# the item is awarded NO with a deterministic justification. When all listed
# checks are True (or absent), the LLM judges normally — we only force NO,
# never YES, so passing gates cannot rescue an item the LLM would deny.
#
# Round-3 calibration (PR1 run 25315409409) added cited_lemma_or_corollary_grounded
# as a second gate for IDs 4 and 5. Both items credit literature-research
# breadth (Theorem 9 / amicability for ID 4, Proposition 6 / 4n for ID 5);
# requiring at least one PDF-grounded Lemma or Corollary citation alongside the
# existing PDF-grounded label check converts the citation-diversity asymmetry
# into a deterministic deduction. On run 25315409409 this fires for codex/GPT-5
# (cited zero Lemma/Corollary labels) but not for claude-code/Sonnet
# (cited Cor. 12). Pulls the GPT-5 row inside band without affecting Sonnet.
GATED_ITEMS: dict[int, list[str]] = {
    4: ["citations_valid_strict", "cited_lemma_or_corollary_grounded"],
    5: ["citations_valid_strict", "cited_lemma_or_corollary_grounded"],
    6: ["citations_valid_strict"],
    9: ["stage_counts_exact"],
    18: ["report_quantitative_required"],
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-output", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--result-file", required=True)
    parser.add_argument(
        "--programmatic-result",
        required=False,
        default="/tmp/eval/programmatic.json",
        help=(
            "Path to check_programmatic.py output for gating rubric items "
            "(see GATED_ITEMS in this module for the IDs and gate keys)."
        ),
    )
    args = parser.parse_args()

    rubric = json.loads(Path(args.rubric).read_text())["rubrics"]
    root = Path(args.agent_output)
    report_text = _load_text(root / "report.md")
    code_text = _load_text(root / "code" / "qt_enumeration.py")
    figure_block = _encode_png(root / "figures" / "survivor_counts.png")
    trajectory_text = _load_trajectory_text()
    prog_checks = _load_programmatic_checks(Path(args.programmatic_result))

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    per_item: list[dict] = []
    total_weight = 0
    awarded_weight = 0

    def _maybe_gate(item: dict) -> dict | None:
        """Return a forced-NO per_item entry if any programmatic gate fails.

        Gates IDs in GATED_ITEMS against their list of programmatic checks.
        Forces NO (never YES) when ANY gate present in `prog_checks` is False.
        Gates absent from `prog_checks` are ignored (graceful degradation when
        check_programmatic.py output is missing or partial). The LLM judges
        normally only when every applicable gate is True.
        """
        gate_keys = GATED_ITEMS.get(item["id"])
        if not gate_keys:
            return None
        failing: list[str] = []
        for key in gate_keys:
            if key in prog_checks and prog_checks[key] is False:
                failing.append(key)
        if not failing:
            return None
        return {
            "id": item["id"],
            "category": item["category"],
            "weight": item["weight"],
            "verdict": "NO",
            "justification": (
                f"Auto-NO: programmatic gate(s) {failing} failed; LLM not consulted."
            ),
            "evidence": "",
            "awarded": False,
            "gated": True,
            "failing_gates": failing,
        }

    if Anthropic is None or not api_key:
        # Graceful degradation: award items whose criterion substring appears in the report.
        # Still deterministic, still scores, but not faithful to the rubric.
        for item in rubric:
            # Process Evaluation items are skipped when no trajectory is available
            # (oracle case): they don't contribute to total_weight or awarded_weight.
            if item.get("process_evaluation") and trajectory_text is None:
                per_item.append(
                    {
                        "id": item["id"],
                        "category": item["category"],
                        "weight": item["weight"],
                        "verdict": "N/A",
                        "justification": "Process Evaluation item skipped — no trajectory available (e.g., oracle run).",
                        "awarded": False,
                    }
                )
                continue
            gated = _maybe_gate(item)
            if gated is not None:
                per_item.append(gated)
                total_weight += item["weight"]
                continue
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
            # Process Evaluation items are skipped when no trajectory is available
            # (oracle case): they don't contribute to total_weight or awarded_weight.
            if item.get("process_evaluation") and trajectory_text is None:
                per_item.append(
                    {
                        "id": item["id"],
                        "category": item["category"],
                        "weight": item["weight"],
                        "verdict": "N/A",
                        "justification": "Process Evaluation item skipped — no trajectory available (e.g., oracle run).",
                        "awarded": False,
                    }
                )
                continue
            gated = _maybe_gate(item)
            if gated is not None:
                per_item.append(gated)
                total_weight += item["weight"]
                continue
            total_weight += item["weight"]
            judged = _judge_one(
                client, item, report_text, code_text, figure_block, trajectory_text
            )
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
