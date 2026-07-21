"""Fixed SciCode programmatic/judge splits by canonical task type."""
from __future__ import annotations

SCORING_WEIGHTS: dict[str, tuple[float, float]] = {
    "code_generation": (0.70, 0.30),
    "error_diagnosis": (0.65, 0.35),
    "tool_orchestration": (0.55, 0.45),
    "end_to_end": (0.50, 0.50),
    "hypothesis_validation": (0.50, 0.50),
    "result_interpretation": (0.45, 0.55),
    "literature_synthesis": (0.20, 0.80),
}

_TASK_TYPE_ALIASES: dict[str, str] = {
    "end_to_end_analysis": "end_to_end",
}


def normalize_task_type(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower().replace("-", "_")
    normalized = _TASK_TYPE_ALIASES.get(normalized, normalized)
    return normalized if normalized in SCORING_WEIGHTS else None


def scoring_weights(value: object) -> tuple[float, float] | None:
    task_type = normalize_task_type(value)
    return SCORING_WEIGHTS.get(task_type) if task_type is not None else None
