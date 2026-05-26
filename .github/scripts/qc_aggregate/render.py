#!/usr/bin/env python3
"""Render the sticky QC-aggregate PR comment.

Reads auto_qc JSON artifacts + cohabit workflow run statuses, prints
markdown to stdout. Invoked from qc-aggregate.yml after each upstream
workflow_run event.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

MARKER = "<!-- mercor-qc-aggregate -->"

STAGE_ORDER = ("sourcing", "instruction", "environment", "solution", "tests", "integration")
STAGE_LABEL = {
    "sourcing": "Sourcing",
    "instruction": "Instruction",
    "environment": "Environment",
    "solution": "Solution",
    "tests": "Tests",
    "integration": "Integration",
}

VERDICT_ICON = {
    "APPROVE": "✅",
    "NEEDS_REVIEW": "🔧",
    "REJECT": "❌",
    "SKIPPED": "⏸",
    "ERROR": "⚠️",
    "PENDING": "🟡",
}


SEMANTIC_GATE_WORKFLOWS = frozenset({"Golden Self-Test", "Determinism Check"})


def workflow_icon(name: str, status: str, conclusion: str) -> str:
    """Status icon for a cohabit workflow run. SEMANTIC_GATE_WORKFLOWS hard-fail
    on substantive issues so workflow exit == semantic verdict; everything else
    only tells you the job ran, not whether the result is good."""
    if status == "missing":
        return "⬜ —"
    if status != "completed":
        return f"🟡 {status}"
    if name in SEMANTIC_GATE_WORKFLOWS:
        return {
            "success": "✅ PASS",
            "failure": "❌ FAIL",
            "cancelled": "⚪ cancelled",
            "skipped": "⏭ skipped",
            "timed_out": "⏱ timeout",
        }.get(conclusion, f"❓ {conclusion}")
    return {
        "success": "✓ ran",
        "failure": "❌ job failed",
        "cancelled": "⚪ cancelled",
        "skipped": "⏭ skipped",
        "timed_out": "⏱ timeout",
    }.get(conclusion, f"❓ {conclusion}")


def _safe_load(p: Path) -> dict | None:
    try:
        if p.is_file() and p.stat().st_size > 0:
            return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _task_name(task_dir: str) -> str:
    """tasks/T648__... or absolute path -> T648__..."""
    return Path(task_dir).name


_GOLDEN_THRESHOLD = 0.9


def _collect_auto_qc(artifacts_root: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Walk auto-qc-phase-* artifact dirs, return {task_name: {layer_name: result_dict}}."""
    by_task: dict[str, dict[str, dict[str, Any]]] = {}
    for phase_json in artifacts_root.rglob("phase-*.json"):
        payload = _safe_load(phase_json)
        if not isinstance(payload, dict):
            continue
        task_name = _task_name(payload.get("task_dir") or "")
        task_type = payload.get("task_type")
        bucket = by_task.setdefault(task_name, {})
        bucket.setdefault("__meta__", {"task_type": task_type})
        for r in payload.get("results") or []:
            layer = r.get("layer_name") or ""
            if not layer:
                continue
            bucket[layer] = r
    return by_task


def _task_from_artifact_dir(artifact_dir_name: str, prefix: str) -> str | None:
    """Extract task name from artifact-name dir. GH normalizes / to _ in names."""
    rest = artifact_dir_name[len(prefix):] if artifact_dir_name.startswith(prefix) else artifact_dir_name
    rest = rest.replace("tasks_", "", 1) if rest.startswith("tasks_") else rest
    return rest or None


