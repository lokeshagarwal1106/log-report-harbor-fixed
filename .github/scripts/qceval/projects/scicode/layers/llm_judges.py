"""Pre-Harbor LLM-judge layers: human-input quality.

Each is a thin llm_judge() call; per-task-type variation is just a prompt path.
Also hosts skill_validator, a static layer that runs the vendored authoring
validator and renders its checks in the QC report.
"""
from __future__ import annotations

import json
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
    "scientific_framing", "deliverable_specifications", "execution_feasibility",
    "internal_consistency", "scope_vs_requirements",
}


@layer(phase="llm", blocking=True)
def instruction_quality(ctx: Context) -> LayerResult:
    """Full instruction QC: the 19-dimension SciCode rubric (data alignment, framing,
    deliverable contract, leakage, determinism, consistency, scope, novelty, ...),
    grounded in instruction.md + task.toml + README.md + the data inventory."""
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
        },
        dimensions=_INSTRUCTION_DIMS,
        critical=_INSTRUCTION_CRITICAL,
        pass_at=7,
    )


# ---- real-source content for the sourcing/novelty judges ------------------ #

def _source_documents(ctx: Context, max_docs: int = 3,
                      max_bytes: int = 10_000_000) -> tuple[list[dict], str]:
    """environment/data PDFs as provider-native document attachments, largest
    first. Returns (documents, notes): up to max_docs PDFs each <= max_bytes;
    files skipped by either cap are listed in notes so the judge (and report)
    know coverage was partial."""
    pdfs = sorted(ctx.task.files("environment/data/*.pdf"),
                  key=lambda p: p.stat().st_size, reverse=True)
    docs: list[dict] = []
    skipped: list[str] = []
    for p in pdfs:
        size = p.stat().st_size
        if size > max_bytes:
            skipped.append(f"{p.name} ({size} B > {max_bytes} B per-file cap)")
            continue
        if len(docs) >= max_docs:
            skipped.append(f"{p.name} (over the {max_docs}-document cap)")
            continue
        docs.append({"name": p.name, "media_type": "application/pdf",
                     "data": p.read_bytes()})
    notes = ("not attached (caps): " + "; ".join(skipped)) if skipped else ""
    return docs, notes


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


def _document_rejected(exc: DocumentRejectedError) -> LayerResult:
    return checks([CheckResult(
        "source_documents_readable", False, severity="critical",
        detail=f"provider rejected {exc.name} as unreadable",
        fix="re-download the paper; the shipped PDF must be a valid, parseable document",
    )])


@layer(phase="llm", blocking=True,
       task_types={"code_generation", "end_to_end", "hypothesis_validation",
                   "tool_orchestration"})
def source_suitability(ctx: Context) -> LayerResult:
    """The source (paper/dataset/repo/expert) is suitable and in policy, judged
    from the REAL source content: paper-sourced tasks attach the shipped PDFs
    provider-natively; github/dataset/expert add text excerpts of the actual
    source. Scoped to
    the method-reproduction types: its single-paper suitability/novelty dimensions
    do not fit literature_synthesis (multi-paper), error_diagnosis, or
    result_interpretation, whose sourcing is covered by their own static layers."""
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
    }
    documents = None
    if stype == "paper":
        docs, notes = _source_documents(ctx)
        documents = docs or None
        if notes:
            targets["skipped_documents"] = notes
    else:
        targets.update(_source_text_excerpts(ctx, stype))
    try:
        return llm_judge(
            ctx,
            prompt=prompt,
            targets=targets,
            documents=documents,
            dimensions=["suitability", "novelty", "in_policy"],
            critical={"in_policy"},
            pass_at=6,
        )
    except DocumentRejectedError as exc:
        return _document_rejected(exc)


# Full verifier-QC rubric (10 dimensions A-J) in prompts/verifier/default.md. Critical
# dimensions (<= pass_at-2 rejects; pass_at-1 is borderline -> NEEDS_REVIEW) are A, J.
_VERIFIER_DIMS = [
    "A_coverage_of_required_outputs", "B_no_duplicate_checks", "C_tolerance_reasonableness",
    "D_critical_checks_load_bearing", "E_calibrated_to_complexity", "F_within_task_scope",
    "H_determinism", "I_discriminating_power", "J_anchored_to_real_schema",
]
# G_golden_solution_passes dropped — the oracle_bidirectional layer runs the golden
# through the verifier and gates on reward, which is authoritative.
# C_tolerance_reasonableness is deliberately NON-critical: a questionable tolerance
# should surface as NEEDS_REVIEW for a human call, not auto-REJECT (LLM tolerance
# judgments are score-noisy and the oracle already proves the golden passes).
_VERIFIER_CRITICAL = {
    "A_coverage_of_required_outputs",
    "J_anchored_to_real_schema",
}


