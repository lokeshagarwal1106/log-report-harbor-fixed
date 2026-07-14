#!/usr/bin/env python3
"""Render the sticky QC-aggregate PR comment from qceval phase artifacts.

Usage:
  render_report.py <qc_json_dir> <task_path>
      [--head-sha SHA] [--runs runs.json]
      [--pending eval] [--expect static,llm,docker]

Reads every qceval phase artifact JSON under <qc_json_dir> (recursively, so both a
flat dir and `gh run download`'s per-artifact subdirs work) and renders the
old-qc-aggregate-style markdown: header with overall verdict, a per-task details
block with a Stage|Layer|Status|Detail table, a Findings section (all failed checks
plus advisory findings on passing dimensions), and a Data-producing pipelines table.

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
import subprocess
import sys
from pathlib import Path

MARKER = "<!-- qc-aggregate-sticky -->"

VERDICT_ICON = {"APPROVE": "✅", "NEEDS_REVIEW": "⚠️", "REJECT": "❌",
                "SKIPPED": "⏸", "ERROR": "🚫"}
RANK = {"REJECT": 3, "ERROR": 2, "NEEDS_REVIEW": 1, "APPROVE": 0, "SKIPPED": 0}

STAGE_ORDER = ("sourcing", "instruction", "environment", "solution", "tests", "structure", "integration")
STAGE_LABEL = {s: s.capitalize() for s in STAGE_ORDER}
STAGE_LABEL["structure"] = "Structure"
# Every registered layer must appear here. An unmapped layer is silently bucketed into
# "tests" by the .get(..., "tests") fallback below, which is how method_alignment — a
# BLOCKING judge comparing the prompt against solve.py — was rendering under "Tests".
# Keep this in lock-step with the layers in projects/scicode/layers/.
LAYER_STAGE = {
    # sourcing
    "source_suitability": "sourcing", "provenance_scrub": "sourcing",
    # instruction
    "instruction_quality": "instruction",
    "instruction_captures_novelty": "instruction",
    # environment
    "environment_static": "environment", "scicode_environment": "environment",
    "asset_integrity": "environment",
    "line_endings": "environment", "answer_leak_scan": "environment",
    "build_reproducible": "environment",
    # solution (the golden: what it ships and whether it implements the prompt)
    "solution_docker": "solution",
    "method_alignment": "solution",
    # tests (the graders and the rubric)
    "grader_robustness": "tests",
    "tasktype_verifier": "tests", "rubric_quality": "tests",
    # structure
    "skill_validator": "structure", "dup_task_detect": "structure",
    # integration (runs the thing: docker/harness, and the post-rollout run grid)
    "oracle_bidirectional": "integration", "determinism": "integration",
    "refusal_probe": "integration",
    "run_validity_classifier": "integration", "capture_integrity": "integration",
    "completeness_gate": "integration", "judge_fail_closed": "integration",
    "calibration_band": "integration", "cross_model_parity": "integration",
}
PHASE_ORDER = {"static": 0, "llm": 1, "docker": 2, "harness": 3, "post": 4, "corpus": 5}

# qceval LLM-judge checks carry "score N/10 (pass>=K[; samples a, b, c]). rationale"
# details. The samples clause is present only when the judge's samples disagreed.
_SCORE_RE = re.compile(
    r"^score (\d+)/10 \(pass>=\d+(?:; samples ([\d, ]+))?\)\.\s*(.*)$", re.DOTALL)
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


def _dim_of(c: dict) -> tuple[int, str, str] | None:
    """(score, samples, rationale) when the check is an LLM-judge dimension, else None.
    samples is "" when the judge's samples agreed (no spread worth showing)."""
    m = _SCORE_RE.match(c.get("detail") or "")
    return (int(m.group(1)), m.group(2) or "", m.group(3)) if m else None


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


def _list_field(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v)]
    return []