def _inject_golden_results(by_task: dict[str, dict[str, dict[str, Any]]], artifacts_root: Path) -> None:
    golden_root = artifacts_root / "golden-self-test"
    if not golden_root.is_dir():
        return
    for subdir in sorted(golden_root.iterdir()):
        if not subdir.is_dir():
            continue
        task_name = _task_from_artifact_dir(subdir.name, "golden-self-test-")
        if not task_name:
            continue
        reward_file = next(subdir.rglob("reward.txt"), None)
        verdict = "ERROR"
        detail = "no reward.txt in artifact"
        mean_score = 0.0
        fix = ""
        if reward_file and reward_file.is_file():
            try:
                reward = float(reward_file.read_text(encoding="utf-8").strip())
                mean_score = reward * 10
                if reward >= _GOLDEN_THRESHOLD:
                    verdict = "APPROVE"
                    detail = f"reward {reward:.3f} ≥ {_GOLDEN_THRESHOLD}"
                else:
                    verdict = "REJECT"
                    detail = f"reward {reward:.3f} < {_GOLDEN_THRESHOLD} threshold"
                    fix = (
                        "The verifier rejects the expert's own golden solution. Cause is one of: "
                        "(a) `tests/check_programmatic.py` tolerances too tight for the golden's float precision — "
                        "loosen `programmatic_tolerance` in task.toml [eval_config]; "
                        "(b) a rubric item in `tests/rubric.json` that the golden doesn't satisfy — fix the criterion or the golden; "
                        "(c) a schema mismatch between what `check_*.py` looks for and what `solution/answer.json` provides — "
                        "align the keys; (d) the LLM judge in `tests/llm_judge.py` is wrong — review its prompt and rubric."
                    )
            except (ValueError, OSError) as exc:
                detail = f"unparseable reward.txt: {exc}"
                fix = "The Golden Self-Test workflow uploaded an unreadable reward.txt. Re-run the workflow; if it reproduces, check the verifier-logs artifact."
        else:
            fix = (
                "The Golden Self-Test workflow ran but didn't produce reward.txt. The verifier likely crashed before scoring. "
                "Check the verifier-logs artifact on the failed run for the stack trace."
            )
        bucket = by_task.setdefault(task_name, {})
        bucket.setdefault("__meta__", {"task_type": None})
        bucket["golden_self_test"] = {
            "layer_name": "golden_self_test",
            "stage": "integration",
            "execution_phase": 3,
            "verdict": verdict,
            "mean_score": mean_score,
            "checks": [{
                "name": "reward_above_threshold",
                "passed": verdict == "APPROVE",
                "detail": detail,
                "fix": fix,
            }],
            "dimensions": [],
            "notes": detail,
        }


def _inject_determinism_results(by_task: dict[str, dict[str, dict[str, Any]]], artifacts_root: Path) -> None:
    det_root = artifacts_root / "determinism-check"
    if not det_root.is_dir():
        return
    for subdir in sorted(det_root.iterdir()):
        if not subdir.is_dir():
            continue
        task_name = _task_from_artifact_dir(subdir.name, "determinism-")
        if not task_name:
            continue
        diff_file = next(subdir.rglob("diff_report.json"), None)
        verdict = "ERROR"
        detail = "no diff_report.json in artifact"
        fix = ""
        if diff_file and diff_file.is_file():
            try:
                diff = json.loads(diff_file.read_text(encoding="utf-8"))
                diverging = diff.get("fields_diverging") or diff.get("diverging_fields") or diff.get("diverged") or []
                n = len(diverging) if isinstance(diverging, list) else 0
                if n == 0:
                    verdict = "APPROVE"
                    detail = "answer.json identical across runs"
                else:
                    verdict = "REJECT"
                    sample = ", ".join(str(d.get("field") or d) for d in diverging[:3]) if isinstance(diverging, list) else ""
                    detail = f"{n} field(s) diverged beyond tolerance" + (f": {sample}" if sample else "")
                    fix = (
                        "solve.sh produces different answer.json values across two back-to-back runs. "
                        "Two paths to fix: (a) seed the non-determinism — pass a fixed seed to "
                        "np.random.default_rng(...), random.seed(...), torch.manual_seed(...); avoid "
                        "dict-ordering and set-ordering in code paths that affect the output; "
                        "(b) loosen tolerance — bump `programmatic_tolerance` in task.toml [eval_config] "
                        "if the divergence is acceptable float-precision noise. The diff_report.json "
                        "artifact lists which fields diverged and by how much."
                    )
            except json.JSONDecodeError as exc:
                detail = f"unparseable diff_report.json: {exc}"
                fix = "Determinism workflow uploaded an unreadable diff_report.json. Re-run; if it reproduces, check the workflow logs."
        else:
            fix = (
                "Determinism workflow ran but didn't produce diff_report.json — likely solve.sh failed before writing "
                "answer.json. Check the run-*/log.txt artifacts on the failed workflow."
            )
        bucket = by_task.setdefault(task_name, {})
        bucket.setdefault("__meta__", {"task_type": None})
        bucket["determinism"] = {
            "layer_name": "determinism",
            "stage": "integration",
            "execution_phase": 3,
            "verdict": verdict,
            "mean_score": 10.0 if verdict == "APPROVE" else 0.0,
            "checks": [{
                "name": "answer_json_within_tolerance",
                "passed": verdict == "APPROVE",
                "detail": detail,
                "fix": fix,
            }],
            "dimensions": [],
            "notes": detail,
        }


