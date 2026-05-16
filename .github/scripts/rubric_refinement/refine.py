#!/usr/bin/env python3
"""rubric_refinement.refine — one edit pass on a task's tests/rubric.json.

Called once per iteration by the rubric-refinement CI workflow. Reads the
current rubric, instruction.md, and (on iteration 2+) the previous Harbor
run's agent artifacts + per-criterion verdicts, asks gpt-5.5 to produce an
edited rubric, and writes it back in place.

The loop (edit → harbor eval → check band → repeat) lives in the workflow.
This script is one edit step.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).parent
PROJECT_ROOT = THIS_DIR.parents[2]

SYSTEM_PROMPT_PATH = THIS_DIR / "system_prompt.md"

MODEL = os.environ.get("RR_MODEL", "gpt-5.5")
EFFORT = os.environ.get("RR_EFFORT", "high")
LLM_TIMEOUT_SEC = 600.0
MAX_ATTEMPTS = 3

# Caps on how much of each artifact we send to the editor. Reports can run
# long; figures are sent as vision inputs separately.
INSTRUCTION_CAP_CHARS = 30_000
REPORT_CAP_CHARS = 30_000
CODE_CAP_CHARS = 20_000
DETAILS_CAP_CHARS = 30_000

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MIME_BY_SUFFIX = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp",
}
IMAGE_MAX_BYTES = 10 * 1024 * 1024
IMAGE_MAX_COUNT = 12


def _load_dotenv() -> None:
    for candidate in (Path.cwd() / ".env", PROJECT_ROOT / ".env"):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if (len(value) >= 2) and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
        return


_load_dotenv()


def _safe_read(path: Path, cap: int) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return f"<read error: {exc!r}>"
    if len(text) > cap:
        return text[:cap] + f"\n\n... [truncated at {cap} chars] ..."
    return text


def _image_to_data_url(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix not in MIME_BY_SUFFIX:
        return None
    try:
        raw = path.read_bytes()
    except Exception:  # noqa: BLE001
        return None
    if len(raw) > IMAGE_MAX_BYTES:
        return None
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{MIME_BY_SUFFIX[suffix]};base64,{b64}"


def collect_agent_artifacts(results_dir: Path) -> tuple[str, str, list[dict]]:
    """Return (report_text, code_text, images).

    `results_dir` is the agent's output directory (e.g. results/ inside the
    Harbor jobs/<task>/<run>/ tree). Report.md is at the top level, code under
    code/, figures under figures/.
    """
    report = results_dir / "report.md"
    report_text = _safe_read(report, REPORT_CAP_CHARS) if report.is_file() else "(no report.md found)"

    code_dir = results_dir / "code"
    code_chunks: list[str] = []
    if code_dir.is_dir():
        for f in sorted(p for p in code_dir.rglob("*") if p.is_file() and p.suffix in {".py", ".ipynb", ".md", ".txt"}):
            rel = f.relative_to(code_dir)
            text = _safe_read(f, CODE_CAP_CHARS // 4)
            code_chunks.append(f"--- code/{rel} ---\n{text}")
            if sum(len(c) for c in code_chunks) > CODE_CAP_CHARS:
                code_chunks.append("... [further code files truncated] ...")
                break
    code_text = "\n\n".join(code_chunks) if code_chunks else "(no code files found)"

    images: list[dict] = []
    fig_dir = results_dir / "figures"
    if fig_dir.is_dir():
        for f in sorted(p for p in fig_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES):
            if len(images) >= IMAGE_MAX_COUNT:
                break
            url = _image_to_data_url(f)
            if url is None:
                continue
            images.append({"label": str(f.relative_to(results_dir)), "url": url})

    return report_text, code_text, images


def build_user_message(
    task_dir: Path,
    target_min: float,
    target_max: float,
    iteration: int,
    prev_results_dir: Path | None,
    prev_details_path: Path | None,
) -> tuple[str, list[dict]]:
    rubric_path = task_dir / "tests" / "rubric.json"
    instruction_path = task_dir / "instruction.md"

    if not rubric_path.is_file():
        raise SystemExit(f"missing required {rubric_path}")
    if not instruction_path.is_file():
        raise SystemExit(f"missing required {instruction_path}")

    rubric_text = rubric_path.read_text(encoding="utf-8", errors="replace")
    instruction_text = _safe_read(instruction_path, INSTRUCTION_CAP_CHARS)

    sections: list[str] = [
        f"=== calibration band ===\nTARGET_MIN = {target_min}\nTARGET_MAX = {target_max}\nIteration: {iteration}\n",
        f"=== current rubric.json ===\n{rubric_text}\n",
        f"=== instruction.md ===\n{instruction_text}\n",
    ]

    images: list[dict] = []
    if prev_results_dir is not None and prev_results_dir.is_dir():
        report_text, code_text, images = collect_agent_artifacts(prev_results_dir)
        sections.append(f"=== previous iteration: agent report.md ===\n{report_text}\n")
        sections.append(f"=== previous iteration: agent code ===\n{code_text}\n")
        if images:
            labels = "\n".join(f"  - {img['label']}" for img in images)
            sections.append(
                "=== previous iteration: agent figures ===\n"
                f"{len(images)} figure(s) attached below as vision input:\n{labels}\n"
            )
        else:
            sections.append("=== previous iteration: agent figures ===\n(none attached)\n")
    else:
        sections.append("=== previous iteration: agent output ===\n(no previous iteration — this is the first edit pass)\n")

    if prev_details_path is not None and prev_details_path.is_file():
        details = _safe_read(prev_details_path, DETAILS_CAP_CHARS)
        sections.append(f"=== previous iteration: reward_details.json ===\n{details}\n")
    else:
        sections.append("=== previous iteration: reward_details.json ===\n(none — no previous eval)\n")

    return "\n".join(sections), images


def complete(system: str, user: str, images: list[dict] | None = None) -> str:
    from openai import OpenAI

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    client = OpenAI(api_key=api_key, timeout=LLM_TIMEOUT_SEC)

    if images:
        user_content: list[dict] = [{"type": "text", "text": user}]
        for img in images:
            user_content.append({"type": "text", "text": f"\n=== IMAGE: {img['label']} ==="})
            user_content.append({"type": "image_url", "image_url": {"url": img["url"], "detail": "high"}})
        user_msg: str | list[dict] = user_content
    else:
        user_msg = user

    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ],
        max_completion_tokens=32768,
        reasoning_effort=EFFORT,
    )
    return resp.choices[0].message.content or ""


def _parse_response(raw: str) -> dict | None:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
        # in case the closing fence got stripped to a trailing 'json' or empty line
        text = text.rstrip("`").rstrip()
    if not text:
        return None
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        return None
    return result if isinstance(result, dict) else None


def _rubric_valid(rubrics: list) -> tuple[bool, str]:
    if not isinstance(rubrics, list) or not rubrics:
        return False, "rubrics is not a non-empty list"
    seen_ids: set[int] = set()
    for i, r in enumerate(rubrics):
        if not isinstance(r, dict):
            return False, f"rubric[{i}] is not an object"
        for key in ("id", "criterion", "category", "weight", "description"):
            if key not in r:
                return False, f"rubric[{i}] missing key {key!r}"
        if not isinstance(r["id"], int) or isinstance(r["id"], bool):
            return False, f"rubric[{i}].id must be an int"
        if r["id"] in seen_ids:
            return False, f"rubric[{i}].id={r['id']} is not unique"
        seen_ids.add(r["id"])
        if not isinstance(r["criterion"], str) or not r["criterion"].strip():
            return False, f"rubric[{i}].criterion empty"
        if not isinstance(r["category"], str) or not r["category"].strip():
            return False, f"rubric[{i}].category empty"
        if isinstance(r["weight"], bool) or not isinstance(r["weight"], (int, float)) or r["weight"] <= 0:
            return False, f"rubric[{i}].weight must be a positive number"
        if not isinstance(r["description"], str) or not r["description"].strip():
            return False, f"rubric[{i}].description empty"
    return True, ""


def run_editor(system: str, user: str, images: list[dict]) -> dict:
    """Call the editor with retry on parse / schema failure."""
    last_error = ""
    nudge = ""
    for attempt in range(MAX_ATTEMPTS):
        t0 = time.time()
        try:
            raw = complete(system + nudge, user, images)
        except Exception as exc:  # noqa: BLE001
            last_error = repr(exc)
            print(
                f"  editor attempt {attempt + 1}/{MAX_ATTEMPTS} call failed "
                f"in {time.time() - t0:.1f}s: {exc}",
                file=sys.stderr, flush=True,
            )
            nudge = "\n\n[RETRY] Previous call failed. Reply with EXACTLY one JSON object as specified."
            continue

        parsed = _parse_response(raw)
        if not isinstance(parsed, dict) or "rubrics" not in parsed:
            last_error = f"missing 'rubrics' key; raw head={raw[:300]!r}"
            print(
                f"  editor attempt {attempt + 1}/{MAX_ATTEMPTS} unparseable in "
                f"{time.time() - t0:.1f}s: {last_error}",
                file=sys.stderr, flush=True,
            )
            nudge = (
                "\n\n[RETRY] Your previous response was not a JSON object with "
                "a top-level 'rubrics' array. Reply with EXACTLY one JSON "
                "object: {\"rubrics\": [...], \"notes\": \"...\"}. Begin with "
                "{ and end with }. No fences, no prose."
            )
            continue

        ok, why = _rubric_valid(parsed["rubrics"])
        if not ok:
            last_error = f"schema invalid: {why}"
            print(
                f"  editor attempt {attempt + 1}/{MAX_ATTEMPTS} schema invalid in "
                f"{time.time() - t0:.1f}s: {why}",
                file=sys.stderr, flush=True,
            )
            nudge = (
                f"\n\n[RETRY] The 'rubrics' array you returned failed validation: "
                f"{why}. Every rubric object must have integer unique id, "
                "non-empty criterion (str), non-empty category (str), positive "
                "numeric weight, and non-empty description (str). Reply with "
                "EXACTLY one JSON object."
            )
            continue

        print(
            f"  editor attempt {attempt + 1}/{MAX_ATTEMPTS} done in "
            f"{time.time() - t0:.1f}s ({len(parsed['rubrics'])} rubrics)",
            file=sys.stderr, flush=True,
        )
        parsed["_raw"] = raw
        return parsed

    raise SystemExit(f"refine.py: editor failed after {MAX_ATTEMPTS} attempts. Last error: {last_error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rubric_refinement.refine")
    parser.add_argument("task_dir", help="Path to task directory (e.g. tasks/my_task)")
    parser.add_argument("--iteration", type=int, default=1)
    parser.add_argument("--target-min", type=float, default=0.35)
    parser.add_argument("--target-max", type=float, default=0.55)
    parser.add_argument("--prev-agent-output-dir", default=None,
                        help="Path to the previous Harbor run's results/ directory")
    parser.add_argument("--prev-eval-json", default=None,
                        help="Path to the previous Harbor reward_details.json")
    parser.add_argument("--log", default=None,
                        help="Optional JSONL log path to append a record to")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the edit to stdout but do not overwrite rubric.json")
    args = parser.parse_args(argv)

    task_dir = Path(args.task_dir).resolve()
    if not task_dir.is_dir():
        raise SystemExit(f"task_dir does not exist: {task_dir}")
    rubric_path = task_dir / "tests" / "rubric.json"
    if not rubric_path.is_file():
        raise SystemExit(f"missing {rubric_path}")

    prev_results_dir = Path(args.prev_agent_output_dir).resolve() if args.prev_agent_output_dir else None
    prev_details_path = Path(args.prev_eval_json).resolve() if args.prev_eval_json else None

    print(f"# refining: {task_dir}", file=sys.stderr)
    print(f"  iteration={args.iteration} target=[{args.target_min}, {args.target_max}]", file=sys.stderr)
    print(f"  prev_results={prev_results_dir} prev_details={prev_details_path}", file=sys.stderr)

    system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    user_msg, images = build_user_message(
        task_dir, args.target_min, args.target_max, args.iteration,
        prev_results_dir, prev_details_path,
    )
    print(
        f"  package: text={len(user_msg)} chars (~{len(user_msg) // 4} tokens), "
        f"images={len(images)} attached",
        file=sys.stderr,
    )

    result = run_editor(system_prompt, user_msg, images)
    rubrics = result["rubrics"]
    notes = result.get("notes") or ""

    new_rubric_obj = {"rubrics": rubrics}
    new_rubric_text = json.dumps(new_rubric_obj, indent=2) + "\n"
    old_rubric_text = rubric_path.read_text(encoding="utf-8")

    summary = {
        "task_dir": str(task_dir),
        "iteration": args.iteration,
        "target_min": args.target_min,
        "target_max": args.target_max,
        "rubric_changed": new_rubric_text != old_rubric_text,
        "rubric_count_before": len(json.loads(old_rubric_text).get("rubrics", [])),
        "rubric_count_after": len(rubrics),
        "notes": notes,
        "model": MODEL,
        "effort": EFFORT,
    }

    if args.dry_run:
        print(new_rubric_text)
    else:
        rubric_path.write_text(new_rubric_text)
        print(f"  wrote {rubric_path} ({'changed' if summary['rubric_changed'] else 'unchanged'})", file=sys.stderr)

    if args.log:
        log_path = Path(args.log)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(summary) + "\n")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