def _nested_findings(c: dict) -> list[str]:
    """Render every cross-sample finding without changing the parent check verdict."""
    lines: list[str] = []
    for index, finding in enumerate(c.get("findings") or [], 1):
        if not isinstance(finding, dict):
            finding = {"summary": str(finding)}
        fid = _inline(str(finding.get("finding_id") or ""))
        label = f"`{fid}`" if fid else f"Finding {index}"
        support = finding.get("support")
        sample_count = finding.get("sample_count")
        support_text = ""
        if (isinstance(support, int) and isinstance(sample_count, int)
                and sample_count >= 1):
            support_text = f" _(reported by {support}/{sample_count} samples)_"
        summary = _inline(str(finding.get("summary") or ""))
        line = f"  {index}. {label}{support_text}"
        if summary:
            line += f" — {summary}"
        locations = _list_field(finding.get("locations"))
        evidence = _list_field(finding.get("evidence"))
        if locations:
            line += " **Location:** " + ", ".join(f"`{_inline(v)}`" for v in locations)
        if evidence:
            line += " **Evidence:** " + " · ".join(_inline(v) for v in evidence)
        if finding.get("impact"):
            line += f" **Impact:** {_inline(str(finding['impact']))}"
        if finding.get("fix"):
            line += f" **Fix:** {_inline(str(finding['fix']))}"
        lines.append(line)
    return lines


def _has_findings(r: dict) -> bool:
    return any(c.get("findings") for c in (r.get("checks") or []))


def _findings_block(r: dict) -> str:
    """Render every finding; collapse only passing checks that have none."""
    parts: list[str] = []
    if r.get("error"):
        parts += ["```", str(r["error"])[:2000], "```"]
        return "\n".join(parts)
    checks = r.get("checks") or []
    reported = [c for c in checks if not c.get("passed") or c.get("findings")]
    passing_hidden = sum(
        1 for c in checks if c.get("passed") and not c.get("findings")
    )
    for c in reported:
        dim = _dim_of(c)
        if c.get("passed"):
            status = " **[PASS / ADVISORY]**"
        else:
            status = " **[CRITICAL]**" if c.get("severity") == "critical" else ""
        if dim:
            score, spread, rationale = dim
            shown = f"**{score}/10**" + (f" (samples {spread})" if spread else "")
            parts.append(f"- `{c['name']}` {shown}{status} — {_inline(rationale)}")
            parts.extend(_nested_findings(c))
        else:
            line = f"- `{c['name']}`{status}"
            if c.get("detail"):
                line += f" — {_inline(str(c['detail']))}"
            parts.append(line)
            if c.get("fix"):
                parts.append(f"  **Fix:** {_inline(str(c['fix']))}")
            parts.extend(_nested_findings(c))
    if passing_hidden and reported:
        parts += ["", f"<sub>_({passing_hidden} passing check{'s' if passing_hidden != 1 else ''} without findings hidden)_</sub>"]
    elif not reported:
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


# --- calibration (SKILL.md step 6: the difficulty gate) --------------------- #
#
# The post stage that owns this layer does not run in CI (see DESIGN.md), so the number
# was never produced and the reviewer was deciding blind. It is derived here from the
# eval cells the Eval Baseline commits, which is all the rule needs.
#
# Advisory on purpose: it is ONE run per model, and reward is 0.30*programmatic +
# 0.70*judge — both noisy — so a bright line at the ceiling would flap. The remedy for
# "too easy" is a task redesign (a human call), not something CI can apply. This reports
# the number and the verdict; it does not block.

def _manifest() -> dict:
    try:
        import tomllib
        mf = Path(__file__).resolve().parent / "projects" / "scicode" / "manifest.toml"
        return tomllib.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _ceiling() -> float:
    """The calibration ceiling, from the project manifest (single source of truth)."""
    band = _manifest().get("calibration_band")
    if isinstance(band, list) and len(band) == 2:
        try:
            return float(band[1])
        except (TypeError, ValueError):
            pass
    return 0.5


def _target_models() -> list[str]:
    """The models the grid is expected to contain. Needed because the two verdicts are NOT
    symmetric: `keeper` needs only ONE model below the ceiling (so it can be called from a
    partial grid), but `too easy` asserts EVERY model is at or above it — which cannot be
    concluded while a model is missing or quarantined, since that model could still score
    below. Without this, a task with one 0.87 cell committed and two models still running
    was reported "too easy"."""
    tm = _manifest().get("target_models")
    return [str(m) for m in tm] if isinstance(tm, list) and tm else []


