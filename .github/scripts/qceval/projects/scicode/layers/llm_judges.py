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


@layer(phase="llm", blocking=True)
def instruction_quality(ctx: Context) -> LayerResult:
    """Instruction is clear, self-contained, sound, and matches the data. We do not
    judge it against task.toml (generator-owned); type-appropriateness is covered by
    the deterministic per-type layers in tasktype.py."""
    tt = ctx.task.task_type or "default"
    prompt = _prompt(ctx, f"instruction/{tt}.md", "instruction/default.md")
    if prompt is None:
        return skip("no instruction prompt for this project/type")
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "data_inventory": ctx.task.data_inventory(),
        },
        dimensions=["clarity", "self_containment", "scientific_soundness",
                    "data_consistency"],
        critical={"scientific_soundness", "data_consistency"},
        pass_at=7,
    )


@layer(phase="llm", blocking=True)
def source_suitability(ctx: Context) -> LayerResult:
    """The source (paper/dataset/repo/expert) is suitable and in policy."""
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
            "browsing_sources": ctx.task.text("browsing_sources.md"),
            "data_inventory": ctx.task.data_inventory(),
        },
        dimensions=["suitability", "novelty", "in_policy"],
        critical={"in_policy"},
        pass_at=6,
    )


@layer(phase="llm", blocking=True)
def tasktype_verifier(ctx: Context) -> LayerResult:
    """The verifier respects the task type's policy (e.g. lit-synth prog ≤ cap;
    error-diag executes the patch + has a hidden case). Prompt is per task type."""
    tt = ctx.task.task_type or "default"
    prompt = _prompt(ctx, f"verifier/{tt}.md", "verifier/default.md")
    if prompt is None:
        return skip("no verifier prompt for this project/type")
    tests = {p.name: p.read_text(encoding="utf-8", errors="ignore")[:8000]
             for p in ctx.task.files("tests/*.py", "tests/*.sh")}
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": ctx.task.instruction,
            "tests": tests,
            "rubric": ctx.task.rubric,
        },
        dimensions=["coverage", "no_overfit", "type_policy_respected", "discriminating"],
        critical={"type_policy_respected"},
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
    reviewer-only provenance (browsing_sources.md + golden_solution.md). Restricted to
    task types where reproducing the paper's method is the goal."""
    t = ctx.task
    bs = t.text("browsing_sources.md")
    gs = t.text("golden_solution.md")
    if not (bs or gs):
        return skip("no provenance (browsing_sources/golden_solution) to judge novelty against")
    prompt = _prompt(ctx, "novelty.md")
    if prompt is None:
        return skip("no novelty prompt")
    return llm_judge(
        ctx,
        prompt=prompt,
        targets={
            "instruction": t.instruction,
            "browsing_sources": bs,
            "golden_solution": (gs or "")[:12000],
            "papers": t.data_inventory(),
        },
        dimensions=["targets_central_novelty", "not_peripheral_subproblem",
                    "novelty_grounded_in_source"],
        critical={"targets_central_novelty"},
        pass_at=7,
    )
