"""qceval: a modular, extensible QC engine for Harbor tasks.

A layer is a small function decorated with @layer. Inside it you build a verdict
with check()/checks()/skip() or call llm_judge(). See docs/design/qc-engine-design.md.
"""
from __future__ import annotations

from .config import Manifest, load_manifest
from .context import Context, RunCell, RunGrid, TaskBundle
from .helpers import llm_judge
from .registry import layer, registered
from .result import (
    CheckResult,
    Finding,
    LayerResult,
    Severity,
    Stage,
    Verdict,
    check,
    checks,
    error,
    fail,
    ok,
    skip,
)

__all__ = [
    # decorator + registry
    "layer", "registered",
    # context
    "Context", "TaskBundle", "RunGrid", "RunCell",
    # results + helpers
    "CheckResult", "Finding", "LayerResult", "Verdict", "Severity", "Stage",
    "check", "checks", "skip", "ok", "fail", "error", "llm_judge",
    # config
    "Manifest", "load_manifest",
]
