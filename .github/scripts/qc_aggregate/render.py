#!/usr/bin/env python3
"""Render the sticky QC-aggregate PR comment from collected run statuses +
downloaded artifacts. Reads inputs from disk, prints the comment body to
stdout. Designed to be invoked from qc-aggregate.yml.

Inputs (paths via CLI or env):
    --runs       /tmp/qc/runs.json           # list of {name, conclusion, status, url, run_id, ...}
    --artifacts  /tmp/qc/artifacts/<wf_file>/...  # downloaded artifacts per workflow
    --prev-body  /tmp/qc/prev_body.md         # existing comment body (for history extraction)
    --head-sha   <SHA>
    --pr-number  <N>
    --max-history 5                          # number of previous revisions to keep collapsed at bottom

Output: prints markdown to stdout (the comment body).
"""
from __future__ import annotations
import argparse, datetime as dt, json, re, sys, html
from pathlib import Path

MARKER = "<!-- mercor-qc-aggregate -->"

# ──────────────────────────────────────────────────────────────────────────────
# Status icons / strings
# ──────────────────────────────────────────────────────────────────────────────
def emoji(status: str, conclusion: str) -> str:
    """Icon derived from the workflow run's status + conclusion."""
    if status == "missing":
        return "⬜️ —"
    if status != "completed":
        return f"🟡 {status}"
    return {
        "success":   "✅ PASS",
        "failure":   "❌ FAIL",
        "cancelled": "⚪ cancelled",
        "skipped":   "⏭ skipped",
        "neutral":   "🔵 neutral",
        "timed_out": "⏱ timeout",
        "action_required": "⚠️ action required",
    }.get(conclusion, f"❓ {conclusion}")


def emoji_for_verdict(verdict: str | None) -> str | None:
    """Icon derived from an artifact's semantic verdict (overrides workflow
    exit code for advisory workflows). Returns None if the verdict string
    isn't recognised — caller falls back to the workflow-status emoji."""
    if not verdict:
        return None
    v = verdict.strip().upper()
    return {
        "PASS":              "✅ PASS",
        "PASS_TASKER":       "✅ PASS_TASKER",
        "PASS_REVIEWER":     "✅ PASS_REVIEWER",
        "NEEDS_REVISION":    "🔧 NEEDS_REVISION",
        "REJECT":            "❌ REJECT",
        "FAIL":              "❌ FAIL",
        "NEUTRAL":           "🔵 neutral",
    }.get(v)


def _task_from_files_reviewed(d: dict) -> str | None:
    """Extract `tasks/<name>` from artifact JSON's files_reviewed list."""
    files = d.get("files_reviewed") or []
    for f in files:
        m = re.match(r"tasks/([^/]+)/", str(f))
        if m:
            return f"tasks/{m.group(1)}"
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Per-workflow detail extractors
# Each takes the path to that workflow's artifact dir (or None) and returns
# a (score_cell, detail_markdown) tuple.
#   - score_cell: a short string to put in the summary table's "Score" column
#   - detail_markdown: a markdown block to put inside a <details> for that wf
# ──────────────────────────────────────────────────────────────────────────────

def _safe_load(p: Path) -> dict | None:
    try:
        if p.is_file() and p.stat().st_size > 0:
            return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _find_json(artifact_dir: Path | None, glob_pat: str) -> list[Path]:
    """Find every matching JSON under the artifact dir, deduping by content stem."""
    if not artifact_dir or not artifact_dir.is_dir():
        return []
    return sorted(artifact_dir.rglob(glob_pat))


# Validate Task Structure ─────────────────────────────────────────────────────
def detail_validate(artifact_dir, run_info):
    # No artifacts uploaded; only the run's check status matters.
    if run_info.get("conclusion") == "failure":
        return ("—", f"_See [run]({run_info.get('url','')}) for which task(s) failed the runnable preflight or canonical `test.sh` check._", None)
    if run_info.get("conclusion") == "success":
        return ("✓", "_All changed tasks pass structural validation and canonical `test.sh` check._", None)
    return ("—", "", None)