def _cell_status(task: str, model_dir: Path):
    """(reward, validity) for one eval cell.

    Validity comes from the real classifier (post.classify), NOT from the reward alone. A
    run that crashed or never acted still has a reward of 0.0, because test.sh writes 0.0
    upfront so a killed verifier still yields a number — so counting it as an honest score
    would certify a too-easy task as a keeper on the strength of a broken run. Non-VALID
    cells are excluded from the verdict and shown as excluded; UNKNOWN (the classifier
    could not decide structurally) is excluded too and rendered as needs-human-review.
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from qceval.context import RunCell
        from projects.scicode.layers.post import Cls, _reward, classify
        cell = RunCell(task, model_dir.name, "", model_dir)
        cls, why = classify(cell)
        return _reward(model_dir), ("VALID" if cls is Cls.VALID else cls.value), why
    except Exception:
        # Never let the classifier take the whole comment down: fall back to the reward,
        # with the same standing as a classifier-produced UNKNOWN (quarantined, human call).
        return _find_reward(model_dir), "UNKNOWN", "validity classifier unavailable"


def _cell_is_stale(task: str, model_dir: Path) -> bool:
    """True when the task's grading-relevant content changed after this cell was stored.

    Primary signal: the task_fingerprint store_run.py stamped into meta.json at run
    time, recomputed against the working tree now. Cells stored before the fingerprint
    existed fall back to git: the last commit touching the grading-relevant paths
    (instruction.md, task.toml, environment/, tests/) vs the cell's timestamp_utc.
    If neither signal is available (no meta, no git history), the cell is NOT called
    stale — absence of evidence must not quarantine a possibly-current run.
    """
    try:
        meta = json.loads((model_dir / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    stamped = meta.get("task_fingerprint")
    if stamped:
        try:
            import importlib.util
            fp_path = Path(__file__).resolve().parent.parent / "task_fingerprint.py"
            spec = importlib.util.spec_from_file_location("task_fingerprint", fp_path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.task_fingerprint(Path(task)) != stamped
        except Exception:
            return False
    ts = meta.get("timestamp_utc")
    if not ts:
        return False
    try:
        paths = [f"{task}/{p}" for p in ("instruction.md", "task.toml", "environment", "tests")]
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--"] + paths,
            capture_output=True, text=True, timeout=30,
        )
        last_change = out.stdout.strip()
        if out.returncode != 0 or not last_change:
            return False
        from datetime import datetime
        changed = datetime.fromisoformat(last_change)
        stored = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return changed > stored
    except Exception:
        return False


def _calibration_block(task: str) -> list[str]:
    evald = Path(task) / "eval"
    ceiling = _ceiling()
    rule = (f"A task **passes** if any model legitimately scores at or below **{ceiling}**, and "
            f"**fails** otherwise. A quarantined run has no legitimate score, so it cannot earn "
            f"a pass.")
    head = ["### Calibration — difficulty gate (advisory)", ""]

    present = {p.name: p for p in evald.iterdir() if p.is_dir()} if evald.is_dir() else {}
    if not present:
        return head + [f"⏳ Pending — no eval cells committed yet. {rule}", ""]

    # The gate is the manifest's target matrix and nothing else. A cell for a model
    # outside the matrix (a leftover from an older matrix, or a mistyped model id) must
    # not enter the table or the verdict — a stray model scoring under the ceiling would
    # otherwise certify the task as a keeper on a model nobody targets. Extras are named
    # below the table so they get cleaned up rather than silently ignored.
    targets = _target_models()
    models = targets if targets else sorted(present)
    extras = sorted(set(present) - set(models))

    rows = ["| Model | Reward | Run |", "|---|---|---|"]
    valid: dict[str, float] = {}
    not_run: list[str] = []       # no cell committed yet
    quarantined: list[str] = []   # ran, but the run is not scorable (crash / stale / …)
    for model in models:
        d = present.get(model)
        if d is None:
            rows.append(f"| `{model}` | — | ⏳ not yet run |")
            not_run.append(model)
            continue
        rw, status, why = _cell_status(task, d)
        if _cell_is_stale(task, d):
            # The run predates the current grading-relevant task content, so whatever it
            # says — a reward, a crash, a refusal — describes a task that no longer
            # exists. It can neither pass nor fail the current one, and a crash label
            # would misread as "the current task crashes this model". Excluded; re-run.
            was = "" if status == "VALID" else f" (was: {status.lower()})"
            status, why = "STALE", f"task changed after this run{was}; re-run"
        shown = round(rw, 3) if rw is not None else "—"
        if status == "VALID" and rw is not None:
            valid[model] = rw
            rows.append(f"| `{model}` | {shown} | ✓ valid |")
        elif status == "UNKNOWN":
            rows.append(f"| `{model}` | {shown} | ❔ UNKNOWN — needs human review "
                        f"({_inline(why)[:60]}) |")
            quarantined.append(model)
        else:
            rows.append(f"| `{model}` | {shown} | ⚠️ {status} — excluded ({_inline(why)[:60]}) |")
            quarantined.append(model)

    lowest_model = min(valid, key=valid.get) if valid else None
    lowest = round(valid[lowest_model], 3) if lowest_model else None
    fmt = lambda ms: ", ".join(f"`{m}`" for m in ms)
    # A run with no legitimate score is not ambiguity, it is absence of evidence: it cannot
    # earn the task a pass. So the verdict is decidable from the legitimate scores alone —
    # pass if any is at or below the ceiling, fail otherwise. (Re-running a failed model can
    # still flip a fail to a pass, which is why the fail says so.)
    caveat = []
    if not_run:
        caveat.append(f"{fmt(not_run)} not yet run")
    if quarantined:
        caveat.append(f"{fmt(quarantined)} quarantined — no legitimate score")

    if lowest_model is not None and valid[lowest_model] <= ceiling:
        verdict = (f"✅ **Pass (keeper)** — `{lowest_model}` scored **{lowest}**, at or below the "
                   f"**{ceiling}** ceiling, so at least one model legitimately finds this hard.")
    elif not valid:
        verdict = (f"❓ **Inconclusive** — no model produced a legitimate score "
                   f"({'; '.join(caveat)}), so there is nothing to judge. Re-run the eval.")
    else:
        verdict = (f"❌ **Fail (too easy)** — no model legitimately scored at or below the "
                   f"**{ceiling}** ceiling (lowest **{lowest}**, `{lowest_model}`). Move "
                   f"information out of the prompt into the paper-retrieval burden, or add/strengthen "
                   f"a prompt-aligned load-bearing discriminator. Do not tune rubric weights from "
                   f"which criteria these models happened to pass or fail.")
        if caveat:
            verdict += (f" _Note: {'; '.join(caveat)} — a re-run of those could still land at or "
                        f"below the ceiling and flip this to a pass._")
        verdict += " _Advisory: one run per model._"
    tail = ["", verdict, ""]
    if extras:
        tail += [f"<sub>Ignored eval dir(s) not in the target matrix: "
                 f"{', '.join(f'`{m}`' for m in extras)} — stale leftovers; delete them.</sub>", ""]
    return head + rows + tail


def _pipelines_table(task: str, runs: list[dict], pending: set[str]) -> list[str]:
    lines = ["### Data-producing pipelines", "",
             "_Produces the evaluation data; per-model rewards appear here once committed, "
             "and feed the calibration verdict below._", "",
             "| Pipeline | Status | Run |", "|---|---|---|"]
    by_name = {r.get("name"): r for r in runs}
    # Rubric Pipeline dropped: rubric-pipeline.yml is .disabled, so the row was permanently
    # "⬜ —" and implied a pipeline that never runs.
    for name, pend_key in (("Eval Baseline", "eval"),):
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
    return lines + [""] + _calibration_block(task)


def _hard_truncate(body: str, budget: int) -> str:
    notice = (f"\n\n> ⚠️ Body exceeded {budget:,} bytes — trailing detail truncated. "
              "See the Auto QC run artifacts for full content.\n")

    # The workflow gate parses this marker from the rendered comment.  Findings
    # can make the body large, so reserve space for the marker rather than
    # accidentally truncating it with the trailing detail.
    gate_match = re.search(r"(?m)^(<!-- worst:[A-Z_]+ -->)\s*\Z", body)
    gate_marker = gate_match.group(1) if gate_match else ""
    content = body[:gate_match.start()].rstrip() if gate_match else body
    suffix = notice + (f"\n{gate_marker}\n" if gate_marker else "")

    # Closing an interrupted <details> block consumes a little additional
    # space. Recalculate if necessary so the final UTF-8 body stays in budget.
    keep = max(budget - len(suffix.encode("utf-8")) - 500, 0)
    while True:
        cut = content.encode("utf-8")[:keep].decode(
            "utf-8", errors="ignore"
        ).rsplit("\n", 1)[0]
        unclosed = max(cut.count("<details") - cut.count("</details>"), 0)
        candidate = cut + "\n" + "</details>\n" * unclosed + suffix
        overflow = len(candidate.encode("utf-8")) - budget
        if overflow <= 0 or keep == 0:
            return candidate
        keep = max(keep - overflow - 16, 0)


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
        has_findings = any(_has_findings(r) for r in shown)
        needs_attention = worst in ("REJECT", "ERROR", "NEEDS_REVIEW") or has_findings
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
                  if ((r.get("verdict") or "").upper()
                      in ("REJECT", "NEEDS_REVIEW", "ERROR") or _has_findings(r))]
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
