"""Pre-Harbor LLM-judge layers: human-input quality.

Each is a thin llm_judge() call; per-task-type variation is just a prompt path.
Also hosts skill_validator, a static layer that runs the vendored authoring
validator and renders its checks in the QC report.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from qceval.context import Context
from qceval.helpers import llm_judge
from qceval.registry import layer
from qceval.result import CheckResult, LayerResult, check, checks, skip
from qceval.services.llm import DocumentRejectedError


@layer(phase="static", blocking=True)
def skill_validator(ctx: Context) -> LayerResult:
    """Run the vendored authoring validator (scripts/validate_task.py) as a blocking
    static gate and render each of its checks. A validator FAIL becomes a critical
    failed check (so the layer verdict is REJECT); a WARN is rendered as a
    passed-but-noted check so it still surfaces. Not vendored -> the layer skips."""
    start = Path(ctx.task.dir).resolve()
    validator: Path | None = None
    for base in (start, *start.parents):
        cand = base / ".agents" / "skills" / "sci-agent-task-writer" / "scripts" / "validate_task.py"
        if cand.is_file():
            validator = cand
            break
    if validator is None:
        return skip("skill validator not vendored")

    proc = subprocess.run(
        [sys.executable or "python3", str(validator), "--json", str(ctx.task.dir)],
        capture_output=True, text=True, timeout=120,
    )
    try:
        data = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        tail = (proc.stderr or "")[-400:]
        return check(
            "skill_validator", False, critical=True,
            detail=f"skill validator crashed (exit {proc.returncode}): {tail}",
            fix="run scripts/validate_task.py --json <task_dir> locally and fix the crash",
        )

    items: list[CheckResult] = []
    for r in data.get("results", []):
        status = r.get("status")
        message = str(r.get("message", ""))
        detail = ("[warn] " if status == "WARN" else "") + message
        items.append(CheckResult(
            name=r.get("check", "check"),
            passed=(status != "FAIL"),
            severity=("critical" if status == "FAIL" else "major"),
            detail=detail,
        ))
    return checks(items)


def _prompt(ctx: Context, *candidates: str) -> str | None:
    for rel in candidates:
        try:
            return ctx.prompt(rel)
        except FileNotFoundError:
            continue
    return None


_MAX_PROGRAMMATIC_CHECKER_BYTES = 128_000


def _checker_for_llm(task) -> str | None:
    """Return the complete bespoke checker, or an explicit unavailable marker.

    tasktype_verifier rejects an oversized checker. instruction_quality still needs to
    know that enforcement evidence was unavailable rather than silently reviewing a prefix.
    """
    paths = task.files("tests/check_programmatic.py")
    if not paths:
        return None
    checker = paths[0]
    size = checker.stat().st_size
    if size > _MAX_PROGRAMMATIC_CHECKER_BYTES:
        return (
            f"(unavailable: tests/check_programmatic.py is {size} bytes; full-review "
            f"limit is {_MAX_PROGRAMMATIC_CHECKER_BYTES})"
        )
    try:
        return checker.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as exc:
        return (
            "(unavailable: tests/check_programmatic.py could not be read as complete "
            f"UTF-8 text: {type(exc).__name__})"
        )


def _evaluation_date_utc() -> str:
    """One explicit clock value for every source-policy judge call in this run.

    QCEVAL_EVALUATION_DATE can pin a run to an event timestamp; otherwise CI and local
    runs use the current UTC date. All samples within one invocation receive the same
    resolved value. An explicit malformed value is a configuration error, not something
    a judge should silently guess around.
    """
    raw = os.environ.get("QCEVAL_EVALUATION_DATE", "").strip()
    if not raw:
        return dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            return dt.date.fromisoformat(raw).isoformat()
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timestamp has no UTC offset")
        return parsed.astimezone(dt.timezone.utc).date().isoformat()
    except ValueError as exc:
        raise ValueError(
            "QCEVAL_EVALUATION_DATE must be YYYY-MM-DD or an ISO-8601 timestamp "
            "with a UTC offset"
        ) from exc


# The full instruction-QC rubric (19 SC dimensions) lives in prompts/instruction/default.md.
# Critical here is a conservative blocking core: the rest score and surface as advisory
# (the old standalone instruction-QC was advisory-only). figure_vs_image is excluded
# because we do not attach solution images to the judge.
_INSTRUCTION_DIMS = [
    "prompt_data_alignment", "data_integrity", "data_completeness", "task_type_fit",
    "scientific_framing", "input_visibility", "execution_feasibility",
    "deliverable_specifications", "prompt_grader_alignment", "determinism",
    "has_scientific_work", "no_information_leakage", "internal_consistency",
    "offline_self_containment", "scientific_novelty", "deliverable_completeness",
    "source_accessibility", "science_dominates_compliance", "scope_vs_requirements",
]
_INSTRUCTION_CRITICAL = {
    "task_type_fit", "scientific_framing", "deliverable_specifications",
    "execution_feasibility", "prompt_grader_alignment", "internal_consistency",
    "scope_vs_requirements",
}


@layer(phase="llm", blocking=True)
def instruction_quality(ctx: Context) -> LayerResult:
    """Full instruction QC: the 19-dimension SciCode rubric (data alignment, framing,
    deliverable contract, leakage, determinism, consistency, scope, novelty, ...),
    grounded in instruction.md + complete attached agent-visible text + task.toml + README.md
    + the checker + the rubric.

    Binary PDFs are intentionally not attached to this broad 19-dimension call. Dedicated
    one-paper-per-call layers own their readability and content; this judge owns the prompt,
    mount/path disclosure, output contract, feasibility, and other package-level properties.

    The rubric is here for SC12 (no_information_leakage), whose test was circular without
    it. SC12 exempts "a method the task PRESCRIBES" and says to flag only a mechanism the
    agent is "meant to derive blind" -- but the sole evidence of what the agent was meant
    to derive was the prompt itself, so writing the leak down converted it into a
    prescription and the exemption swallowed the rule. Intent has to be anchored OUTSIDE
    the prompt, and the rubric is where the task declares it: a Source Grounding category
    carrying real weight says the agent is supposed to RETRIEVE that content. The judge
    does not need to read the papers to see the contradiction between a prompt that
    specifies the whole pipeline and a rubric that grades recovering it from a source."""
    prompt = _prompt(ctx, "instruction/default.md")
    if prompt is None:
        return skip("no instruction prompt")
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "task_toml": ctx.task.toml_text,
            "readme": ctx.task.text("README.md"),
            "data_inventory": ctx.task.data_inventory(),
            "agent_visible_files": ctx.task.agent_visible_text_files(),
            "check_programmatic": _checker_for_llm(ctx.task),
            "rubric": ctx.task.rubric,
        },
        dimensions=_INSTRUCTION_DIMS,
        critical=_INSTRUCTION_CRITICAL,
        pass_at=7,
        text_limits={"check_programmatic": _MAX_PROGRAMMATIC_CHECKER_BYTES},
    )


# ---- real-source content for reviewer/novelty judges --------------------- #

# Every paper-reading judge asks a PER-SOURCE question -- does THIS paper say what the
# criterion claims / is THIS paper in policy / does THIS paper carry the method the task
# reproduces. None of them compares one paper against another (which paper is the primary
# anchor is read off the INSTRUCTION, not by ranking the corpus). So no request ever needs
# to carry the corpus, and the attachment budget that forced -- a budget whose invented
# 10 MB per-file cap had been silently dropping the sole anchor paper of two shipped tasks
# -- is gone. One paper per call: our largest anchor (12.4 MB, ~16.5 MB base64) is nowhere
# near the API's 32 MB request limit, so nothing is dropped and nothing is truncated.
def _per_paper_judge(ctx: Context, *, prompt: str, targets: dict, dimensions: list[str],
                     critical: set[str] | frozenset[str], pass_at: int) -> LayerResult:
    """One judge call per shipped PDF, merged. Each check is reported under the paper it
    came from, so a failure names WHICH source is at fault.

    A paper the provider cannot read (oversized, malformed) is a major finding on that
    paper alone -- its criteria are recorded as UNVERIFIED and the remaining papers are
    still reviewed. An environment limit must not block a task, and one bad PDF must not
    leave a nine-paper corpus unchecked.
    """
    pdfs = sorted(ctx.task.files("environment/data/**/*.pdf"),
                  key=lambda p: p.stat().st_size)
    if not pdfs:
        return skip("no source PDFs shipped")
    items: list[CheckResult] = []
    child_errors: list[str] = []
    skipped: list[str] = []
    for p in pdfs:
        doc = {"name": p.name, "media_type": "application/pdf", "data": p.read_bytes()}
        try:
            res = llm_judge(ctx, prompt=prompt,
                            targets={**targets, "paper_under_review": p.name},
                            documents=[doc], dimensions=dimensions,
                            critical=critical, pass_at=pass_at)
        except DocumentRejectedError as exc:
            items.append(CheckResult(
                f"source_readable[{p.name}]", False, severity="major",
                detail=f"could not be read by the judge ({exc}); its criteria are UNVERIFIED",
                fix="shrink or re-export the PDF (the API caps a request at 32 MB, and "
                    "attachments are base64-encoded, so ~24 MB of raw PDF), or verify this "
                    "paper by hand"))
            continue
        if res.verdict == "ERROR":
            child_errors.append(f"{p.name}: {res.error or res.notes or 'judge error'}")
        elif res.verdict == "SKIPPED":
            skipped.append(f"{p.name}: {res.notes or 'judge skipped'}")
        for c in res.checks:
            items.append(CheckResult(name=f"{c.name}[{p.name}]", passed=c.passed,
                                     severity=c.severity, detail=c.detail, fix=c.fix,
                                     findings=c.findings))
    if child_errors or (skipped and items):
        reasons = child_errors + (["incomplete: " + "; ".join(skipped)] if skipped else [])
        return LayerResult(
            verdict="ERROR", checks=items,
            error="one or more per-paper judgments were incomplete: " + "; ".join(reasons),
            notes=f"{len(pdfs)} paper(s), one judge call each",
        )
    if skipped and not items:
        return skip("all per-paper judgments skipped: " + "; ".join(skipped))
    return checks(items, notes=f"{len(pdfs)} paper(s), one judge call each")


_TEXTUAL_SUFFIXES = frozenset({".md", ".txt", ".csv", ".json", ".yaml", ".yml"})


def _fetch_url(url: str, timeout: float = 10.0) -> tuple[str | None, str]:
    """(body, "") on success, (None, note) on ANY failure — never raises, so an
    offline QC run degrades to a note instead of an errored layer."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace"), ""
    except Exception as exc:
        return None, f"fetch failed for {url}: {type(exc).__name__}: {exc}"