# Instruction QC ─────────────────────────────────────────────────────────────
def detail_instruction_qc(artifact_dir, run_info):
    """Surface FULL feedback content from the Instruction QC artifact JSON
    so the aggregator owns it. The workflow no longer posts its own
    per-task PR comment — all feedback lives here."""
    files = _find_json(artifact_dir, "*.json")
    files = [f for f in files if f.suffix == ".json" and not f.name.endswith(".stderr.json")]
    if not files:
        return ("—", "_(no instruction-qc JSON artifact found)_", None)
    parts = []
    score_cells = []
    BADGE = {
        "PASS_REVIEWER":  "✅ **PASS_REVIEWER**",
        "PASS_TASKER":    "✅ **PASS_TASKER**",
        "NEEDS_REVISION": "🔧 **NEEDS_REVISION**",
        "REJECT":         "❌ **REJECT**",
    }
    # Track worst per-task verdict so the summary table can flag it
    VERDICT_RANK = {"PASS_REVIEWER": 0, "PASS_TASKER": 1, "NEEDS_REVISION": 2, "REJECT": 3}
    worst_rec = None
    for f in files:
        d = _safe_load(f)
        if not isinstance(d, dict): continue
        task_path = d.get("task_path") or d.get("task") or f.stem.replace("instruction_qc_", "")
        score = d.get("score", "?"); max_score = d.get("max_score", 200)
        rec = d.get("recommendation", "?")
        if rec in VERDICT_RANK:
            if worst_rec is None or VERDICT_RANK[rec] > VERDICT_RANK[worst_rec]:
                worst_rec = rec
        trig = d.get("trigger", "")
        badge = BADGE.get(rec, f"**{rec}**")
        score_cells.append(f"{score}/{max_score}")

        # Header per task
        parts.append(f"### `{task_path}`")
        parts.append("")
        bits = [f"**Verdict:** {badge}", f"**Score:** `{score}/{max_score}`"]
        if trig:
            bits.append(f"**Trigger:** `{trig}`")
        parts.append(" &nbsp;·&nbsp; ".join(bits))
        parts.append("")

        # Feedback summary as a blockquote (renders cleanly even nested in <details>)
        fb_text = (d.get("feedback") or {}).get("text", "")
        if fb_text:
            parts.append("**Feedback:**")
            parts.append("")
            for line in fb_text.rstrip().split("\n"):
                parts.append(f"> {line}" if line.strip() else ">")
            parts.append("")

        # Low-scoring rubrics → table (best for scannability)
        rubrics = (d.get("grader") or {}).get("rubrics") or {}
        low_rows = []
        for rid, block in rubrics.items():
            if not isinstance(block, dict): continue
            rs = block.get("score")
            if isinstance(rs, (int, float)) and int(rs) < 8:
                fb_short = (block.get("feedback") or "").replace("|", "\\|").replace("\n", " ").strip()[:240]
                low_rows.append(f"| `{rid}` | {int(rs)} | {fb_short} |")
        if low_rows:
            parts.append("**Per-rubric breakdown (scores < 8):**")
            parts.append("")
            parts.append("| Rubric | Score | Grader feedback |")
            parts.append("|---|---:|---|")
            parts.extend(low_rows)
            parts.append("")
        parts.append("---")
        parts.append("")
    # Drop the trailing separator
    while parts and parts[-1] in ("", "---"):
        parts.pop()
    score_cell = ", ".join(score_cells) if score_cells else "—"
    return (score_cell, "\n".join(parts), worst_rec)