def _result_status_cell(r: dict[str, Any]) -> str:
    verdict = (r.get("verdict") or "").upper()
    applies = (r.get("applicability") or "").lower()
    if applies in ("not_yet_authored", "waiting_on"):
        return f"⏸ {applies.replace('_', ' ')}"
    icon = VERDICT_ICON.get(verdict, "❓")
    return f"{icon} {verdict}"


def _result_detail_cell(r: dict[str, Any]) -> str:
    if r.get("error"):
        return f"`{r['error'][:140]}`"
    if r.get("applicability_reason") and (r.get("applicability") or "").lower() in (
        "not_yet_authored", "waiting_on"
    ):
        return r["applicability_reason"]
    checks = r.get("checks") or []
    if checks:
        passed = sum(1 for c in checks if c.get("passed"))
        if passed == len(checks):
            return f"{passed}/{len(checks)} checks"
        failed = [c["name"] for c in checks if not c.get("passed")]
        return f"{passed}/{len(checks)} pass · fail: " + ", ".join(failed[:3]) + (
            f" +{len(failed)-3}" if len(failed) > 3 else ""
        )
    dims = r.get("dimensions") or []
    if dims:
        # Total = sum of dimension scores out of max (each dim is 1-10).
        def _score(d: dict[str, Any]) -> int:
            try: return int(d.get("score", 0))
            except (TypeError, ValueError): return 0
        total = sum(_score(d) for d in dims)
        max_total = 10 * len(dims)
        return f"{total}/{max_total}"
    return r.get("notes") or "—"


def _friendly_error(err: str) -> tuple[str, str]:
    """Recognise common infra failures and return (one_line_summary, fix_text).
    Falls back to ('', '') when nothing matches — caller dumps the raw error."""
    e = err.lower()
    # Auth match must indicate AUTH SPECIFICALLY (not just any error that
    # happens to mention "api_key" — common in KeyError / TypeError /
    # ValidationError messages). Match the SDK class name OR explicit
    # missing/invalid wording on api-key vars.
    _AUTH_HINTS = ("not set", "invalid", "missing", "incorrect", "unauthorized", "401")
    if (
        "authenticationerror" in e
        or (
            ("openai_api_key" in e or "anthropic_api_key" in e)
            and any(h in e for h in _AUTH_HINTS)
        )
        or ("api key" in e and any(h in e for h in _AUTH_HINTS))
    ):
        return (
            "LLM API key missing or invalid",
            "Infrastructure issue (not a task problem). The Auto QC workflow could not "
            "authenticate against the LLM provider. Check the `code-envs-llm-api-keys` "
            "secret in AWS Secrets Manager — re-run Auto QC after it's fixed."
        )
    if "ratelimit" in e or "rate_limit" in e or "429" in e:
        return (
            "LLM provider rate-limited the request",
            "Transient infrastructure issue. Re-run Auto QC; if it persists, the "
            "concurrency cap in Phase 4 may need to be lowered."
        )
    if "timeout" in e or "timed out" in e:
        return (
            "LLM call timed out",
            "Transient infrastructure issue. Re-run Auto QC. If it persists every "
            "time, the prompt may be too large or the per-call timeout in llm.py "
            "needs raising."
        )
    if "json" in e and ("decode" in e or "parse" in e):
        return (
            "LLM returned malformed JSON",
            "The judge LLM returned text that didn't parse as JSON. Re-run Auto QC "
            "once — if it keeps happening, the judge prompt may need to enforce "
            "JSON-only output more strictly."
        )
    return ("", "")