def _github_excerpts(t) -> dict[str, str]:
    urls = t.files("environment/data/source_url.md", "environment/data/source_url.txt")
    if not urls:
        return {"github_source": "(no source_url.md/.txt under environment/data)"}
    raw = urls[0].read_text(encoding="utf-8", errors="replace")
    m = re.search(r"github\.com/([\w.-]+)/([\w.-]+)", raw)
    if not m:
        return {"github_source":
                f"(no github.com/<owner>/<repo> URL found in {urls[0].name})"}
    owner, repo = m.group(1), m.group(2).removesuffix(".git")
    out: dict[str, str] = {}
    readme, note = _fetch_url(
        f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/README.md")
    out["github_readme"] = readme if readme is not None else f"(unavailable: {note})"
    listing, note = _fetch_url(f"https://api.github.com/repos/{owner}/{repo}/contents")
    if listing is None:
        out["github_file_listing"] = f"(unavailable: {note})"
    else:
        try:
            entries = json.loads(listing)
            out["github_file_listing"] = "\n".join(
                str(e.get("name", "")) for e in entries if isinstance(e, dict))
        except (json.JSONDecodeError, ValueError, AttributeError):
            out["github_file_listing"] = "(unavailable: repo contents API returned non-list JSON)"
    return out


def _source_text_excerpts(ctx: Context, stype: str) -> dict[str, str]:
    """Real source content for non-paper sources, as extra judge targets.
    github: the repo's live README + root file listing (network failures degrade
    to notes). dataset/expert: the first 4000 chars of each textual file under
    environment/data (max 10 files)."""
    t = ctx.task
    if stype == "github":
        return _github_excerpts(t)
    d = t.data_dir
    if d is None:
        return {}
    files = [p for p in sorted(d.rglob("*"))
             if p.is_file() and p.suffix.lower() in _TEXTUAL_SUFFIXES]
    return {
        f"source_file:{p.relative_to(d)}":
            p.read_text(encoding="utf-8", errors="replace")[:4000]
        for p in files[:10]
    }


# The classifier picks ONE anchor kind, but a task can ship a paper *and* data (11 of our 12
# do). dataset.md/github.md/expert.md say nothing about paper recency, so a paper-anchored task
# that also ships a CSV was classified "dataset" and its paper was never date-checked -- which
# is why a filename regex was standing in for this rule. sourcing/paper_recency.md closes that:
# whatever the anchor kind, every shipped paper is date-checked against the document itself.


def _document_rejected(exc: DocumentRejectedError) -> LayerResult:
    return checks([CheckResult(
        "source_documents_readable", False, severity="major",
        detail=f"provider rejected {exc.name} as unreadable",
        fix="re-download the paper; the shipped PDF must be a valid, parseable document",
    )])


# Deliberately NOT registered with @layer. Source suitability is a reviewer-owned
# decision: several policy values (including repository popularity and recency) are
# preferences, and the automated judge cannot establish much of the required metadata
# from the task bundle. Keep this callable helper and its prompts for an explicit review,
# but do not schedule it in Auto QC or let it emit task findings.
def source_suitability(ctx: Context) -> LayerResult:
    """Reviewer-only source screening for paper/dataset/repo/expert anchors, judged from
    real source content. Shipped PDFs are attached provider-natively; GitHub, dataset, and
    expert sources add excerpts of the actual source.

    This is not an Auto QC layer. The sourcing policy is four factual predicates (paper after
    2025-08-31; dataset from 2020+; repo maintained; synthetic grounded and documented), and
    three of the four turn on facts that are not in anything we hand the judge: the dataset's
    publication year, a competition's close date, and the repo's star count / last release are
    all absent from the shipped task. A judge asked to enforce a bar it cannot see either
    hallucinates a number or hedges -- so it reports what it CAN establish (paper dates, read
    from the attached PDFs) and flags the rest for the reviewer, who can look it up in seconds.
    It no longer REJECTs.

    When invoked by a reviewer, it supports all task types, but the ANCHOR decides which judge
    sees what. A paper-anchored
    task is judged one call per shipped PDF. A dataset/repo/expert task is judged from its own
    source (the repo's live README, the data files' text) -- fanning out over PDFs would do
    nothing for it, because its anchor is not a paper. Papers such a task also ships are
    SUPPORTING references, not the thing it reproduces, so only the recency policy reaches
    them: asking the full paper prompt whether a background citation "introduces the new method
    the task reproduces" fails `novelty` on a paper that was never claimed to be the anchor."""
    stype = None
    if ctx.adapter is not None and hasattr(ctx.adapter, "classify_source_type"):
        try:
            stype = ctx.adapter.classify_source_type(ctx.task)
        except Exception:
            stype = None
    stype = stype or "paper"
    prompt = _prompt(ctx, f"sourcing/{stype}.md", "sourcing/default.md")
    if prompt is None:
        return skip("no sourcing prompt for this project/source type")
    targets = {
        "instruction": ctx.task.instruction,
        "readme": ctx.task.text("README.md"),
        "data_inventory": ctx.task.data_inventory(),
        "evaluation_date": _evaluation_date_utc(),
    }
    dims = ["suitability", "novelty", "in_policy"]
    pdfs = ctx.task.files("environment/data/**/*.pdf")

    if stype == "paper":
        if not pdfs:
            return checks([CheckResult(
                "source_paper_shipped", False, severity="major",
                detail="classified paper-anchored, but no PDF ships under environment/data",
                fix="ship the anchor paper, or correct the source type")])
        # suitability / novelty / in_policy are each a property of ONE paper, and which paper
        # is the primary anchor is read off the instruction rather than by ranking the corpus.
        # So one call per paper: no request carries the corpus, and no budget is needed.
        return _per_paper_judge(ctx, prompt=prompt, targets=targets, dimensions=dims,
                                critical=set(), pass_at=6)

    items: list[CheckResult] = []
    child_results: list[LayerResult] = []
    if pdfs:
        recency = _prompt(ctx, "sourcing/paper_recency.md")
        if recency is not None:
            res = _per_paper_judge(ctx, prompt=recency, targets=targets,
                                   dimensions=["in_policy"], critical=set(), pass_at=7)
            child_results.append(res)
            items.extend(res.checks)

    targets.update(_source_text_excerpts(ctx, stype))
    try:
        src = llm_judge(ctx, prompt=prompt, targets=targets, documents=None,
                        dimensions=dims, critical=set(), pass_at=6)
    except DocumentRejectedError as exc:
        return _document_rejected(exc)
    child_results.append(src)
    items.extend(src.checks)
    errors = [result for result in child_results if result.verdict == "ERROR"]
    skips = [result for result in child_results if result.verdict == "SKIPPED"]
    if errors or (skips and items):
        reasons = [result.error or result.notes or "child judge error" for result in errors]
        reasons.extend(
            "incomplete child: " + (result.notes or "judge skipped") for result in skips
        )
        return LayerResult(
            verdict="ERROR", checks=items,
            error="source judgment incomplete: " + "; ".join(reasons),
            notes=f"{stype} anchor; {len(pdfs)} supporting paper(s) date-checked",
        )
    if skips and not items:
        return skip("all source judgments skipped: "
                    + "; ".join(result.notes or "judge skipped" for result in skips))
    return checks(items, notes=f"{stype} anchor; {len(pdfs)} supporting paper(s) date-checked")


# Full verifier-QC rubric (11 dimensions, A-L with G handled by execution) in
# prompts/verifier/default.md. Critical dimensions (<= pass_at-2 rejects;
# pass_at-1 is borderline -> NEEDS_REVIEW) are A, D, J, K, and L.
_VERIFIER_DIMS = [
    "A_coverage_of_required_outputs", "B_no_duplicate_checks", "C_tolerance_reasonableness",
    "D_critical_checks_load_bearing", "E_calibrated_to_complexity", "F_within_task_scope",
    "H_determinism", "I_discriminating_power", "J_anchored_to_real_schema",
    "K_no_false_negatives", "L_score_normalized",
]
# G_golden_solution_passes dropped — the oracle_bidirectional layer runs the golden
# through the verifier and gates on reward, which is authoritative.
# C_tolerance_reasonableness is deliberately NON-critical: a questionable tolerance
# should surface as NEEDS_REVIEW for a human call, not auto-REJECT (LLM tolerance
# judgments are score-noisy and the oracle already proves the golden passes).
_VERIFIER_CRITICAL = {
    "A_coverage_of_required_outputs",
    # D owns semantic score cliffs and other load-bearing gates. These cannot be decided
    # by static source-pattern rules: the judge must trace the actual score path and show
    # which independent earned credit is erased.
    "D_critical_checks_load_bearing",
    "J_anchored_to_real_schema",
    # K is critical because a check that fails a CORRECT submission does not merely mislabel
    # a task -- it moves a model's reward, and the difficulty gate cannot tell "the model got
    # it wrong" from "the grader is broken". Blind review of all 12 tasks found this in 9 of
    # 9 task graders, and on variant_classification it produced 100% of the observed model
    # failures: every single one was a serialization artifact, not a science error, and the
    # overall ranking came out INVERTED against the programmatic score. A defect that common
    # and that harmful cannot be advisory. (Same argument that made no_output_grading critical
    # for rubrics: crisp, frequent, consequential.)
    "K_no_false_negatives",
    # L is critical for the same reason: check_programmatic.py's emitted score is multiplied
    # straight into the reward (the whole 0.30 programmatic weight since check_structural was
    # retired), so a score that is not normalized to [0, 1] -- a raw pass count, an undivided
    # weighted sum -- scales every eval reward without bound. A crisp, mechanical property
    # read straight off the return value, and catastrophic when wrong. oracle_bidirectional /
    # grader_robustness enforce it at runtime on the golden; this reads the code so the author
    # gets told at authoring time and every code path is covered, not just the golden's.
    "L_score_normalized",
}

@layer(phase="llm", blocking=True)
def tasktype_verifier(ctx: Context) -> LayerResult:
    """Full verifier QC: deterministic-value/API coverage, tolerances, load-bearing
    checks, scope, determinism, discriminating power, schema anchoring, false-negative
    safety, and score normalization. Exact required-file, bounded-size, required-JSON,
    and required-PNG validity belong to deterministic preflight; rubric QC owns only
    substantive deliverable-content coverage. Golden execution is checked separately by
    oracle_bidirectional."""
    # The verifier QCs the numerical grader (coverage, tolerances, discrimination).
    # literature_synthesis is the ONE judge-only type. A missing checker for every other
    # type is itself a critical verifier-contract failure; skipping it made a phase-local
    # QC run falsely green and relied on another layer happening to catch the omission.
    if ctx.task.task_type == "literature_synthesis":
        return skip("literature_synthesis is judge-only by contract")
    checkers = ctx.task.files("tests/check_programmatic.py")
    if not checkers:
        return check(
            "check_programmatic_present", False, critical=True,
            detail=(f"task_type={ctx.task.task_type or 'unknown'} has no "
                    "tests/check_programmatic.py"),
            fix="non-literature tasks must ship tests/check_programmatic.py",
        )
    prompt = _prompt(ctx, "verifier/default.md")
    if prompt is None:
        return check(
            "verifier_prompt_present", False, critical=True,
            detail="projects/scicode/prompts/verifier/default.md is unavailable",
            fix="restore the verifier QC prompt; non-literature verifier QC may not skip",
        )
    # Attach exactly the one bespoke grader this prompt reviews.  tests/ is a closed
    # interface enforced by validate_task.py; reading a broad glob here previously let a
    # retired check_structural.py (or canonical test.sh) influence a blocking verdict even
    # though neither file participated in the programmatic score.
    checker = checkers[0]
    if checker.stat().st_size > _MAX_PROGRAMMATIC_CHECKER_BYTES:
        return check(
            "check_programmatic_fully_visible", False, critical=True,
            detail=(f"tests/check_programmatic.py is {checker.stat().st_size} bytes; "
                    f"the full-review limit is {_MAX_PROGRAMMATIC_CHECKER_BYTES}"),
            fix="keep the self-contained checker at or below 128,000 bytes so QC can review it whole",
        )
    # This raw string is at most 128,000 bytes, hence at most 128,000 decoded
    # characters: _assemble includes it whole and cannot hide a late K/L defect.
    try:
        tests = checker.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as exc:
        return check(
            "check_programmatic_fully_visible", False, critical=True,
            detail=("tests/check_programmatic.py cannot be reviewed as complete UTF-8 "
                    f"text: {type(exc).__name__}"),
            fix="store tests/check_programmatic.py as readable UTF-8 source",
        )
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "task_toml": ctx.task.toml_text,
            "agent_visible_files": ctx.task.agent_visible_text_files(),
            "golden_report": (ctx.task.text("solution/report.md") or "")[:60000] or None,
            "answer_json": ctx.task.text("solution/answer.json"),
            "tests": tests,
            "rubric": ctx.task.rubric,
        },
        dimensions=_VERIFIER_DIMS,
        critical=_VERIFIER_CRITICAL,
        pass_at=7,
        text_limits={"tests": _MAX_PROGRAMMATIC_CHECKER_BYTES},
    )