@layer(phase="llm", blocking=True)
def tasktype_verifier(ctx: Context) -> LayerResult:
    """Full verifier QC: the 10-dimension rubric (coverage, tolerances, load-bearing
    critical checks, scope, golden-passes, determinism, discriminating power, schema
    anchoring), grounded in the tests + rubric + instruction + golden material (the
    golden writeup and answer.json ground the golden-passes dimension)."""
    prompt = _prompt(ctx, "verifier/default.md")
    if prompt is None:
        return skip("no verifier prompt")
    # The verifier judges the task-authored checkers (coverage, tolerances,
    # discrimination), so it needs them whole (real check_programmatic.py is
    # 25-45 KB); the old 8 KB cut left it judging a fragment. Skip llm_judge.py:
    # it is the canonical byte-identical judge, not something this layer assesses.
    tests = {p.name: p.read_text(encoding="utf-8", errors="ignore")[:50000]
             for p in ctx.task.files("tests/*.py", "tests/*.sh")
             if p.name != "llm_judge.py"}
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "task_toml": ctx.task.toml_text,
            "golden_report": (ctx.task.text("solution/report.md") or "")[:60000] or None,
            "answer_json": ctx.task.text("solution/answer.json"),
            "tests": tests,
            "rubric": ctx.task.rubric,
        },
        dimensions=_VERIFIER_DIMS,
        critical=_VERIFIER_CRITICAL,
        pass_at=7,
    )


# Static rubric-quality dimensions in prompts/rubric/default.md. These fold the
# rubric-pipeline's pre-eval stages (destack, validity, graderability, dedup,
# overfit_check) in as detect-and-flag QC checks. Critical (<= pass_at-2 rejects;
# pass_at-1 -> NEEDS_REVIEW): golden_passes, deterministic_gradability.
_RUBRIC_QUALITY_DIMS = [
    "atomicity", "golden_passes", "deterministic_gradability",
    "no_redundant_criteria", "no_overfit_criteria",
]
# weight_calibration dropped — check_rubric (weights 1-5, must vary, >=1 weight >=4)
# and check_task_toml_schema (programmatic/rubric split) enforce weight shape statically.
_RUBRIC_QUALITY_CRITICAL = {"golden_passes", "deterministic_gradability"}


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
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "rubric": ctx.task.rubric,
            "golden_report": (ctx.task.text("solution/report.md") or "")[:60000] or None,
            "answer_json": ctx.task.text("solution/answer.json"),
        },
        dimensions=_RUBRIC_QUALITY_DIMS,
        critical=_RUBRIC_QUALITY_CRITICAL,
        pass_at=7,
    )


@layer(phase="llm", blocking=True)
def solution_trajectory_match(ctx: Context) -> LayerResult:
    """If a reference trajectory exists, it describes the same problem as the instruction."""
    traj = ctx.task.text("golden/trajectory.json") or ctx.task.text("golden_trajectory.json")
    if not traj:  # missing OR present-but-empty: nothing to compare against
        return skip("no reference trajectory")
    prompt = _prompt(ctx, "solution/trajectory_match.md")
    if prompt is None:
        return skip("no trajectory_match prompt")
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={"instruction": ctx.task.instruction, "trajectory": traj[:12000]},
        dimensions=["same_problem"],
        critical={"same_problem"},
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
    docs, notes = _source_documents(ctx)
    if notes:
        targets["skipped_documents"] = notes
    try:
        return llm_judge(
            ctx,
            prompt=prompt,
            targets=targets,
            documents=docs or None,
            dimensions=["targets_central_novelty", "not_peripheral_subproblem",
                        "novelty_grounded_in_source"],
            critical={"targets_central_novelty"},
            pass_at=7,
        )
    except DocumentRejectedError as exc:
        return _document_rejected(exc)