# Verifier QC ────────────────────────────────────────────────────────────────
def detail_verifier_qc(artifact_dir, run_info):
    files = _find_json(artifact_dir, "verifier_quality.json")
    if not files:
        return ("—", "_(no `verifier_quality.json` artifact found)_", None)
    parts = []
    score_cells = []
    VERDICT_RANK = {"PASS": 0, "NEEDS_REVISION": 1, "REJECT": 2}
    worst_rec = None
    BADGE = {
        "PASS":              "✅ **PASS**",
        "NEEDS_REVISION":    "🔧 **NEEDS_REVISION**",
        "REJECT":            "❌ **REJECT**",
    }
    for f in files:
        d = _safe_load(f) or {}
        # Prefer task path from files_reviewed; fall back to artifact dir name
        task_hint = _task_from_files_reviewed(d) or f.parent.name or f.stem
        total = d.get("total_score", "?"); max_s = d.get("max_score", 100)
        rec = d.get("recommendation", "?")
        if rec in VERDICT_RANK:
            if worst_rec is None or VERDICT_RANK[rec] > VERDICT_RANK[worst_rec]:
                worst_rec = rec
        score_cells.append(f"{total}/{max_s}")
        badge = BADGE.get(rec, f"**{rec}**")

        # Header
        parts.append(f"### `{task_hint}`")
        parts.append("")
        parts.append(f"**Verdict:** {badge} &nbsp;·&nbsp; **Score:** `{total}/{max_s}`")
        parts.append("")

        # Summary as blockquote
        summary = d.get("summary","")
        if summary:
            parts.append("**Summary:**")
            parts.append("")
            for line in summary.split("\n"):
                parts.append(f"> {line}" if line.strip() else ">")
            parts.append("")

        # Weakest dimensions
        dims = d.get("dimensions") or {}
        low = sorted(
            [(k, v.get("score", 0)) for k, v in dims.items() if isinstance(v.get("score"), int)],
            key=lambda x: x[1],
        )[:3]
        if low:
            parts.append("**Weakest dimensions:** " + ", ".join(
                f"`{k.split('_',1)[0]}`={s}" for k, s in low
            ))
            parts.append("")

        # Issues — each as its own ##### heading with bolded labels and separator
        issues = d.get("issues") or []
        if issues:
            parts.append("**Top issues:**")
            parts.append("")
            for i, it in enumerate(issues[:6], 1):
                sev = (it.get("severity") or "").upper()
                file_ = it.get("file") or "?"
                loc = it.get("location") or "?"
                issue = (it.get("issue") or "").rstrip()
                fix = (it.get("suggested_fix") or "").rstrip()
                sev_badge = {"CRITICAL": "🔴 CRITICAL", "WARNING": "🟡 WARNING", "INFO": "ℹ INFO"}.get(sev, sev)
                parts.append(f"##### {i}. {sev_badge} — `{file_}`")
                parts.append("")
                parts.append(f"**Location:** `{loc}`")
                parts.append("")
                parts.append(f"**Problem:** {issue}")
                if fix:
                    parts.append("")
                    parts.append(f"**Suggested fix:** {fix}")
                parts.append("")
                parts.append("---")
                parts.append("")
            # Trim trailing ---
            while parts and parts[-1] in ("", "---"):
                parts.pop()
            parts.append("")
        parts.append("")
    while parts and parts[-1] == "":
        parts.pop()
    score_cell = ", ".join(score_cells) if score_cells else "—"
    return (score_cell, "\n".join(parts), worst_rec)


# Eval Baseline ──────────────────────────────────────────────────────────────
def detail_eval_baseline(artifact_dir, run_info):
    files = _find_json(artifact_dir, "meta.json")
    if not files:
        return ("—", "_(no `eval/<model>/meta.json` artifacts found — see [run]({}))_".format(run_info.get("url","")), None)
    rows = []
    score_cells = []
    for f in files:
        d = _safe_load(f) or {}
        reward = d.get("final_reward") or d.get("reward")
        exit_code = d.get("exit_code", "?")
        model = d.get("model") or f.parent.parent.name
        task = d.get("task") or "?"
        rows.append(f"- `{task}` @ `{model}` — reward `{reward}`, exit `{exit_code}`")
        if isinstance(reward, (int, float)):
            score_cells.append(f"{model}:{reward:.2f}")
    md = "\n".join(rows) if rows else "_no rows_"
    score_cell = ", ".join(score_cells) if score_cells else "—"
    return (score_cell, md, None)