@layer(phase="llm", blocking=True)
def verifier_source_fidelity(ctx: Context) -> LayerResult:
    """Flow edge source -> check_programmatic.py.

    The ordinary verifier review is intentionally text-only, so a scientific
    convention delegated to a mounted PDF appears in its omission manifest.  The
    rubric/source and instruction/source layers do not cover this edge: neither one
    checks whether the deterministic grader encoded the paper correctly.  Review that
    narrow question here, one provider-native PDF attachment per call, without
    needlessly re-running all eleven generic verifier dimensions for every paper.
    """
    if ctx.task.task_type == "literature_synthesis":
        return skip("literature_synthesis is judge-only by contract")
    if not ctx.task.files("environment/data/**/*.pdf"):
        return skip("no source PDFs shipped")

    # tasktype_verifier owns these checker-contract failures.  Avoid duplicating its
    # finding; this layer runs only when it can compare the complete checker to a paper.
    checkers = ctx.task.files("tests/check_programmatic.py")
    if not checkers:
        return skip("no check_programmatic.py; tasktype_verifier owns the missing checker")
    checker = checkers[0]
    if checker.stat().st_size > _MAX_PROGRAMMATIC_CHECKER_BYTES:
        return skip("check_programmatic.py exceeds the complete-review limit")
    try:
        tests = checker.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError):
        return skip("check_programmatic.py is not complete readable UTF-8")

    # Expected trajectories and other scientific fixtures are often committed as
    # opaque constants.  The checker alone may not reveal which source convention
    # generated them, while the golden implementation does.  Attach the derivation
    # code as evidence, but keep this layer's verdict scoped to checker behavior: a
    # golden-only defect that the checker does not enforce belongs elsewhere.
    support = {
        f"solution/code/{p.name}":
            p.read_text(encoding="utf-8", errors="ignore")[:50000]
        for p in sorted(ctx.task.files("solution/code/*.py"))[:6]
    }

    prompt = _prompt(ctx, "verifier_source/default.md")
    if prompt is None:
        return check(
            "verifier_source_prompt_present", False, critical=True,
            detail="projects/scicode/prompts/verifier_source/default.md is unavailable",
            fix="restore the verifier/source QC prompt; source-backed checker review may not skip",
        )
    return _per_paper_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "task_toml": ctx.task.toml_text,
            "data_inventory": ctx.task.data_inventory(),
            "agent_visible_files": ctx.task.agent_visible_text_files(),
            "solve_py": (ctx.task.text("solution/solve.py") or "")[:60000] or None,
            **support,
            "tests": tests,
        },
        dimensions=["checker_matches_source"],
        critical={"checker_matches_source"},
        pass_at=7,
    )


