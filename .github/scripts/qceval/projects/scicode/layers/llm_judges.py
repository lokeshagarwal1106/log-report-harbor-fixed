"""Pre-Harbor LLM-judge layers: human-input quality.

Each is a thin llm_judge() call; per-task-type variation is just a prompt path.
"""
from __future__ import annotations

from qceval.context import Context
from qceval.helpers import llm_judge
from qceval.registry import layer
from qceval.result import LayerResult, skip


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


@layer(phase="llm", blocking=True,
       task_types={"code_generation", "end_to_end", "hypothesis_validation",
                   "tool_orchestration"})
def source_suitability(ctx: Context) -> LayerResult:
    """The source (paper/dataset/repo/expert) is suitable and in policy. Scoped to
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
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "readme": ctx.task.text("README.md"),
            "data_inventory": ctx.task.data_inventory(),
        },
        dimensions=["suitability", "novelty", "in_policy"],
        critical={"in_policy"},
        pass_at=6,
    )


# Full verifier-QC rubric (10 dimensions A-J) in prompts/verifier/default.md. Critical
# dimensions (a score below pass_at=7 rejects) are A, C, G, J per the rubric.
_VERIFIER_DIMS = [
    "A_coverage_of_required_outputs", "B_no_duplicate_checks", "C_tolerance_reasonableness",
    "D_critical_checks_load_bearing", "E_calibrated_to_complexity", "F_within_task_scope",
    "G_golden_solution_passes", "H_determinism", "I_discriminating_power",
    "J_anchored_to_real_schema",
]
_VERIFIER_CRITICAL = {
    "A_coverage_of_required_outputs", "C_tolerance_reasonableness",
    "G_golden_solution_passes", "J_anchored_to_real_schema",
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
# overfit_check) in as detect-and-flag QC checks. Critical (below pass_at=7
# rejects): valid_and_golden_passes, deterministic_gradability.
_RUBRIC_QUALITY_DIMS = [
    "atomicity", "valid_and_golden_passes", "deterministic_gradability",
    "no_redundant_criteria", "no_overfit_criteria", "weight_calibration",
]
_RUBRIC_QUALITY_CRITICAL = {"valid_and_golden_passes", "deterministic_gradability"}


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
    reviewer-only provenance (README.md). Restricted to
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
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": t.instruction,
            "readme": readme[:12000],
            "papers": t.data_inventory(),
        },
        dimensions=["targets_central_novelty", "not_peripheral_subproblem",
                    "novelty_grounded_in_source"],
        critical={"targets_central_novelty"},
        pass_at=7,
    )
