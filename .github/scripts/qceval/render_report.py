#!/usr/bin/env python3
"""Render the sticky QC-aggregate PR comment from qceval phase artifacts.

Usage:
  render_report.py <qc_json_dir> <task_path>
      [--head-sha SHA] [--runs runs.json]
      [--pending eval] [--expect static,llm,docker]
  render_report.py --check-gate <rendered_summary.md>

Reads every qceval phase artifact JSON under <qc_json_dir> (recursively, so both a
flat dir and `gh run download`'s per-artifact subdirs work) and renders the
old-qc-aggregate-style markdown: header with overall verdict, a per-task details
block with a Stage|Layer|Status|Detail table, a Findings section (all failed checks
plus advisory findings on passing dimensions), and a Data-producing pipelines table.

--runs is a JSON list of workflow runs [{name,status,conclusion,url}] used for the
pipelines table. --pending marks pipelines whose re-run is expected to follow this
change. --expect names phases that MUST be present; a missing one renders as ERROR
so a crashed phase command cannot silently pass the gate.

The output carries three markers: `<!-- qc-aggregate-sticky -->` (first line,
identifies the sticky comment to update in place), `<!-- worst:VERDICT -->`
(worst displayed layer finding), and `<!-- gate:VERDICT -->` (the canonical
blocking aggregate verdict from the phase artifacts, parsed by workflow gates).
Only the final `gate` marker controls workflow success.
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
_PHASE_TOKEN_RE = {
    phase: re.compile(rf"(?:^|[/_.-]){re.escape(phase)}(?:[/_.-]|$)")
    for phase in PHASE_ORDER
}
_FOOTER_MARKER_RE = re.compile(r"<!-- (?:worst|gate):[A-Z_]+ -->")
_GATE_MARKER_RE = re.compile(r"^<!-- gate:([A-Z_]+) -->$", re.MULTILINE)
_BUDGET = 64_000  # Leave headroom below GitHub's 65,536-byte comment cap.


def _flag(args: list[str], name: str, default: str = "") -> str:
    if name not in args:
        return default
    i = args.index(name)
    val = args[i + 1] if i + 1 < len(args) else default
    del args[i:i + 2]
    return val


def _inline(text: str) -> str:
    """Flatten a multi-line string for a markdown list item / table cell."""
    text = _sanitize_untrusted(text).replace("\r\n", "\n")
    return text.replace("\n\n", "<br/><br/>").replace("\n", " ").replace("|", "\\|")


def _sanitize_untrusted(text: object) -> str:
    """Prevent artifact/task text from impersonating the trusted final gate marker."""
    return str(text or "").replace("<!--", "&lt;!--").replace("-->", "--&gt;")


def _worst_of(verdicts, *, default: str = "SKIPPED") -> str:
    values = {str(v).upper() for v in verdicts}
    for verdict in ("REJECT", "ERROR", "NEEDS_REVIEW", "APPROVE", "SKIPPED"):
        if verdict in values:
            return verdict
    return default


def _artifact_phase(path: Path, rows: list[dict]) -> str | None:
    lowered = path.as_posix().lower()
    path_phase = next((phase for phase, pattern in _PHASE_TOKEN_RE.items()
                       if pattern.search(lowered)), None)
    if path_phase is not None:
        return path_phase
    phases = {str(r.get("phase", "")) for r in rows if r.get("phase") in PHASE_ORDER}
    return phases.pop() if len(phases) == 1 else None


def _artifact_rows_error(raw_rows: object, phase: str) -> str | None:
    """Return why a phase artifact cannot be trusted, or ``None`` when valid."""
    if not isinstance(raw_rows, list) or not raw_rows:
        return "results must be a non-empty list"
    verdicts: list[str] = []
    for index, row in enumerate(raw_rows):
        if not isinstance(row, dict):
            return f"results[{index}] must be an object"
        if not isinstance(row.get("layer_name"), str) or not row["layer_name"].strip():
            return f"results[{index}].layer_name must be a non-empty string"
        if row.get("phase") != phase:
            return f"results[{index}].phase must equal {phase!r}"
        verdict = str(row.get("verdict", "")).upper()
        if verdict not in VERDICT_ICON:
            return f"results[{index}].verdict is invalid"
        verdicts.append(verdict)
        checks = row.get("checks")
        if not isinstance(checks, list) or not all(
                isinstance(check, dict) for check in checks):
            return f"results[{index}].checks must be a list of objects"
        for check_index, check in enumerate(checks):
            prefix = f"results[{index}].checks[{check_index}]"
            if (not isinstance(check.get("name"), str)
                    or not check["name"].strip()):
                return f"{prefix}.name must be a non-empty string"
            if not isinstance(check.get("passed"), bool):
                return f"{prefix}.passed must be a boolean"
            severity = check.get("severity")
            if (not check["passed"]
                    and severity not in {"critical", "major", "minor"}):
                return f"{prefix}.severity is invalid for a failed check"
            if severity is not None and severity not in {"critical", "major", "minor"}:
                return f"{prefix}.severity is invalid"
            if "detail" in check and not isinstance(check["detail"], str):
                return f"{prefix}.detail must be a string"
        if verdict in {"APPROVE", "NEEDS_REVIEW", "REJECT"} and not checks:
            return f"results[{index}] has a substantive verdict but no checks"
    if all(verdict == "SKIPPED" for verdict in verdicts):
        return "all layer rows are SKIPPED; an empty phase must aggregate to ERROR"
    return None


def _load_artifacts(qc_dir: str) -> tuple[list[dict], dict[str, str]]:
    """Load display rows plus each phase artifact's canonical blocking verdict.

    A phase artifact's top-level verdict has already applied the registry's
    ``blocking`` metadata. Raw child rows remain available for display, but an
    advisory child ERROR must not turn an approving phase into a blocking gate.
    """
    results: list[dict] = []
    phase_verdicts: dict[str, str] = {}
    seen: set[str] = set()
    for f in sorted(glob.glob(os.path.join(qc_dir, "**", "*.json"), recursive=True)):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        raw_rows = d.get("results")
        rows = ([r for r in raw_rows if isinstance(r, dict)]
                if isinstance(raw_rows, list) else [])
        phase = _artifact_phase(Path(f), rows)
        if phase is not None:
            artifact_verdict = str(d.get("verdict", "")).upper()
            row_error = _artifact_rows_error(raw_rows, phase)
            top_error = (
                "top-level verdict is invalid"
                if artifact_verdict not in VERDICT_ICON
                else "top-level SKIPPED cannot represent a completed phase"
                if artifact_verdict == "SKIPPED" else None
            )
            if row_error or top_error:
                artifact_verdict = "ERROR"
                rows = [{
                    "layer_name": f"{phase}_phase", "phase": phase,
                    "verdict": "ERROR", "checks": [],
                    "error": "phase artifact is malformed: "
                    + (row_error or top_error or "invalid artifact"),
                }]
            phase_verdicts[phase] = _worst_of(
                (phase_verdicts.get(phase), artifact_verdict), default="ERROR")
        for r in rows:
            name = r.get("layer_name", "")
            if name and name not in seen:
                seen.add(name)
                results.append(r)
    return results, phase_verdicts


def _load(qc_dir: str) -> list[dict]:
    """Compatibility wrapper for callers that only need the layer rows."""
    return _load_artifacts(qc_dir)[0]


def _worst_artifact_verdict(verdicts) -> str:
    """Compatibility helper for tests/callers that pass a list or phase mapping."""
    values = verdicts.values() if isinstance(verdicts, dict) else verdicts
    return _worst_of(values)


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
        low = [_inline(c["name"]) for c, d in dims if not c.get("passed")]
        cell = f"{total}/{10 * len(dims)}"
        if low:
            cell += " · low: " + ", ".join(low[:3]) + (f" +{len(low)-3}" if len(low) > 3 else "")
        return cell
    passed = sum(1 for c in checks if c.get("passed"))
    if passed == len(checks):
        return f"{passed}/{len(checks)} checks"
    failed = [_inline(c["name"]) for c in checks if not c.get("passed")]
    return (f"{passed}/{len(checks)} pass · fail: " + ", ".join(failed[:3])
            + (f" +{len(failed)-3}" if len(failed) > 3 else ""))


def _list_field(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v)]
    return []


def _nested_findings(c: dict, *, compact: bool = False) -> list[str]:
    """Render every finding without changing the parent check verdict.

    Compact mode omits quoted evidence, usually the largest repeated field across
    independent samples. The immutable qceval JSON artifact remains complete.
    """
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
        if evidence and not compact:
            line += " **Evidence:** " + " · ".join(_inline(v) for v in evidence)
        if finding.get("impact"):
            line += f" **Impact:** {_inline(str(finding['impact']))}"
        if finding.get("fix"):
            line += f" **Fix:** {_inline(str(finding['fix']))}"
        lines.append(line)
    return lines


def _has_findings(r: dict) -> bool:
    return any(c.get("findings") for c in (r.get("checks") or []))


def _findings_block(r: dict, *, compact: bool = False) -> str:
    """Render every finding; collapse only passing checks that have none."""
    parts: list[str] = []
    if r.get("error"):
        parts += ["```", _sanitize_untrusted(r["error"])[:2000], "```"]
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
            parts.append(f"- `{_inline(c['name'])}` {shown}{status} — {_inline(rationale)}")
            parts.extend(_nested_findings(c, compact=compact))
        else:
            line = f"- `{_inline(c['name'])}`{status}"
            if c.get("detail"):
                line += f" — {_inline(str(c['detail']))}"
            parts.append(line)
            if c.get("fix"):
                parts.append(f"  **Fix:** {_inline(str(c['fix']))}")
            parts.extend(_nested_findings(c, compact=compact))
    if passing_hidden and reported:
        parts += ["", f"<sub>_({passing_hidden} passing check{'s' if passing_hidden != 1 else ''} without findings hidden)_</sub>"]
    elif not reported and not r.get("error"):
        parts.append("_(all items passing)_")
    if compact and any(c.get("findings") for c in reported):
        parts += [
            "",
            "<sub>Quoted evidence for every finding remains available in the Auto QC "
            "run artifacts.</sub>",
        ]
    return "\n".join(parts)


class _FindingBlock:
    __slots__ = ("full", "compact")

    def __init__(self, *, full: str, compact: str):
        self.full = full
        self.compact = compact


def _join_report(parts: list[object], *, compact: bool) -> str:
    return "\n".join(
        part.compact if compact and isinstance(part, _FindingBlock)
        else part.full if isinstance(part, _FindingBlock)
        else str(part)
        for part in parts
    )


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
# This is a shipping gate: a task passes when at least one target model legitimately
# scores at or below the ceiling. Missing/quarantined cells cannot create a pass, but
# they do not erase one earned by another valid cell. A complete valid matrix is needed
# only for REJECT (too easy).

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
    """The target matrix that must be complete before a too-easy rejection."""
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


def _calibration_block(task: str) -> tuple[str, list[str]]:
    evald = Path(task) / "eval"
    ceiling = _ceiling()
    rule = (
        f"A task may be submitted for review once any model legitimately scores at "
        f"or below **{ceiling}**. It fails as too easy only when every target model "
        "has a valid score above the ceiling."
    )
    head = ["### Calibration — difficulty gate", ""]

    present = {p.name: p for p in evald.iterdir() if p.is_dir()} if evald.is_dir() else {}
    if not present:
        return "PENDING", head + [f"⏳ Pending — no eval cells committed yet. {rule}", ""]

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
    # One legitimate low score is sufficient to submit for review. Missing or
    # quarantined cells matter only when deciding whether every target model is above
    # the ceiling, so they block a too-easy rejection but never erase an earned pass.
    caveat = []
    if not_run:
        caveat.append(f"{fmt(not_run)} not yet run")
    if quarantined:
        caveat.append(f"{fmt(quarantined)} quarantined — no legitimate score")

    if lowest_model is not None and valid[lowest_model] <= ceiling:
        state = "APPROVE"
        verdict = (
            f"✅ **Pass (eligible for review)** — `{lowest_model}` scored **{lowest}**, "
            f"at or below the **{ceiling}** ceiling. One legitimate qualifying score "
            "is sufficient."
        )
        if caveat:
            verdict += (
                f" Other target cells are incomplete ({'; '.join(caveat)}), but they "
                "are not required for submission."
            )
    elif caveat or not valid:
        state = "ERROR"
        verdict = (
            "❓ **Inconclusive** — no valid score currently qualifies for review, and "
            f"the target matrix is incomplete ({'; '.join(caveat) or 'no valid scores'}). "
            "The missing or quarantined model could still qualify, so the task cannot "
            "yet be rejected as too easy. Re-run the eval."
        )
    else:
        state = "REJECT"
        verdict = (f"❌ **Fail (too easy)** — no model legitimately scored at or below the "
                   f"**{ceiling}** ceiling (lowest **{lowest}**, `{lowest_model}`). Move "
                   f"information out of the prompt into the paper-retrieval burden, or add/strengthen "
                   f"a prompt-aligned load-bearing discriminator. Do not tune rubric weights from "
                   f"which criteria these models happened to pass or fail.")
        verdict += " _Advisory: one run per model._"
    tail = ["", verdict, ""]
    if extras:
        tail += [f"<sub>Ignored eval dir(s) not in the target matrix: "
                 f"{', '.join(f'`{m}`' for m in extras)} — stale leftovers; delete them.</sub>", ""]
    return state, head + rows + tail


def _pipelines_table(
    task: str, runs: list[dict], pending: set[str]
) -> tuple[str, list[str]]:
    lines = ["### Data-producing pipelines", "",
             "_Produces the evaluation data; per-model rewards appear here once committed, "
             "and feed the calibration verdict below._", "",
             "| Pipeline | Status | Run |", "|---|---|---|"]
    by_name = {r.get("name"): r for r in runs}
    # Rubric Pipeline dropped: rubric-pipeline.yml is .disabled, so the row was permanently
    # "⬜ —" and implied a pipeline that never runs.
    gate = "APPROVE"
    for name, pend_key in (("Eval Baseline", "eval"),):
        r = by_name.get(name) or {}
        status, concl = r.get("status") or "", r.get("conclusion") or ""
        if pend_key in pending:
            cell = "⏳ re-run pending"
            gate = "PENDING"
        elif status == "completed":
            cell = {"success": "✓ ran", "failure": "❌ job failed", "cancelled": "⚪ cancelled",
                    "skipped": "⏭ skipped", "timed_out": "⏱ timeout"}.get(concl, f"❓ {concl}")
            if concl != "success":
                gate = "ERROR"
        elif status:
            cell = f"🟡 {status}"
            gate = "PENDING"
        else:
            cell = "⬜ —"
            gate = "ERROR"
        if name == "Eval Baseline":
            rewards = _eval_rewards(task)
            if rewards:
                cell += f" · {rewards}"
        url = r.get("url") or ""
        lines.append(f"| {name} | {cell} | {f'[view]({url})' if url else '—'} |")
    if "eval" in pending:
        # The task changed and the workflow chain is about to regenerate the eval
        # matrix.  Committed cells describe the previous task revision; in a
        # depth-1 Actions checkout their staleness cannot always be established by
        # git history, so they must not issue a transient too-easy rejection here.
        calibration_gate = "PENDING"
        calibration_lines = [
            "### Calibration — difficulty gate",
            "",
            "⏳ Pending — the evaluation matrix is being regenerated for this task "
            "revision; existing scores are historical and do not gate this run.",
            "",
        ]
    else:
        calibration_gate, calibration_lines = _calibration_block(task)
    if calibration_gate == "APPROVE":
        # A legitimate qualifying score is the complete submission requirement. An
        # overall matrix workflow may still be red because another model crashed, but
        # that does not invalidate the qualifying cell.
        gate = "APPROVE"
    elif calibration_gate == "REJECT":
        gate = "REJECT"
    elif calibration_gate in {"ERROR", "PENDING"} and gate != "PENDING":
        # A completed/missing Eval pipeline with no conclusive full matrix is a
        # blocking data error.  During an explicitly pending rerun it stays pending.
        gate = "ERROR"
    return gate, lines + [""] + calibration_lines


def _hard_truncate(body: str, budget: int) -> str:
    notice = (f"\n\n> ⚠️ Body exceeded {budget:,} bytes — verbose finding detail truncated. "
              "See the Auto QC run artifacts for full content.\n")
    # Gate markers and the pipeline/calibration explanation are trusted renderer
    # output. Preserve that whole tail; only verbose per-layer finding detail may be
    # truncated. Otherwise a red gate can survive while the reason for it disappears.
    footer_lines: list[str] = []
    for line in reversed(body.splitlines()):
        if not line.strip() and not footer_lines:
            continue
        if _FOOTER_MARKER_RE.fullmatch(line):
            footer_lines.append(line)
            continue
        break
    footer = "\n".join(reversed(footer_lines)) + ("\n" if footer_lines else "")
    footer_start = body.rfind(footer_lines[-1]) if footer_lines else len(body)
    pipeline_marker = "\n### Data-producing pipelines\n"
    marker_at = body.rfind(pipeline_marker, 0, footer_start)
    if marker_at >= 0:
        tail_start = marker_at + 1
        trusted_tail = body[tail_start:].rstrip() + "\n"
        content = body[:tail_start].rstrip()
    else:
        trusted_tail = footer
        content = body[:footer_start].rstrip() if footer_lines else body

    # The trusted tail is small and bounded in production. Retain the old footer-only
    # fallback for a pathological synthetic tail larger than the entire comment budget.
    if len((notice + trusted_tail).encode("utf-8")) > budget:
        trusted_tail = footer
        content = body[:footer_start].rstrip() if footer_lines else body

    reserved = len((notice + trusted_tail).encode("utf-8")) + 1024
    keep = max(0, budget - reserved)
    while True:
        cut = content.encode("utf-8")[:keep].decode("utf-8", errors="ignore")
        cut = cut.rsplit("\n", 1)[0] if "\n" in cut else ""
        unclosed = cut.count("<details") - cut.count("</details>")
        # Never let the trusted pipeline/calibration tail become part of a verbose
        # provider-error code block cut in half at the byte boundary.
        fence_close = "```\n" if cut.count("```") % 2 else ""
        result = (cut + "\n" + fence_close
                  + "</details>\n" * max(unclosed, 0) + notice + trusted_tail)
        overflow = len(result.encode("utf-8")) - budget
        if overflow <= 0 or keep == 0:
            return result
        keep = max(0, keep - overflow - 32)


def _fit_report(parts: list[object], budget: int) -> str:
    """Prefer full findings, then lossless compact findings, then hard truncation."""
    body = _join_report(parts, compact=False)
    if len(body.encode("utf-8")) > budget:
        body = _join_report(parts, compact=True)
    if len(body.encode("utf-8")) > budget:
        body = _hard_truncate(body, budget)
    return body


def _check_gate(body: str) -> int:
    """Validate one canonical gate footer and map it to a workflow exit code."""
    markers = _GATE_MARKER_RE.findall(body)
    if len(markers) != 1:
        print(f"::error::renderer produced {len(markers)} gate markers (expected exactly 1)")
        return 1
    verdict = markers[0]
    if body.rstrip().splitlines()[-1] != f"<!-- gate:{verdict} -->":
        print("::error::trusted gate marker is not the final report line")
        return 1
    if verdict in ("APPROVE", "NEEDS_REVIEW"):
        return 0
    if verdict in ("REJECT", "ERROR"):
        print(f"::error::qceval found blocking issues ({verdict})")
        return 1
    print(f"::error::unrecognized qceval gate verdict: {verdict}")
    return 1


def main() -> int:
    args = list(sys.argv[1:])
    if args[:1] == ["--check-gate"]:
        if len(args) != 2:
            print("::error::usage: render_report.py --check-gate <summary.md>")
            return 1
        try:
            return _check_gate(Path(args[1]).read_text(encoding="utf-8"))
        except OSError as exc:
            print(f"::error::cannot read rendered summary: {exc}")
            return 1
    pending = {p for p in _flag(args, "--pending").split(",") if p}
    expect = {p for p in _flag(args, "--expect").split(",") if p}
    head_sha = _flag(args, "--head-sha")
    runs_path = _flag(args, "--runs")
    qc_dir = args[0] if args else "."
    task = args[1] if len(args) > 1 else ""
    task_name = _inline(Path(task).name if task else "?")

    results, phase_verdicts = _load_artifacts(qc_dir)
    runs = []
    if runs_path and Path(runs_path).is_file():
        try:
            runs = json.loads(Path(runs_path).read_text())
        except Exception:
            runs = []

    pipeline_gate, pipeline_lines = _pipelines_table(task, runs, pending)

    # A phase whose artifact is missing/unparseable must surface loudly.
    present_phases = set(phase_verdicts)
    for phase in sorted(expect - present_phases):
        results.append({
            "layer_name": f"{phase}_phase", "phase": phase, "verdict": "ERROR",
            "error": f"{phase} phase artifact missing or unparseable (command crashed?)",
            "checks": [],
        })
        phase_verdicts[phase] = "ERROR"

    counts = {v: 0 for v in VERDICT_ICON}
    for r in results:
        v = (r.get("verdict") or "").upper()
        if v in counts:
            counts[v] += 1
    layer_worst = _worst_of(v for v, count in counts.items() if count)
    # Phase JSON's top-level verdict is qceval.report.aggregate(): unlike raw layer
    # counts, it knows which registered layers are blocking. This is the workflow gate.
    gate_worst = (_worst_of(phase_verdicts.values())
                  if phase_verdicts else layer_worst)
    if pipeline_gate == "REJECT":
        gate_worst = "REJECT"
    elif pipeline_gate == "ERROR" and gate_worst != "REJECT":
        gate_worst = "ERROR"
    # The sticky report still surfaces advisory findings; its display status may be
    # more severe than the blocking gate without making the check red.
    worst = _worst_of((layer_worst, gate_worst))
    overall_word = {"NEEDS_REVIEW": "NEEDS REVIEW", "APPROVE": "PASS"}.get(worst, worst)
    overall_icon = VERDICT_ICON.get(worst, "🟡")

    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out: list[object] = [MARKER,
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
                f"<strong>{task_name}</strong> · <code>{_inline(_task_type(task))}</code> · {' · '.join(bits)}",
                "</summary>", "",
                "| Stage | Layer | Status | Detail |", "|---|---|---|---|"]
        keyed = sorted(shown, key=lambda r: (
            STAGE_ORDER.index(LAYER_STAGE.get(r.get("layer_name", ""), "tests")),
            PHASE_ORDER.get(r.get("phase", ""), 9), r.get("layer_name", "")))
        for r in keyed:
            stage = STAGE_LABEL[LAYER_STAGE.get(r.get("layer_name", ""), "tests")]
            out.append(
                f"| {stage} | `{_inline(r.get('layer_name'))}` | "
                f"{_status_cell(r)} | {_detail_cell(r)} |"
            )

        drills = [r for r in keyed
                  if ((r.get("verdict") or "").upper()
                      in ("REJECT", "NEEDS_REVIEW", "ERROR") or _has_findings(r))]
        if drills:
            out += ["", "### Findings", ""]
            for r in sorted(drills, key=lambda r: r.get("layer_name", "")):
                v = (r.get("verdict") or "?").upper()
                out += [f"<details open><summary>{VERDICT_ICON.get(v, '❓')} "
                        f"<code>{_inline(r.get('layer_name'))}</code> — {v}</summary>", "",
                        _FindingBlock(
                            full=_findings_block(r),
                            compact=_findings_block(r, compact=True),
                        ), "", "</details>", ""]
        out += ["", "</details>", ""]

    out += pipeline_lines
    out += ["", f"<!-- worst:{worst} -->", f"<!-- gate:{gate_worst} -->"]

    body = _fit_report(out, _BUDGET)
    # ``_hard_truncate`` preserves the trusted footer with a trailing newline.
    # Normalize at the output boundary so the workflow's ``tail -n 1`` check sees
    # the gate marker instead of an extra blank physical line.
    sys.stdout.write(body.rstrip("\n") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