# Static rubric-quality dimensions in prompts/rubric/default.md. These fold the
# rubric-pipeline's pre-eval stages (destack, validity, graderability, dedup,
# overfit_check) in as detect-and-flag QC checks. Critical dimensions are listed in
# _RUBRIC_QUALITY_CRITICAL below (<= pass_at-2 rejects; pass_at-1 -> NEEDS_REVIEW).
_RUBRIC_QUALITY_DIMS = [
    "atomicity", "golden_passes", "deterministic_gradability",
    "no_redundant_criteria", "no_overfit_criteria", "no_output_grading",
    "required_deliverable_coverage",
    "no_checker_duplication", "source_grounding_requires_the_source",
    "criteria_evidence_attached", "no_dead_deliverables",
]
# weight_calibration dropped — check_rubric (weights 1-5, must vary, >=1 weight >=4)
# and check_task_toml_schema (programmatic/rubric split) enforce weight shape statically.
_RUBRIC_QUALITY_CRITICAL = {
    # One stacked criterion can be repaired in review; pervasive stacking makes rubric
    # rewards uninterpretable. The rubric prompt maps 1-3 defects to score 6 and 4+ to <=5.
    "atomicity",
    "golden_passes",
    "deterministic_gradability",
    "no_output_grading",
    # Deterministic preflight already owns exact file/JSON/size/PNG validity. This dimension
    # instead blocks a scientifically meaningful deliverable whose content reaches neither
    # a substantive rubric criterion nor a programmatic computation: such an artifact can
    # be hollow while the submission retains credit.
    "required_deliverable_coverage",
    # Source Grounding is defined as content the instruction DELIBERATELY WITHHOLDS
    # (reference/rubric-writing.md). A criterion satisfiable from the paper's title,
    # the instruction, or ordinary domain knowledge does not test retrieval at all --
    # it pays the model for knowing the field. Critical because the whole category is
    # then inert while still carrying weight: one shipped task spent 21 of 70 rubric
    # points on grounding criteria a model could satisfy without opening a PDF.
    "source_grounding_requires_the_source",
    # A criterion grading an artifact judge_config.json does not attach is not merely
    # unverifiable — the eval-time judge does not abstain, it asserts the artifact is
    # missing and FAILS that criterion for every submission, the golden included. The
    # recorded reward of every eval cell for the task is then silently wrong. Same
    # class as golden_passes/deterministic_gradability: it corrupts grading, so it
    # blocks.
    "criteria_evidence_attached",
    # And a DEAD deliverable corrupts grading by the same route. llm_judge.py splits
    # the usable context EQUALLY across text_deliverables
    # (_per_deliverable_budget_chars), so every attachment no criterion grades shrinks
    # the share of the ones that matter — truncate the report and the judge fails
    # criteria whose evidence was cut off. Padding is not merely wasteful; it
    # manufactures unwarranted failures, so it blocks too. Two dimensions because they
    # are distinct defects with distinct fixes, not because one is milder.
    "no_dead_deliverables",
}