def _inline_safe(text: str) -> str:
    """Make a multi-line string safe to interpolate into a single markdown list
    item. Paragraph breaks (\\n\\n) would otherwise end the list item; single
    newlines confuse some renderers with nested markdown."""
    if not text:
        return text
    text = text.replace("\r\n", "\n")
    return text.replace("\n\n", "<br/><br/>").replace("\n", " ")


def _layer_details_block(layer_name: str, r: dict[str, Any]) -> str:
    """Body for one layer's drill-down. Only failing items shown; passing
    items collapsed into a suppressed-count line. Caller wraps in <details>."""
    parts: list[str] = []
    if r.get("error"):
        err = str(r["error"])
        summary, fix = _friendly_error(err)
        if summary:
            parts.append(f"- ❌ {summary}")
            parts.append(f"  **Fix:** {fix}")
            parts.append("")
            parts.append("<details><summary>raw error</summary>")
            parts.append("")
            parts.append("```")
            parts.append(err[:2000])
            parts.append("```")
            parts.append("</details>")
        else:
            parts.append("```")
            parts.append(err[:2000])
            parts.append("```")
            parts.append("**Fix:** Likely an infrastructure issue (auto_qc itself errored). "
                         "Re-run Auto QC. If it reproduces, file an infra ticket — this is "
                         "not a problem the task writer can resolve.")
        return "\n".join(parts)

    checks = r.get("checks") or []
    failing_checks = [c for c in checks if not c.get("passed")]
    passing_checks = len(checks) - len(failing_checks)
    for c in failing_checks:
        line = f"- ❌ `{c['name']}`"
        if c.get("detail"):
            line += f" — {_inline_safe(str(c['detail']))}"
        parts.append(line)
        if c.get("expanded"):
            # expanded renders inside a code block — newlines are FINE here.
            parts.append("  ```")
            for ln in str(c["expanded"]).splitlines()[:15]:
                parts.append(f"  {ln}")
            parts.append("  ```")
        if c.get("fix"):
            parts.append(f"  **Fix:** {_inline_safe(str(c['fix']))}")

    dims = r.get("dimensions") or []
    def _score_int(d: dict[str, Any]) -> int:
        try:
            return int(d.get("score", -1))
        except (TypeError, ValueError):
            return -1
    failing_dims = [d for d in dims if 0 <= _score_int(d) < 7]
    passing_dims = sum(1 for d in dims if _score_int(d) >= 7)
    for d in failing_dims:
        score_i = _score_int(d)
        icon = "🔧" if score_i >= 6 else "❌"
        crit = " **[CRITICAL]**" if d.get("critical") else ""
        # Sanitize newlines: paragraph breaks (\n\n) end the list item;
        # single \n flatten to spaces but can confuse renderers with nested
        # markdown. Replace both with explicit <br/> to keep the bullet intact.
        rationale = _inline_safe(d.get("rationale") or "")
        parts.append(f"- {icon} `{d['id']}` ({d.get('score','?')}){crit} — {rationale}")

    suppressed = []
    if passing_checks:
        suppressed.append(f"{passing_checks} passing check{'s' if passing_checks != 1 else ''}")
    if passing_dims:
        suppressed.append(f"{passing_dims} passing dimension{'s' if passing_dims != 1 else ''}")
    if suppressed and (failing_checks or failing_dims):
        parts.append("")
        parts.append(f"<sub>_({', '.join(suppressed)} hidden)_</sub>")
    elif not (failing_checks or failing_dims):
        parts.append("_(all items passing)_")
    return "\n".join(parts)


