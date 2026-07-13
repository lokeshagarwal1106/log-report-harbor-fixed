"""Project manifest: the per-project values layers read instead of hardcoding.

Loaded from projects/<name>/manifest.toml.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

try:  # py311+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore


@dataclass
class Manifest:
    name: str = "default"
    # where things live inside the container
    mount_paths: dict[str, str] = field(default_factory=lambda: {
        "data": "/home/agent/data",
        "results": "/home/agent/results",
        "tests": "/tests",
        "solution": "/home/agent/solution",
    })
    # files that must never reach the agent (leak scan)
    secret_files: list[str] = field(default_factory=lambda: [
        "golden_*.json", "golden_solution.md", "browsing_sources.md",
        "solution/**", "tests/**",
    ])
    metadata_whitelist: list[str] = field(default_factory=list)
    target_models: list[str] = field(default_factory=list)
    runs_per_cell: int = 1
    # The layer modules to load for this project (engine ships none). None -> the
    # CLI's default reusable library.
    layer_modules: list[str] | None = None
    # Per-run subdir under <task>/<model>/. RW uses run-1, run-2, ...; SciCode has
    # no subdir (the model dir is the cell), expressed as [""].
    eval_run_subdirs: list[str] | None = None
    # One-sided ceiling: a task is a keeper if AT LEAST ONE model's mean reward is
    # below the upper bound; it is rejected as too easy only when every model is at
    # or above it. There is no too-hard floor, so the lower bound is unused. post.py
    # reads calibration_band[1] as the ceiling.
    calibration_band: tuple[float, float] = (0.0, 0.5)
    # Removed as dead (declared, read by nothing): `tolerance` (the determinism layer
    # compares near-exactly at 1e-9 by design, not at the grading tolerance),
    # `agent_timeout_sec` (the stored cell records no elapsed time, so no budget can be
    # applied), `rubric_taxonomy` and `task_types` (categories are enforced by
    # validate_task.py; per-type dispatch uses the task_types={...} arg on each @layer).
    # A project that still declares them in TOML is unaffected: unknown keys land in
    # `extra`.
    # canonical test.sh injected before the oracle runs the verifier; when None,
    # the task's own tests/test.sh is used.
    canonical_test_sh: str | None = None
    # Empty by default: an attribution term is a project policy, not an engine one.
    # The old default list was prose words (opus, gemini, claude, anthropic, terminus,
    # gpt-) documented to flag correct science; a project that wants scanning opts in
    # via its manifest.toml (scicode ships only literal harness markers).
    attribution_terms: list[str] = field(default_factory=list)
    # free-form extras a project may add
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def data_mount(self) -> str:
        return self.mount_paths.get("data", "/home/agent/data")


# Derived from the dataclass so adding a field never needs registering in two places.
# (A field missing here used to silently land in `extra` instead of on the manifest.)
_KNOWN = {f.name for f in fields(Manifest)} - {"extra"}


def load_manifest(path: str | Path) -> Manifest:
    p = Path(path)
    if not p.exists():
        return Manifest()
    data = tomllib.loads(p.read_text(encoding="utf-8"))
    band = data.get("calibration_band")
    kwargs: dict[str, Any] = {k: v for k, v in data.items() if k in _KNOWN}
    if band and isinstance(band, list) and len(band) == 2:
        kwargs["calibration_band"] = (float(band[0]), float(band[1]))
    kwargs["extra"] = {k: v for k, v in data.items() if k not in _KNOWN}
    return Manifest(**kwargs)