@layer(phase="llm", blocking=True)
def rubric_quality(ctx: Context) -> LayerResult:
    """Static QC of tests/rubric.json: each criterion atomic, valid against the
    spec and satisfied by the golden, deterministically gradable, non-redundant,
    not overfit to one implementation, and sensibly weighted. Does NOT do the
    data-driven weight calibration that needs eval trajectories."""
    if not ctx.task.rubric:
        return skip("no rubric to QC")
    prompt = _prompt(ctx, "rubric/default.md")
    if prompt is None:
        return skip("no rubric prompt")
    # The deterministic checker sources ground no_checker_duplication: the spec
    # forbids the rubric re-testing what the checkers already gate, but no other
    # judge sees rubric and checkers side by side (no_redundant_criteria is
    # rubric-internal; the verifier's B is checker-internal). llm_judge.py is
    # canonical engine code, not a task-authored checker, so it is not attached.
    checkers = {
        name.removesuffix(".py"): (ctx.task.text(f"tests/{name}") or "") or None
        for name in ("check_programmatic.py",)
    }
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "task_toml": ctx.task.toml_text,
            "rubric": ctx.task.rubric,
            "golden_report": (ctx.task.text("solution/report.md") or "")[:60000] or None,
            "answer_json": ctx.task.text("solution/answer.json"),
            # hypothesis_validation's type-defining artifact: without it, criteria
            # about the pre-registered design were judged blind and a judge once
            # REJECTed claiming "no golden design document is provided" while
            # design.md sat unattached in solution/. None renders as "(absent)".
            "golden_design": ctx.task.text("solution/design.md"),
            # Self-containedness fixes the STANDARD (the criterion carries what passing
            # looks like, so the judge needs no paper) but not the EVIDENCE: the
            # eval-time judge sees exactly the deliverables judge_config.json attaches
            # and nothing else the agent wrote. Nothing else reads this file.
            "judge_config": ctx.task.json("tests/judge_config.json"),
            **checkers,
        },
        dimensions=_RUBRIC_QUALITY_DIMS,
        critical=_RUBRIC_QUALITY_CRITICAL,
        pass_at=7,
    )