def render_task_section(
    task_name: str,
    layers: dict[str, dict[str, Any]],
    summary_only: bool = False,
) -> str:
    """Per-task <details> block. summary_only collapses passing tasks to one-line bullets;
    failing tasks render full either way."""
    meta = layers.get("__meta__", {})
    task_type = meta.get("task_type") or "?"
    work_layers = {k: v for k, v in layers.items() if k != "__meta__"}
    if not work_layers:
        return ""

    by_stage: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, r in work_layers.items():
        stage = r.get("stage") or "instruction"
        by_stage.setdefault(stage, []).append((name, r))

    verdict_counts = {"APPROVE": 0, "NEEDS_REVIEW": 0, "REJECT": 0, "SKIPPED": 0, "ERROR": 0}
    for r in work_layers.values():
        v = (r.get("verdict") or "").upper()
        if v in verdict_counts:
            verdict_counts[v] += 1
    summary_bits = []
    for v in ("REJECT", "NEEDS_REVIEW", "APPROVE", "SKIPPED", "ERROR"):
        if verdict_counts[v]:
            summary_bits.append(f"{VERDICT_ICON[v]} {verdict_counts[v]} {v.lower().replace('_', ' ')}")

    needs_attention = (
        verdict_counts["REJECT"] or verdict_counts["ERROR"] or verdict_counts["NEEDS_REVIEW"]
    )

    if summary_only and not needs_attention:
        if verdict_counts["APPROVE"]:
            compact_icon = "✅"
        elif verdict_counts["SKIPPED"]:
            compact_icon = "⏸"
        else:
            compact_icon = "•"
        return f"- {compact_icon} **{task_name}** (`{task_type}`) — {' · '.join(summary_bits)}"

    lines: list[str] = []
    open_attr = " open" if needs_attention else ""
    lines.append(f"<details{open_attr}><summary>")
    lines.append(f"<strong>{task_name}</strong> · <code>{task_type}</code> · {' · '.join(summary_bits)}")
    lines.append("</summary>")
    lines.append("")
    lines.append("| Stage | Layer | Status | Detail |")
    lines.append("|---|---|---|---|")
    for stage in STAGE_ORDER:
        rows = by_stage.get(stage) or []
        rows.sort(key=lambda kv: (kv[1].get("execution_phase", 9), kv[0]))
        for name, r in rows:
            status = _result_status_cell(r)
            detail = _result_detail_cell(r).replace("|", "\\|")
            lines.append(f"| {STAGE_LABEL[stage]} | `{name}` | {status} | {detail} |")

    failed_drills = [
        (name, r) for name, r in work_layers.items()
        if (r.get("verdict") or "").upper() in ("REJECT", "NEEDS_REVIEW", "ERROR")
    ]
    if failed_drills:
        lines.append("")
        lines.append("### Findings")
        lines.append("")
        # One <details open> per layer so reviewers can collapse the ones
        # they've addressed without losing the whole findings list.
        for name, r in sorted(failed_drills, key=lambda kv: kv[0]):
            verdict = (r.get("verdict") or "?").upper()
            icon = VERDICT_ICON.get(verdict, "❓")
            lines.append(f"<details open><summary>{icon} <code>{name}</code> — {verdict}</summary>")
            lines.append("")
            lines.append(_layer_details_block(name, r))
            lines.append("")
            lines.append("</details>")
            lines.append("")

    lines.append("")
    lines.append("</details>")
    return "\n".join(lines)


def _hard_truncate(body: str, budget: int) -> str:
    marker = (
        f"\n\n> ⚠️ Body exceeded {budget:,} bytes after collapsing passing tasks — "
        "trailing failure detail truncated. See per-workflow artifacts for full content.\n"
    )
    head_keep = budget - len(marker.encode("utf-8")) - 1_000
    cut = body.encode("utf-8")[:head_keep].decode("utf-8", errors="ignore")
    cut = cut.rsplit("\n", 1)[0]
    # Close any <details> tags opened before the cut so the marker renders
    # outside them and the comment's HTML stays well-formed.
    unclosed = cut.count("<details") - cut.count("</details>")
    if unclosed > 0:
        cut = cut + "\n" + "</details>\n" * unclosed
    return cut + marker


