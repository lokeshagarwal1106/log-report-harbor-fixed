"""Discover layers, filter, run by phase, collect results."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .context import Context
from .registry import LayerDef, registered
from .result import LayerResult

# Order phases run in. Cheap/static first; post consumes the run grid; corpus last.
PHASE_ORDER = ["static", "llm", "docker", "harness", "post", "corpus"]
PRE_PHASES = ["static", "llm", "docker", "harness"]
# docker/harness stay serial: they share the built-image cache and hammer one daemon.
PARALLEL_PHASES = {"static", "llm", "post", "corpus"}
MAX_WORKERS = 8


def _applicable(ld: LayerDef, ctx: Context, *, only_stage: str | None) -> tuple[bool, str]:
    if only_stage and ld.stage != only_stage:
        return False, "wrong stage"
    if ld.stage == "pre" and ctx.task is None:
        return False, "no task bundle"
    if ld.stage == "post" and ctx.runs is None:
        return False, "no run grid"
    if ld.stage == "corpus" and not ctx.corpus:
        return False, "no corpus"
    if ld.task_types and ctx.task is not None:
        tt = ctx.task.task_type
        if tt not in ld.task_types:
            return False, f"not applicable to task_type={tt or 'unknown'}"
    missing = ld.requires - ctx.capabilities()
    if missing:
        return False, f"missing capability: {', '.join(sorted(missing))}"
    return True, ""


def run(
    ctx: Context,
    *,
    stage: str | None = None,
    only: list[str] | None = None,
    enabled: set[str] | None = None,
    only_phases: set[str] | None = None,
) -> list[LayerResult]:
    """Run the layers currently in the registry. The caller composes the layer set
    first via registry.discover(...). stage limits to a single stage; only_phases
    limits to specific phases (static/llm/docker/harness/post/corpus); only restricts
    to named layers; enabled is a project's allow-list (None means all). These compose,
    so a CI job can run, e.g., just the docker phase of the pre stage."""
    results: list[LayerResult] = []
    defs = registered()

    phases = PHASE_ORDER if stage is None else (
        PRE_PHASES if stage == "pre" else [stage]
    )
    if only_phases:
        phases = [p for p in phases if p in only_phases]
    for phase in phases:
        runnable: list[LayerDef] = []
        for ld in defs:
            if ld.phase != phase:
                continue
            if only and ld.name not in only:
                continue
            if enabled is not None and ld.name not in enabled:
                results.append(LayerResult(
                    layer_name=ld.name, stage=ld.stage, phase=ld.phase,
                    verdict="SKIPPED", notes="disabled in project config"))
                continue
            ok, reason = _applicable(ld, ctx, only_stage=stage)
            if not ok:
                results.append(LayerResult(
                    layer_name=ld.name, stage=ld.stage, phase=ld.phase,
                    verdict="SKIPPED", notes=reason))
                continue
            runnable.append(ld)

        if not runnable:
            continue
        if phase in PARALLEL_PHASES and len(runnable) > 1:
            workers = min(MAX_WORKERS, len(runnable))
            with ThreadPoolExecutor(max_workers=workers) as ex:
                results.extend(ex.map(lambda ld: _run_one(ld, ctx), runnable))
        else:
            results.extend(_run_one(ld, ctx) for ld in runnable)
    return results


def _run_one(ld: LayerDef, ctx: Context) -> LayerResult:
    try:
        res = ld.fn(ctx)
        if not isinstance(res, LayerResult):
            raise TypeError(
                f"layer returned {type(res).__name__}, expected LayerResult"
            )
        res.layer_name = ld.name
        res.stage = ld.stage
        res.phase = ld.phase
        return res
    except Exception as exc:  # a layer must never crash the run
        return LayerResult(
            layer_name=ld.name, stage=ld.stage, phase=ld.phase,
            verdict="ERROR", error=f"{type(exc).__name__}: {exc}",
        )