_FIDELITY_DIMS = ["criteria_faithful_to_source", "source_locations_resolve"]
_FIDELITY_CRITICAL = {"criteria_faithful_to_source"}


@layer(phase="llm", blocking=True)
def rubric_source_fidelity(ctx: Context) -> LayerResult:
    """A Source Grounding criterion embeds the content the report must recover, so the
    grading judge decides report-vs-criterion and never opens the paper. That is the right
    split -- typing a fact the instruction withheld IS the proof of retrieval, and shipping
    the corpus to the judge on every eval run would be enormous. But it leaves the
    criterion's OWN claim unchecked, and the criterion is now ground truth.

    Nothing verified that the embedded claim is what the source actually says. If a
    criterion asserts a coefficient the paper does not have, the submission that read the
    paper FAILS and the one that guessed passes -- correct science punished by an
    authoring error, the K defect, moved into the rubric. It is not hypothetical:
    variant_classification shipped a weight-3 criterion asserting a significant window that
    the task's own data does not support (raw p = 0.1188), and docked a frontier model for
    correctly declining to claim it.

    So the criterion-vs-source half runs HERE, once, at QC time, with the corpus attached
    provider-natively -- not per eval. This is the reviewer check in
    reference/rubric-writing.md ("the reviewer grades criterion-vs-source"), automated."""
    if not ctx.task.rubric:
        return skip("no rubric to QC")
    rubrics = (ctx.task.rubric or {}).get("rubrics")
    if not isinstance(rubrics, list):
        return skip("rubric has no 'rubrics' array")
    grounding = [r for r in rubrics
                 if isinstance(r, dict) and r.get("category") == "Source Grounding"]
    if not grounding:
        return skip("no Source Grounding criteria to verify")

    if not ctx.task.files("environment/data/**/*.pdf"):
        # No corpus means nothing to check the criteria against. Do not pass by default,
        # and do not merely SKIP: a Source Grounding criterion whose source was never
        # shipped is unverifiable BY CONSTRUCTION, and a skipped layer moves no verdict --
        # it would be exactly the silence this check exists to break.
        return checks([CheckResult(
            "source_shipped_for_grounding", False, severity="major",
            detail=f"{len(grounding)} Source Grounding criterion(s), but no PDF ships under "
                   "environment/data; their claims cannot be checked against any source",
            fix="ship the source the criteria cite, or re-categorize them")])

    prompt = _prompt(ctx, "rubric_fidelity/default.md")
    if prompt is None:
        return skip("no rubric_fidelity prompt")

    # One call per paper, via the shared primitive. Fidelity is a per-source question --
    # "does THIS paper say what the criterion claims it says" -- so no request carries the
    # corpus, each verdict is reported under the paper it came from, and an unreadable PDF
    # costs that paper's criteria rather than the whole review. This layer hand-rolled that
    # loop once; the copy is how the two paths drift.
    return _per_paper_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "grounding_criteria": grounding,
        },
        dimensions=_FIDELITY_DIMS,
        critical=_FIDELITY_CRITICAL,
        pass_at=7,
    )


