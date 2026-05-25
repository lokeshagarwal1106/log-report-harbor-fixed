from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from typing import Any

from .inputs import TaskInputs
from .layers import LAYERS, Applicability, Applies, Layer, LayerResult, LlmJudgeLayer

@dataclass(frozen=True)
class PlannedLayer:
    layer_name: str
    stage: str
    execution_phase: int
    applicability: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

def plan(inputs: TaskInputs) -> list[PlannedLayer]:
    """Manifest of layers that will surface in the sticky comment. HIDDEN layers omitted."""
    out: list[PlannedLayer] = []
    for cls in LAYERS:
        layer = cls()
        applies = layer.applicability(inputs)
        if applies.state == Applicability.HIDDEN:
            continue
        out.append(PlannedLayer(
            layer_name=layer.layer_name,
            stage=layer.stage,
            execution_phase=layer.execution_phase,
            applicability=applies.state.value,
            reason=applies.reason,
        ))
    return out

def _placeholder(layer: Layer, applies: Applies, task_dir: str) -> LayerResult:
    return LayerResult(
        task_dir=task_dir,
        layer_name=layer.layer_name,
        stage=layer.stage,
        execution_phase=layer.execution_phase,
        applicability=applies.state,
        applicability_reason=applies.reason,
        verdict="SKIPPED",
        notes=applies.reason,
    )

async def run_async(
    inputs: TaskInputs,
    *,
    force_layers: list[str] | None = None,
    phases: set[int] | None = None,
) -> list[LayerResult]:
    """Programmatic layers run sync; LLM layers fan out via asyncio.gather."""
    task_dir = str(inputs.task_dir)
    results: list[LayerResult | None] = [None] * len(LAYERS)
    llm_jobs: list[tuple[int, LlmJudgeLayer, Applies]] = []

    for idx, cls in enumerate(LAYERS):
        layer = cls()
        if force_layers and layer.layer_name not in force_layers:
            continue
        if phases is not None and layer.execution_phase not in phases:
            continue
        applies = layer.applicability(inputs)
        if applies.state == Applicability.HIDDEN:
            continue
        if applies.state != Applicability.DISPATCHES:
            results[idx] = _placeholder(layer, applies, task_dir)
            continue
        if isinstance(layer, LlmJudgeLayer):
            llm_jobs.append((idx, layer, applies))
        else:
            result = layer.run(inputs)
            result.applicability = applies.state
            result.applicability_reason = applies.reason
            results[idx] = result

    if llm_jobs:
        outcomes = await asyncio.gather(
            *(layer.run_async(inputs) for _, layer, _ in llm_jobs),
            return_exceptions=True,
        )
        for (idx, layer, applies), outcome in zip(llm_jobs, outcomes):
            if isinstance(outcome, BaseException):
                result = layer._new_result()
                result.task_dir = task_dir
                result.verdict = "ERROR"
                result.error = f"{type(outcome).__name__}: {outcome}"
            else:
                result = outcome
            result.applicability = applies.state
            result.applicability_reason = applies.reason
            results[idx] = result

    return [r for r in results if r is not None]

def run(
    inputs: TaskInputs,
    *,
    force_layers: list[str] | None = None,
    phases: set[int] | None = None,
) -> list[LayerResult]:
    return asyncio.run(run_async(inputs, force_layers=force_layers, phases=phases))