# Golden Self-Test ───────────────────────────────────────────────────────────
def detail_golden(artifact_dir, run_info):
    # Look for any reward-like file in /tmp/verifier-logs/. The workflow already
    # surfaces reward in its job summary; without the raw, just link to it.
    files = list((artifact_dir or Path("/nonexistent")).rglob("reward*")) if artifact_dir else []
    reward = None
    for f in files:
        if not f.is_file(): continue
        try:
            txt = f.read_text(encoding="utf-8", errors="replace").strip()
            m = re.search(r"[0-9.]+", txt)
            if m:
                reward = float(m.group())
                break
        except Exception:
            continue
    if reward is None:
        conc = run_info.get("conclusion") or ""
        if conc == "failure":
            return ("FAIL", "_Golden failed its own verifier — see [run]({}) for the diff. Common causes: tight programmatic_tolerance, rubric item the golden answer doesn't satisfy, schema mismatch between `check_*.py` and `solution/`._".format(run_info.get('url','')), None)
        if conc == "success":
            return ("✓", "_Golden passes its own verifier._", None)
        return ("—", "", None)
    return (f"{reward:.2f}", f"_Golden reward: `{reward}` (pass threshold 0.9)._", None)


# Determinism Check ──────────────────────────────────────────────────────────
def detail_determinism(artifact_dir, run_info):
    files = _find_json(artifact_dir, "diff_report.json")
    if not files:
        conc = run_info.get("conclusion") or ""
        if conc == "success":
            return ("✓", "_All compared fields stable across runs within tolerance._", None)
        return ("—", "_(no diff_report.json artifact found — see [run]({}))_".format(run_info.get("url","")), None)
    parts = []
    score_cells = []
    for f in files:
        d = _safe_load(f) or {}
        ident = d.get("identical")
        div = d.get("fields_diverging") or []
        miss = d.get("fields_only_in_subset") or []
        cmp_ = d.get("fields_compared", "?")
        wit = d.get("fields_within_tolerance", "?")
        tol = d.get("tolerance", "?")
        n = d.get("n_runs", "?")
        task_hint = f.parent.name
        score_cells.append("✓" if ident else f"{len(div)} div / {len(miss)} miss")
        parts.append(f"#### `{task_hint}`")
        if ident:
            parts.append(f"- ✅ deterministic — {wit}/{cmp_} fields stable across {n} runs (tol `{tol}`)")
        else:
            parts.append(f"- ❌ NON-deterministic — {len(div)} diverging, {len(miss)} missing-in-some-runs across {n} runs (tol `{tol}`)")
            if div:
                parts.append("- diverging fields:")
                for it in div[:8]:
                    parts.append(f"  - `{it.get('field')}` — values `{it.get('values')}`, max_abs_diff `{it.get('max_abs_diff')}`")
            if miss:
                parts.append("- fields appearing in only a subset of runs:")
                for it in miss[:5]:
                    parts.append(f"  - `{it.get('field')}` — values `{it.get('values')}`")
        parts.append("")
    score_cell = ", ".join(score_cells) if score_cells else "—"
    return (score_cell, "\n".join(parts), None)


# Rubric Synth ───────────────────────────────────────────────────────────────
def detail_rubric_synth(artifact_dir, run_info):
    files = _find_json(artifact_dir, "rubric_quality.json")
    eval_files = _find_json(artifact_dir, "rubric_eval.json")
    if not files and not eval_files:
        return ("—", "_(no rubric_quality.json or rubric_eval.json artifact found)_", None)
    parts = []
    score_cells = []
    # rubric_eval has the baseline score (= calibration)
    eval_by_task = {f.parent.name: _safe_load(f) or {} for f in eval_files}
    for f in files:
        d = _safe_load(f) or {}
        task_hint = f.parent.name
        cal = (d.get("calibration") or {})
        cal_score = cal.get("baseline_score")
        cal_in = cal.get("in_range")
        summary = d.get("summary") or {}
        n = summary.get("n_items","?")
        passed = summary.get("items_passed","?")
        needs = summary.get("items_needs_revision","?")
        rej = summary.get("items_rejected","?")
        stacked = summary.get("stacked_items","?")
        ovlp = summary.get("items_with_overlap","?")
        expert_fail = summary.get("items_expert_fails","?")
        rewrites = summary.get("rewrites_suggested","?")
        score_cells.append(f"{n} items, cal `{cal_score}`")
        parts.append(f"#### `{task_hint}`")
        parts.append(f"- **Calibration**: baseline reward `{cal_score}` (target [0.4, 0.6]) — in_range=`{cal_in}`")
        parts.append(f"- **Item recommendations**: PASS=`{passed}`, NEEDS_REVISION=`{needs}`, REJECT=`{rej}`")
        parts.append(f"- **Issues**: stacked=`{stacked}`, overlapping=`{ovlp}`, expert_fails=`{expert_fail}`, rewrites suggested=`{rewrites}`")
        # Surface top 3 rewrites
        items = d.get("items") or []
        rewrites_list = [
            (it.get("id"), (it.get("suggested_rewrite") or {}).get("rewrite") if isinstance(it.get("suggested_rewrite"), dict) else it.get("suggested_rewrite"))
            for it in items
        ]
        nontrivial = [(i, r) for i, r in rewrites_list if r and isinstance(r, str) and r.strip().lower() != "no rewrite needed"]
        if nontrivial:
            parts.append("- top suggested rewrites:")
            for i, r in nontrivial[:3]:
                parts.append(f"  - **item {i}**: {r[:240]}{'…' if len(r) > 240 else ''}")
        parts.append("")
    score_cell = "; ".join(score_cells) if score_cells else "—"
    return (score_cell, "\n".join(parts), None)


