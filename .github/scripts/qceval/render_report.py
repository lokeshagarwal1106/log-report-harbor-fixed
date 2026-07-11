#!/usr/bin/env python3
"""Render the sticky QC-aggregate PR comment from qceval phase artifacts.

Usage:
  render_report.py <qc_json_dir> <task_path>
      [--head-sha SHA] [--runs runs.json]
      [--pending eval,rubric] [--expect static,llm,docker]

Reads every qceval phase artifact JSON under <qc_json_dir> (recursively, so both a
flat dir and `gh run download`'s per-artifact subdirs work) and renders the
old-qc-aggregate-style markdown: header with overall verdict, a per-task details
block with a Stage|Layer|Status|Detail table, a Findings section (failing checks /
dimensions only, with fixes), and a Data-producing pipelines table.

--runs is a JSON list of workflow runs [{name,status,conclusion,url}] used for the
pipelines table. --pending marks pipelines whose re-run is expected to follow this
change. --expect names phases that MUST be present; a missing one renders as ERROR
so a crashed phase command cannot silently pass the gate.

The output carries two markers: `<!-- qc-aggregate-sticky -->` (first line;
identifies the sticky comment to update in place) and `<!-- worst:VERDICT -->`
(last line; parsed by the Auto QC gate).
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re
import sys
from pathlib import Path

MARKER = "<!-- qc-aggregate-sticky -->"

VERDICT_ICON = {"APPROVE": "✅", "NEEDS_REVIEW": "⚠️", "REJECT": "❌",
                "SKIPPED": "⏸", "ERROR": "🚫"}
RANK = {"REJECT": 3, "ERROR": 2, "NEEDS_REVIEW": 1, "APPROVE": 0, "SKIPPED": 0}

STAGE_ORDER = ("sourcing", "instruction", "environment", "solution", "tests", "structure", "integration")
STAGE_LABEL = {s: s.capitalize() for s in STAGE_ORDER}
STAGE_LABEL["structure"] = "Structure"
LAYER_STAGE = {
    "source_suitability": "sourcing", "provenance_scrub": "sourcing",
    "paper_recency": "sourcing", "grader_robustness": "tests",
    "instruction_static": "instruction", "instruction_quality": "instruction",
    "instruction_captures_novelty": "instruction",
    "environment_static": "environment", "scicode_environment": "environment",
    "mount_completeness": "environment", "asset_integrity": "environment",
    "line_endings": "environment", "answer_leak_scan": "environment",
    "build_reproducible": "environment",
    "solution_static": "solution", "solution_docker": "solution",
    "solution_trajectory_match": "solution", "golden_figures_present": "solution",
    "tasktype_verifier": "tests", "rubric_quality": "tests",
    "skill_validator": "structure",
    "code_generation_static": "tests",
    "literature_synthesis_static": "tests", "error_diagnosis_static": "tests",
    "result_interpretation_static": "tests", "hypothesis_validation_static": "tests",
    "tool_orchestration_static": "tests",
    "oracle_bidirectional": "integration", "determinism": "integration",
    "refusal_probe": "integration",
}
PHASE_ORDER = {"static": 0, "llm": 1, "docker": 2, "harness": 3, "post": 4, "corpus": 5}

# qceval LLM-judge checks carry "score N/10 (pass>=K). rationale" details.
_SCORE_RE = re.compile(r"^score (\d+)/10 \(pass>=\d+\)\.\s*(.*)$", re.DOTALL)
_BUDGET = 55_000  # < GitHub's 65536-byte comment cap


def _flag(args: list[str], name: str, default: str = "") -> str:
    if name not in args:
        return default
    i = args.index(name)
    val = args[i + 1] if i + 1 < len(args) else default
    del args[i:i + 2]
    return val


def _inline(text: str) -> str:
    """Flatten a multi-line string for a markdown list item / table cell."""
    text = (text or "").replace("\r\n", "\n")
    return text.replace("\n\n", "<br/><br/>").replace("\n", " ").replace("|", "\\|")


def _load(qc_dir: str) -> list[dict]:
    results: list[dict] = []
    seen: set[str] = set()
    for f in sorted(glob.glob(os.path.join(qc_dir, "**", "*.json"), recursive=True)):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if not isinstance(d, dict) or "results" not in d:
            continue
        for r in d.get("results", []):
            name = r.get("layer_name", "")
            if name and name not in seen:
                seen.add(name)
                results.append(r)
    return results


def _dim_of(c: dict) -> tuple[int, str] | None:
    """(score, rationale) when the check is an LLM-judge dimension, else None."""
    m = _SCORE_RE.match(c.get("detail") or "")
    return (int(m.group(1)), m.group(2)) if m else None


def _status_cell(r: dict) -> str:
    v = (r.get("verdict") or "").upper()
    return f"{VERDICT_ICON.get(v, '❓')} {v}"


def _detail_cell(r: dict) -> str:
    if r.get("error"):
        return f"`{_inline(str(r['error'])[:140])}`"
    checks = r.get("checks") or []
    if not checks:
        return _inline(r.get("notes") or "—")
    dims = [(c, _dim_of(c)) for c in checks]
    if all(d for _, d in dims):  # LLM-judge layer: show score total
        total = sum(d[0] for _, d in dims)
        low = [c["name"] for c, d in dims if not c.get("passed")]
        cell = f"{total}/{10 * len(dims)}"
        if low:
            cell += " · low: " + ", ".join(low[:3]) + (f" +{len(low)-3}" if len(low) > 3 else "")
        return cell
    passed = sum(1 for c in checks if c.get("passed"))
    if passed == len(checks):
        return f"{passed}/{len(checks)} checks"
    failed = [c["name"] for c in checks if not c.get("passed")]
    return (f"{passed}/{len(checks)} pass · fail: " + ", ".join(failed[:3])
            + (f" +{len(failed)-3}" if len(failed) > 3 else ""))


def _findings_block(r: dict) -> str:
    """Failing checks/dimensions only, with fixes; passing collapsed to a count."""
    parts: list[str] = []
    if r.get("error"):
        parts += ["```", str(r["error"])[:2000], "```"]
        return "\n".join(parts)
    checks = r.get("checks") or []
    failing = [c for c in checks if not c.get("passed")]
    passing = len(checks) - len(failing)
    for c in failing:
        dim = _dim_of(c)
        crit = " **[CRITICAL]**" if c.get("severity") == "critical" else ""
        if dim:
            score, rationale = dim
            parts.append(f"- `{c['name']}` ({score}){crit} — {_inline(rationale)}")
        else:
            line = f"- `{c['name']}`{crit}"
            if c.get("detail"):
                line += f" — {_inline(str(c['detail']))}"
            parts.append(line)
            if c.get("fix"):
                parts.append(f"  **Fix:** {_inline(str(c['fix']))}")
    if passing and failing:
        parts += ["", f"<sub>_({passing} passing check{'s' if passing != 1 else ''} hidden)_</sub>"]
    elif not failing:
        parts.append("_(all items passing)_")
    return "\n".join(parts)


def _task_type(task: str) -> str:
    try:
        import tomllib
        d = tomllib.loads((Path(task) / "task.toml").read_text())
        return d.get("metadata", {}).get("task_type") or d.get("task_type") or "?"
    except Exception:
        return "?"


def _find_reward(d: Path):
    for rel in ("reward.txt", "verifier/reward.txt", "run/reward.txt"):
        p = d / rel
        if p.is_file():
            try:
                return round(float(p.read_text().strip()), 3)
            except Exception:
                pass
    for rel in ("run/reward.json", "meta.json", "reward_details.json", "result.json"):
        p = d / rel
        if p.is_file():
            try:
                o = json.loads(p.read_text())
                for k in ("final_reward", "reward", "score"):
                    if isinstance(o.get(k), (int, float)):
                        return round(float(o[k]), 3)
            except Exception:
                pass
    return None


def _eval_rewards(task: str) -> str:
    evald = Path(task) / "eval"
    if not evald.is_dir():
        return ""
    parts = []
    for m in sorted(p for p in evald.iterdir() if p.is_dir()):
        rw = _find_reward(m)
        parts.append(f"`{m.name}`={rw}" if rw is not None else f"`{m.name}`")
    return ", ".join(parts)


def _pipelines_table(task: str, runs: list[dict], pending: set[str]) -> list[str]:
    lines = ["### Data-producing pipelines", "",
             "_These pipelines produce evaluation data + refined rubrics; "
             "per-model rewards appear in the Eval Baseline row once committed._", "",
             "| Pipeline | Status | Run |", "|---|---|---|"]
    by_name = {r.get("name"): r for r in runs}
    for name, pend_key in (("Eval Baseline", "eval"), ("Rubric Pipeline", "rubric")):
        r = by_name.get(name) or {}
        status, concl = r.get("status") or "", r.get("conclusion") or ""
        if pend_key in pending:
            cell = "⏳ re-run pending"
        elif status == "completed":
            cell = {"success": "✓ ran", "failure": "❌ job failed", "cancelled": "⚪ cancelled",
                    "skipped": "⏭ skipped", "timed_out": "⏱ timeout"}.get(concl, f"❓ {concl}")
        elif status:
            cell = f"🟡 {status}"
        else:
            cell = "⬜ —"
        if name == "Eval Baseline":
            rewards = _eval_rewards(task)
            if rewards:
                cell += f" · {rewards}"
        url = r.get("url") or ""
        lines.append(f"| {name} | {cell} | {f'[view]({url})' if url else '—'} |")
    return lines


def _hard_truncate(body: str, budget: int) -> str:
    marker = (f"\n\n> ⚠️ Body exceeded {budget:,} bytes — trailing detail truncated. "
              "See the Auto QC run artifacts for full content.\n")
    keep = budget - len(marker.encode("utf-8")) - 500
    cut = body.encode("utf-8")[:keep].decode("utf-8", errors="ignore").rsplit("\n", 1)[0]
    unclosed = cut.count("<details") - cut.count("</details>")
    cut += "\n" + "</details>\n" * max(unclosed, 0)
    return cut + marker


def main() -> int:
    args = list(sys.argv[1:])
    pending = {p for p in _flag(args, "--pending").split(",") if p}
    expect = {p for p in _flag(args, "--expect").split(",") if p}
    head_sha = _flag(args, "--head-sha")
    runs_path = _flag(args, "--runs")
    qc_dir = args[0] if args else "."
    task = args[1] if len(args) > 1 else ""
    task_name = Path(task).name if task else "?"

    results = _load(qc_dir)
    runs = []
    if runs_path and Path(runs_path).is_file():
        try:
            runs = json.loads(Path(runs_path).read_text())
        except Exception:
            runs = []

    # A phase whose artifact is missing/unparseable must surface loudly.
    present_phases = {r.get("phase") for r in results}
    for phase in sorted(expect - present_phases):
        results.append({
            "layer_name": f"{phase}_phase", "phase": phase, "verdict": "ERROR",
            "error": f"{phase} phase artifact missing or unparseable (command crashed?)",
            "checks": [],
        })

    counts = {v: 0 for v in VERDICT_ICON}
    for r in results:
        v = (r.get("verdict") or "").upper()
        if v in counts:
            counts[v] += 1
    if counts["REJECT"] or counts["ERROR"]:
        worst = "REJECT" if counts["REJECT"] else "ERROR"
    elif counts["NEEDS_REVIEW"]:
        worst = "NEEDS_REVIEW"
    elif counts["APPROVE"]:
        worst = "APPROVE"
    else:
        worst = "SKIPPED"
    overall_word = {"NEEDS_REVIEW": "NEEDS REVIEW", "APPROVE": "PASS"}.get(worst, worst)
    overall_icon = VERDICT_ICON.get(worst, "🟡")

    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out: list[str] = [MARKER,
                      f"## {overall_icon} QC Aggregate — {overall_word}"
                      + (f" · `{head_sha[:7]}`" if head_sha else "") + f" · {ts}", ""]
    if worst in ("REJECT", "ERROR", "NEEDS_REVIEW"):
        out += [f"Tasks needing attention: `{task_name} ({worst})`", ""]

    if not results:
        out.append("_No qceval results for this commit yet — workflows still pending or no changed task._")
    else:
        shown = [r for r in results if (r.get("verdict") or "").upper() != "SKIPPED"]
        needs_attention = worst in ("REJECT", "ERROR", "NEEDS_REVIEW")
        bits = [f"{VERDICT_ICON[v]} {counts[v]} {v.lower().replace('_', ' ')}"
                for v in ("REJECT", "ERROR", "NEEDS_REVIEW", "APPROVE")
                if counts[v]]
        out += [f"<details{' open' if needs_attention else ''}><summary>",
                f"<strong>{task_name}</strong> · <code>{_task_type(task)}</code> · {' · '.join(bits)}",
                "</summary>", "",
                "| Stage | Layer | Status | Detail |", "|---|---|---|---|"]
        keyed = sorted(shown, key=lambda r: (
            STAGE_ORDER.index(LAYER_STAGE.get(r.get("layer_name", ""), "tests")),
            PHASE_ORDER.get(r.get("phase", ""), 9), r.get("layer_name", "")))
        for r in keyed:
            stage = STAGE_LABEL[LAYER_STAGE.get(r.get("layer_name", ""), "tests")]
            out.append(f"| {stage} | `{r.get('layer_name')}` | {_status_cell(r)} | {_detail_cell(r)} |")

        drills = [r for r in keyed
                  if (r.get("verdict") or "").upper() in ("REJECT", "NEEDS_REVIEW", "ERROR")]
        if drills:
            out += ["", "### Findings", ""]
            for r in sorted(drills, key=lambda r: r.get("layer_name", "")):
                v = (r.get("verdict") or "?").upper()
                out += [f"<details open><summary>{VERDICT_ICON.get(v, '❓')} "
                        f"<code>{r.get('layer_name')}</code> — {v}</summary>", "",
                        _findings_block(r), "", "</details>", ""]
        out += ["", "</details>", ""]

    out += _pipelines_table(task, runs, pending)
    out += ["", f"<!-- worst:{worst} -->"]

    body = "\n".join(out)
    if len(body.encode("utf-8")) > _BUDGET:
        body = _hard_truncate(body, _BUDGET)
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
