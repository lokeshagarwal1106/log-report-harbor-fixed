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
import re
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
            except (ValueError, OSError) as exc:
                detail = f"unparseable reward.txt: {exc}"
        bucket = by_task.setdefault(task_name, {})
        bucket.setdefault("__meta__", {"task_type": None})
        bucket["golden_self_test"] = {
            "layer_name": "golden_self_test",
            "stage": "integration",
            "execution_phase": 3,
            "verdict": verdict,
            "mean_score": mean_score,
            "checks": [{"name": "reward_above_threshold", "passed": verdict == "APPROVE", "detail": detail}],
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
            except json.JSONDecodeError as exc:
                detail = f"unparseable diff_report.json: {exc}"
        bucket = by_task.setdefault(task_name, {})
        bucket.setdefault("__meta__", {"task_type": None})
        bucket["determinism"] = {
            "layer_name": "determinism",
            "stage": "integration",
            "execution_phase": 3,
            "verdict": verdict,
            "mean_score": 10.0 if verdict == "APPROVE" else 0.0,
            "checks": [{"name": "answer_json_within_tolerance", "passed": verdict == "APPROVE", "detail": detail}],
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
        mean = r.get("mean_score") or 0
        low = [d for d in dims if d.get("score", 10) <= 5]
        if low:
            return f"mean {mean:.1f}; low: " + ", ".join(d["id"].split("_", 1)[0] for d in low[:5])
        return f"mean {mean:.1f}"
    return r.get("notes") or "—"


def _layer_details_block(layer_name: str, r: dict[str, Any]) -> str:
    """<details> body for one layer with non-APPROVE verdict."""
    parts: list[str] = []
    parts.append(f"#### `{layer_name}` — {r.get('verdict','?')}")
    parts.append("")
    if r.get("error"):
        parts.append("```")
        parts.append(str(r["error"])[:2000])
        parts.append("```")
        return "\n".join(parts)
    for c in r.get("checks") or []:
        icon = "✅" if c.get("passed") else "❌"
        line = f"- {icon} `{c['name']}`"
        if c.get("detail"):
            line += f" — {c['detail']}"
        parts.append(line)
        if c.get("expanded") and not c.get("passed"):
            parts.append("  ```")
            for ln in str(c["expanded"]).splitlines()[:15]:
                parts.append(f"  {ln}")
            parts.append("  ```")
    for d in r.get("dimensions") or []:
        score = d.get("score", "?")
        try:
            icon = "✅" if int(score) >= 7 else ("🔧" if int(score) >= 6 else "❌")
        except (TypeError, ValueError):
            icon = "❓"
        crit = " **[CRITICAL]**" if d.get("critical") else ""
        rationale = (d.get("rationale") or "")[:300]
        parts.append(f"- {icon} `{d['id']}` ({score}){crit} — {rationale}")
    return "\n".join(parts)


def render_task_section(task_name: str, layers: dict[str, dict[str, Any]]) -> str:
    """One <details> block per task with the layer-level table + per-layer drill-downs."""
    meta = layers.pop("__meta__", {})
    task_type = meta.get("task_type") or "?"
    if not layers:
        return ""

    by_stage: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, r in layers.items():
        stage = r.get("stage") or "instruction"
        by_stage.setdefault(stage, []).append((name, r))

    verdict_counts = {"APPROVE": 0, "NEEDS_REVIEW": 0, "REJECT": 0, "SKIPPED": 0, "ERROR": 0}
    for r in layers.values():
        v = (r.get("verdict") or "").upper()
        if v in verdict_counts:
            verdict_counts[v] += 1
    summary_bits = []
    for v in ("REJECT", "NEEDS_REVIEW", "APPROVE", "SKIPPED", "ERROR"):
        if verdict_counts[v]:
            summary_bits.append(f"{VERDICT_ICON[v]} {verdict_counts[v]} {v.lower().replace('_', ' ')}")

    lines: list[str] = []
    needs_attention = (
        verdict_counts["REJECT"] or verdict_counts["ERROR"] or verdict_counts["NEEDS_REVIEW"]
    )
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
        (name, r) for name, r in layers.items()
        if (r.get("verdict") or "").upper() in ("REJECT", "NEEDS_REVIEW", "ERROR")
    ]
    if failed_drills:
        lines.append("")
        lines.append("<details><summary>findings</summary>")
        lines.append("")
        for name, r in sorted(failed_drills, key=lambda kv: kv[0]):
            lines.append(_layer_details_block(name, r))
            lines.append("")
        lines.append("</details>")

    lines.append("")
    lines.append("</details>")
    return "\n".join(lines)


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
        url = r.get("url") or ""
        link = f"[view]({url})" if url else "—"
        lines.append(f"| {name} | {status} | {link} |")
    return "\n".join(lines)


def extract_history(prev_body: str, max_history: int) -> str:
    """Pull collapsed `<details data-prev=...>` blocks from prev_body, keep up to max_history."""
    if not prev_body or max_history <= 0:
        return ""
    prev_blocks = re.findall(
        r'<details data-prev="[^"]*">.*?</details>',
        prev_body, flags=re.DOTALL,
    )
    return "\n\n".join(prev_blocks[: max_history])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True, type=Path)
    ap.add_argument("--artifacts", required=True, type=Path)
    ap.add_argument("--prev-body", required=True, type=Path)
    ap.add_argument("--head-sha", required=True)
    ap.add_argument("--max-history", type=int, default=1)
    args = ap.parse_args()

    runs = json.loads(args.runs.read_text()) if args.runs.is_file() else []
    prev_body = args.prev_body.read_text() if args.prev_body.is_file() else ""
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

    out: list[str] = [
        MARKER,
        f"## {overall_icon} QC Aggregate — {overall_word} · `{args.head_sha[:7]}` · {timestamp}",
        "",
    ]
    if tasks_with_problems:
        out.append("Tasks needing attention: " + ", ".join(f"`{t}`" for t in tasks_with_problems))
        out.append("")
    if not by_task:
        out.append("_No `auto_qc` results for this commit yet — workflows still pending or no changed tasks._")
    else:
        for task_name in sorted(by_task):
            section = render_task_section(task_name, by_task[task_name])
            if section:
                out.append(section)
                out.append("")

    cohabit = render_cohabit_rows(runs)
    if cohabit:
        out.append(cohabit)

    history = extract_history(prev_body, args.max_history)
    if history:
        out.append("")
        out.append("---")
        out.append("")
        out.append(history)

    if prev_body and MARKER in prev_body:
        body_start = prev_body.find(MARKER) + len(MARKER)
        prev_inner = prev_body[body_start:].lstrip("\n").rstrip()
        if prev_inner and "data-prev=" not in prev_inner[:200]:
            wrapped = (
                f'<details data-prev="{dt.datetime.now(dt.timezone.utc).isoformat()}">'
                f"<summary>previous run</summary>\n\n{prev_inner}\n\n</details>"
            )
            out.append("")
            out.append("---")
            out.append("")
            out.append(wrapped)

    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