# Dispatcher ─────────────────────────────────────────────────────────────────
EXTRACTORS = {
    "Validate Task Structure": detail_validate,
    "Instruction QC":          detail_instruction_qc,
    "Verifier QC":             detail_verifier_qc,
    "Eval Baseline":           detail_eval_baseline,
    "Golden Self-Test":        detail_golden,
    "Determinism Check":       detail_determinism,
    "Rubric Synth":            detail_rubric_synth,
}

# Map workflow name → artifact-folder slug (matches what qc-aggregate.yml uses)
ARTIFACT_SLUG = {
    "Validate Task Structure": "validate-task-structure",
    "Instruction QC":          "instruction-qc",
    "Verifier QC":             "verifier-qc",
    "Eval Baseline":           "eval-baseline",
    "Golden Self-Test":        "golden-self-test",
    "Determinism Check":       "determinism-check",
    "Rubric Synth":            "rubric-synth",
}

GATING = {"Validate Task Structure", "Eval Baseline", "Rubric Synth"}


# ──────────────────────────────────────────────────────────────────────────────
# Main render
# ──────────────────────────────────────────────────────────────────────────────
def render(runs: list[dict], artifacts_root: Path, head_sha: str,
           prev_body: str | None, max_history: int) -> str:
    lines: list[str] = [MARKER, "", "# QC Aggregate Report", ""]
    now = dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines.append(f"Latest commit: `{head_sha[:7]}`  •  Updated: `{now}`")
    lines.append("")

    # Build per-workflow details first (so we can put their score in the
    # summary table). Extractors return (score_cell, body, override_verdict).
    by_name: dict[str, dict] = {r["name"]: r for r in runs}
    details: dict[str, tuple[str, str, str | None]] = {}
    for name, extractor in EXTRACTORS.items():
        run = by_name.get(name, {"conclusion": "pending", "status": "missing", "url": ""})
        slug = ARTIFACT_SLUG[name]
        adir = artifacts_root / slug
        try:
            result = extractor(adir if adir.is_dir() else None, run)
            # Backward-compat: extractor may return 2-tuple
            if len(result) == 2:
                result = (result[0], result[1], None)
            details[name] = result
        except Exception as e:
            details[name] = ("err", f"_render error: {e}_", None)

    def icon_for(name: str) -> str:
        """Workflow conclusion icon — overridden by artifact verdict where present.
        Critical: advisory workflows exit 0 even on REJECT verdicts, so the
        raw workflow conclusion would mislead. The override gives the truth."""
        r = by_name.get(name, {})
        _, _, override = details.get(name, ("", "", None))
        if override:
            verdict_icon = emoji_for_verdict(override)
            if verdict_icon:
                return verdict_icon
        return emoji(r.get("status",""), r.get("conclusion",""))

    def summary_section(title: str, names: list[str]) -> list[str]:
        out = [f"## {title}", "",
               "| Workflow | Result | Score | Run |",
               "|---|---|---|---|"]
        for n in names:
            r = by_name.get(n, {})
            e = icon_for(n)
            url = r.get("url") or ""
            link = f"[run]({url})" if url else "—"
            score_cell, _, _ = details.get(n, ("—", "", None))
            out.append(f"| {n} | {e} | {score_cell} | {link} |")
        return out

    lines += summary_section("Gating chain (blocks merge if a required check fails)",
                             ["Validate Task Structure", "Eval Baseline", "Rubric Synth"])
    lines.append("")
    lines += summary_section("Advisory checks (run in parallel)",
                             ["Instruction QC", "Verifier QC", "Golden Self-Test", "Determinism Check"])
    lines.append("")

    # Per-workflow details. Auto-open when the run failed OR when the
    # artifact verdict is REJECT/NEEDS_REVISION/FAIL.
    lines.append("## Detail")
    lines.append("")
    for name in EXTRACTORS.keys():
        score_cell, body, override = details.get(name, ("—", "", None))
        body = (body or "").strip()
        if not body:
            continue
        r = by_name.get(name, {})
        e = icon_for(name)
        bad_verdict = (override or "").upper() in {"REJECT", "FAIL", "NEEDS_REVISION"}
        bad_run = r.get("conclusion") == "failure"
        open_attr = " open" if (bad_verdict or bad_run) else ""
        lines.append(f"<details{open_attr}><summary><strong>{name}</strong> — {e}</summary>")
        lines.append("")
        lines.append(body)
        lines.append("")
        lines.append("</details>")
        lines.append("")

    # Previous run (singular): keep the immediately-prior commit's body
    # collapsed at the bottom. Each new commit replaces the previous "previous
    # run". Markers let the next render find and re-archive the current body.
    prev_sha = None
    prev_block = None
    if prev_body:
        head_match = re.search(r"Latest commit:\s*`([a-f0-9]+)`", prev_body)
        prev_head = head_match.group(1) if head_match else None
        # If prev body is from a DIFFERENT commit, archive its "current" portion
        # (everything except its own previous-run section).
        if prev_head and prev_head != head_sha[:7]:
            prev_sha = prev_head
            cur_strip = re.split(
                r"^## Previous run\s*$", prev_body, maxsplit=1, flags=re.MULTILINE
            )[0].strip()
            if cur_strip.startswith(MARKER):
                cur_strip = cur_strip[len(MARKER):].lstrip()
            prev_block = cur_strip
        else:
            # Same SHA → don't rotate; preserve whatever previous-run was there.
            m = re.search(
                r"<!-- history-entry sha=(?P<sha>\S+) -->\s*(?P<block>.*?)<!-- /history-entry -->",
                prev_body, flags=re.DOTALL,
            )
            if m:
                prev_sha = m.group("sha")
                prev_block = m.group("block").strip()

    if prev_sha and prev_block:
        lines.append("## Previous run")
        lines.append("")
        lines.append(f"<details><summary>Commit <code>{prev_sha}</code></summary>")
        lines.append("")
        lines.append(f"<!-- history-entry sha={prev_sha} -->")
        lines.append(prev_block)
        lines.append("<!-- /history-entry -->")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    # Legend + footer
    lines.append("---")
    lines.append("Legend: ✅ PASS  ❌ FAIL  🟡 in-progress  ⬜️ not started  ⏭ skipped")
    lines.append("")
    lines.append("<sub>Auto-generated by the <code>QC Aggregate Report</code> workflow. Updates after each QC workflow completes.</sub>")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--prev-body", default=None)
    ap.add_argument("--head-sha", required=True)
    ap.add_argument("--max-history", type=int, default=5)
    args = ap.parse_args()
    runs = json.loads(Path(args.runs).read_text())
    artifacts_root = Path(args.artifacts)
    prev = None
    if args.prev_body and Path(args.prev_body).is_file():
        prev = Path(args.prev_body).read_text(encoding="utf-8", errors="replace")
    body = render(runs, artifacts_root, args.head_sha, prev, args.max_history)
    print(body)


if __name__ == "__main__":
    main()