# task_type_consistency was removed: task.toml (and its task_type label) is
# generator-owned, so we trust the generated label for routing rather than QC it per task.


# Only task types whose goal IS to reproduce a paper's central method. Excluded:
# literature_synthesis (cross-paper synthesis; hidden-anchor designs don't name the
# method), error_diagnosis (the novelty is the bug, not the paper's headline result),
# result_interpretation (interprets precomputed results, doesn't reproduce the method).


@layer(phase="llm", blocking=True,
       task_types={"code_generation", "end_to_end", "hypothesis_validation",
                   "tool_orchestration"})
def instruction_captures_novelty(ctx: Context) -> LayerResult:
    """The instruction's central task must be the paper's NOVEL contribution, not a
    sub-problem or a standard technique the paper merely uses. Judged against the
    attached source papers themselves (README.md is secondary context). Restricted to
    task types where reproducing the paper's method is the goal."""
    t = ctx.task
    # Novelty only applies to paper/repo-sourced tasks. Expert-designed synthetic
    # benchmarks (dataset/expert sources) have no source paper whose "central novelty"
    # to reproduce, so the concept does not apply and we skip rather than false-REJECT.
    stype = None
    if ctx.adapter is not None and hasattr(ctx.adapter, "classify_source_type"):
        try:
            stype = ctx.adapter.classify_source_type(t)
        except Exception:
            stype = None
    if stype in ("dataset", "expert"):
        return skip(f"source type {stype!r} has no source paper; novelty not applicable")
    readme = t.text("README.md")
    if not readme:
        return skip("no provenance (README.md) to judge novelty against")
    prompt = _prompt(ctx, "novelty.md")
    if prompt is None:
        return skip("no novelty prompt")
    targets = {
        "instruction": t.instruction,
        "readme": readme[:12000],
        "papers": t.data_inventory(),
    }
    # "Is the instruction targeting THIS paper's central contribution" is a per-paper
    # question too, and this layer is scoped to the single-anchor types anyway.
    return _per_paper_judge(
        ctx, prompt=prompt, targets=targets,
        dimensions=["targets_central_novelty", "not_peripheral_subproblem",
                    "novelty_grounded_in_source"],
        critical={"targets_central_novelty"}, pass_at=7)

_GOLDEN_REPORT_DIMS = ["report_matches_the_numbers", "report_claims_hold_in_the_data",
                       "report_describes_the_method_that_ran",
                       "instruction_claims_hold_in_the_data"]
_GOLDEN_REPORT_CRITICAL = set(_GOLDEN_REPORT_DIMS)


@layer(phase="llm", blocking=True)
def golden_report_consistency(ctx: Context) -> LayerResult:
    """Flow edges solve.py -> report.md and answer.json -> report.md: the golden's prose
    agrees with the code that ran and the numbers it produced.

    Every automated grade descends from solve.py -- committed answer.json, checker
    constants, rubric numbers -- and method_alignment guards the edge INTO solve.py
    (instruction -> solve.py). But report.md is the one golden artifact that does NOT
    descend from solve.py. It is hand-written, and nothing reads it against either the
    code or the numbers.

    Both edges matter, and they fail differently. answer.json settles what the numbers
    ARE, so it catches a false claim ABOUT them. Only the code settles what was DONE to
    get them, so it catches a report that states every value correctly and still
    misdescribes the procedure ("standardized on the training split", "ties broken
    lexicographically").

    That matters because the rubric is authored FROM the report, and rubric_quality's
    golden_passes then validates the rubric AGAINST the report. Both sides of that check
    share the same unverified prose, so a false claim is not caught, it is RATIFIED --
    and every model that declines to repeat it is marked down for correct science.

    robust_adaptive_time_series_anomaly_detection shipped exactly this. The report calls
    the oracle "the per-series upper bound"; the golden's own answer.json has
    weighted_top2 at 0.923835 on test_id against the oracle's 0.916871. The oracle bounds
    single-detector selection, not a two-detector combination, so it is not an upper bound
    at all -- but the claim became a weight-5 criterion, and a model that noticed the
    exceedance would fail it.

    Runs for ALL task types: any task that ships a report can assert something its numbers
    do not support."""
    report = ctx.task.text("solution/report.md")
    if report is None:
        return skip("no solution/report.md")
    answer = ctx.task.text("solution/answer.json")
    if answer is None:
        return skip("no solution/answer.json to check the report against")
    prompt = _prompt(ctx, "golden_report/default.md")
    if prompt is None:
        return skip("no golden_report prompt")

    # The report cites the intermediates as often as answer.json, and a claim about a
    # table the judge cannot see is unfalsifiable -- it would have to guess.
    intermediates = {
        f"intermediate:{p.name}": p.read_text(encoding="utf-8", errors="ignore")[:20000]
        for p in sorted(ctx.task.files("solution/intermediate/*"))[:8]
        if p.suffix.lower() in (".csv", ".json", ".txt", ".md")
    }
    # answer.json settles what the numbers ARE; only the code settles what was DONE to get
    # them. A report can state every value correctly and still misdescribe the procedure --
    # "standardized on the training split", "ties broken lexicographically" -- and that
    # claim becomes a rubric criterion just the same. solve.py usually delegates the
    # science to solution/code/, so attach both, as method_alignment does.
    support = {
        f"solution/code/{p.name}": p.read_text(encoding="utf-8", errors="ignore")[:50000]
        for p in sorted(ctx.task.files("solution/code/*.py"))[:6]
    }
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "golden_report": report[:60000],
            "answer_json": answer,
            "solve_py": (ctx.task.text("solution/solve.py") or "")[:60000] or None,
            **support,
            **intermediates,
        },
        dimensions=_GOLDEN_REPORT_DIMS,
        critical=_GOLDEN_REPORT_CRITICAL,
        pass_at=7,
    )