def render_cohabit_rows(runs: list[dict[str, Any]]) -> str:
    """Eval Baseline + Rubric Pipeline only — golden + determinism now appear
    per-task. These two are data-producing pipelines, not pass/fail gates."""
    cohabit_names = {"Eval Baseline", "Rubric Pipeline"}
    rows = [r for r in runs if r.get("name") in cohabit_names]
    if not rows:
        return ""
    lines = ["", "### Data-producing pipelines", "",
             "_These pipelines produce evaluation data + refined rubrics. `✓ ran` means the job completed; per-model rewards land per-task above._", "",
             "| Pipeline | Status | Run |", "|---|---|---|"]
    for r in rows:
        name = r.get("name") or "?"
        status = workflow_icon(name, r.get("status") or "missing", r.get("conclusion") or "")
        # Annotate as stale when the artifact's run head_sha doesn't match
        # the chain's anchor. Eval Baseline / Rubric Pipeline may legitimately
        # not re-run on every commit, and we still want their data surfaced —
        # but the reviewer needs to know it's not for the latest commit.
        art_sha = (r.get("head_sha") or "").strip()
        anchor = (r.get("anchor_sha") or "").strip()
        if art_sha and anchor and art_sha != anchor:
            status = f"{status} <sub>(stale · `{art_sha[:7]}`)</sub>"
        url = r.get("url") or ""
        link = f"[view]({url})" if url else "—"
        lines.append(f"| {name} | {status} | {link} |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True, type=Path)
    ap.add_argument("--artifacts", required=True, type=Path)
    ap.add_argument("--head-sha", required=True)
    # --prev-body / --max-history: accepted as no-ops; history was dropped.
    ap.add_argument("--prev-body", required=False, type=Path, default=None)
    ap.add_argument("--max-history", type=int, default=0)
    args = ap.parse_args()

    runs = json.loads(args.runs.read_text()) if args.runs.is_file() else []
    by_task = _collect_auto_qc(args.artifacts)
    _inject_golden_results(by_task, args.artifacts)
    _inject_determinism_results(by_task, args.artifacts)

    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    overall_counts = {"REJECT": 0, "NEEDS_REVIEW": 0, "ERROR": 0, "APPROVE": 0, "SKIPPED": 0}
    tasks_with_problems: list[str] = []
    for task_name, layers in by_task.items():
        worst_for_task = None
        for r in layers.values():
            if not isinstance(r, dict) or "verdict" not in r:
                continue
            v = (r.get("verdict") or "").upper()
            if v in overall_counts:
                overall_counts[v] += 1
            if v in ("REJECT", "ERROR", "NEEDS_REVIEW"):
                worst_for_task = v if worst_for_task != "REJECT" else worst_for_task
                if v == "REJECT" or worst_for_task != "REJECT":
                    worst_for_task = v
        if worst_for_task:
            tasks_with_problems.append(f"{task_name} ({worst_for_task})")

    if overall_counts["REJECT"] or overall_counts["ERROR"]:
        overall_icon = "❌"
        overall_word = "REJECT" if overall_counts["REJECT"] else "ERROR"
    elif overall_counts["NEEDS_REVIEW"]:
        overall_icon = "🔧"
        overall_word = "NEEDS REVIEW"
    elif overall_counts["APPROVE"]:
        overall_icon = "✅"
        overall_word = "PASS"
    else:
        overall_icon = "🟡"
        overall_word = "PENDING"

    header: list[str] = [
        MARKER,
        f"## {overall_icon} QC Aggregate — {overall_word} · `{args.head_sha[:7]}` · {timestamp}",
        "",
    ]
    if tasks_with_problems:
        header.append("Tasks needing attention: " + ", ".join(f"`{t}`" for t in tasks_with_problems))
        header.append("")

    cohabit = render_cohabit_rows(runs)

    def _assemble(summary_only: bool) -> str:
        parts = list(header)
        if not by_task:
            parts.append("_No `auto_qc` results for this commit yet — workflows still pending or no changed tasks._")
        else:
            for task_name in sorted(by_task):
                section = render_task_section(task_name, by_task[task_name], summary_only=summary_only)
                if section:
                    parts.append(section)
                    # Full <details> blocks get a blank-line separator; compact
                    # bullets don't (else GH renders a loose list with paragraph gaps).
                    if not section.startswith("- "):
                        parts.append("")
        if cohabit:
            parts.append(cohabit)
        return "\n".join(parts)

    # Two-pass gutter: full → collapse passing tasks → hard truncate.
    # Budget < GitHub's 65536-byte comment cap.
    _BUDGET = 55_000
    body = _assemble(summary_only=False)
    if len(body.encode("utf-8")) > _BUDGET:
        body = _assemble(summary_only=True)
    if len(body.encode("utf-8")) > _BUDGET:
        body = _hard_truncate(body, _BUDGET)

    print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