@layer(phase="llm", blocking=True)
def instruction_vs_source(ctx: Context) -> LayerResult:
    """Flow edge source -> instruction.md: the prompt does not contradict the paper the
    task ships.

    This is an INTERNAL consistency check, not a science one. Both artifacts are in the
    repo, and the question is only whether they disagree -- no judgement about whether the
    paper is right. A prompt that misstates its own mounted source is broken in the worst
    way, because the agent is TOLD the false thing: it either repeats it and is rewarded,
    or reports what the paper actually says and is marked down for being right. The rubric
    is authored from the same belief, so the error is graded in both directions.

    robust_adaptive_time_series_anomaly_detection tells the agent the per-series oracle is
    "the upper bound". The paper defines it as the best SINGLE detector per series -- a
    bound on single-detector selection, not on a two-detector combination -- and the
    task's own answer.json duly has weighted_top2 beating it on test_id. No other layer
    reads the prompt next to the paper: method_alignment reads it next to solve.py (which
    implements the definition correctly, so it passes), and rubric_source_fidelity reads
    the RUBRIC next to the paper."""
    prompt = _prompt(ctx, "instruction_source/default.md")
    if prompt is None:
        return skip("no instruction_source prompt")
    return _per_paper_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "readme": (ctx.task.text("README.md") or "")[:12000] or None,
        },
        dimensions=["prompt_does_not_contradict_the_source"],
        critical={"prompt_does_not_contradict_the_source"},
        pass_at=7,
    )


@layer(phase="llm", blocking=False)
def fixture_reproduces_the_source(ctx: Context) -> LayerResult:
    """ADVISORY. Does the task's own data actually exhibit the phenomenon its source
    describes?

    Deliberately non-blocking. Whether a fixture reproduces a paper's finding is a
    scientific judgement, and scientific accuracy is the reviewer's to rule on -- an LLM
    should surface it, not reject on it. But a reviewer cannot see it without doing the
    arithmetic themselves, so it is worth surfacing.

    The failure it exists to raise: robust_adaptive_time_series_anomaly_detection mounts a
    paper whose contribution its own README states as "probability-weighted top-k
    combination trades a small in-distribution cost for robustness". Its golden has
    weighted_top2 at 0.923835 vs selected_top1 at 0.916871 on test_id and 0.863133 vs
    0.815735 on test_ood -- better on BOTH splits. There is no trade-off in the fixture:
    the synthetic data does not show the effect the task was built to reproduce. Every
    other check passes, because every other check compares the task to itself."""
    prompt = _prompt(ctx, "fixture_source/default.md")
    if prompt is None:
        return skip("no fixture_source prompt")
    answer = ctx.task.text("solution/answer.json")
    if answer is None:
        return skip("no solution/answer.json to compare against the source")
    return _per_paper_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "readme": (ctx.task.text("README.md") or "")[:12000] or None,
            "answer_json": answer,
            "golden_report": (ctx.task.text("solution/report.md") or "")[:40000] or None,
        },
        dimensions=["fixture_exhibits_the_source_phenomenon"],
        critical=set(),
        pass_at=6,
    )


_METHOD_DIMS = ["prescribed_method_implemented", "no_contradicted_prohibitions",
                "offline_only"]
# offline_only is deliberately NON-critical. The hard gate is `determinism`, which runs
# solve.py under `docker run --network none` — the kernel refuses the syscall, so a real
# network dependency cannot pass. This dimension exists for the ONE case that gate is
# blind to: a fetch wrapped in try/except with a silent fallback degrades IDENTICALLY on
# both offline runs, so `deterministic` (fresh-vs-fresh) sees a==b and passes. Only a
# reader of the source can see the fallback. Advisory, because an LLM reading imports
# cannot be trusted to REJECT a correct task on its own.


@layer(phase="llm", blocking=True)
def method_alignment(ctx: Context) -> LayerResult:
    """Flow edge prompt -> solve.py: the golden implements the computation the
    instruction prescribes. Every automated grade descends from solve.py (committed
    answer.json, checker constants, rubric numbers), so a prompt that misdescribes the
    method is invisible to every other check -- the golden passes its own verifier while
    an agent following the prompt literally computes different numbers. No other judge
    reads solve.py next to the instruction: tasktype_verifier attaches the tests,
    rubric_quality the rubric. Found by hand on fast_monte_carlo (prompt: average raw
    count matrices "no row normalization"; solve.py: row-normalized; golden bound 77.54
    vs the literal reading's ~162094)."""
    solve = ctx.task.text("solution/solve.py")
    if solve is None:
        return skip("no solution/solve.py")
    prompt = _prompt(ctx, "method_alignment.md")
    if prompt is None:
        return skip("no method-alignment prompt")
    # solve.py often delegates the science to modules under solution/code/.
    support = {f"solution/code/{p.name}": p.read_text(encoding="utf-8", errors="ignore")[:50000]
               for p in sorted(ctx.task.files("solution/code/*.py"))[:6]}
    # The judge must verify claims against the shipped inputs, not hypothesize about
    # them: a cached constant is only a defect if the data actually varies. Inventory
    # plus the head of each data file makes that answerable.
    data_heads = {}
    d = ctx.task.data_dir
    if d is not None:
        for f in sorted(d.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".csv", ".json", ".md", ".txt"):
                data_heads[f"data_head:{f.relative_to(d)}"] = \
                    f.read_text(encoding="utf-8", errors="replace")[:2000]
                if len(data_heads) >= 10:
                    break
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "data_inventory": ctx.task.data_inventory(),
            "solve_py": solve[:60000],
            **support,
            **data_heads,
        },
        dimensions=_METHOD_DIMS,
        critical={"prescribed_method_implemented"},
        pass_at=7,
    )
