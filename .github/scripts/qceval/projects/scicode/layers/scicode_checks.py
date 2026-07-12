"""SciCode-only layers: deterministic per-task-type structural policy + environment.

These complement the engine's adapter-driven tasktype_verifier (LLM) with cheap,
exact checks derived from the skill's reference/task-types/ specs.
"""
from __future__ import annotations

import re

from qceval import Context, LayerResult, checks, skip
from qceval.registry import layer
from qceval.result import CheckResult

# The monolithic tasktype_policy layer was split into deterministic per-type layers,
# one module each, in tasktype.py (code_generation_static, literature_synthesis_static,
# error_diagnosis_static, result_interpretation_static, hypothesis_validation_static,
# tool_orchestration_static, plus golden_figures_present). This file now holds only the
# environment check, which is not task-type-specific.


@layer(phase="static", blocking=True)
def scicode_environment(ctx: Context) -> LayerResult:
    """Base image is on the allowlist and the image installs anthropic (judge runs
    in-container)."""
    t = ctx.task
    df = t.dockerfile
    if df is None:
        return skip("no Dockerfile")
    bases = ctx.manifest.extra.get("base_images", ["python:3.11-slim"])
    from_lines = [l for l in df.splitlines() if l.strip().upper().startswith("FROM")]
    on_allowlist = any(any(b.split(":")[0] in l for b in bases) or "rocker" in l.lower()
                       or "r-base" in l.lower() for l in from_lines) if from_lines else False
    items = [check_item("base_image_allowlisted", on_allowlist,
                        f"FROM: {from_lines[:2]}",
                        f"base image should be one of {bases} (or an R base)")]
    # NOTE: no check here for "does the image install anthropic". A text scan for the word
    # passed on a Dockerfile that merely MENTIONS it in a comment (the template and 2 of 3
    # shipped examples do) — so it could report PASS on an image where the rubric judge
    # cannot run at all, the exact failure it existed to prevent. Importability is a
    # RUNTIME property, and it is already proved at runtime: test.sh runs llm_judge.py
    # inside this image during oracle_bidirectional, and that layer now reads the
    # verifier's setup_errors and names a missing package or key precisely.
    return checks(items)


def check_item(name: str, passed: bool, detail: str, fix: str) -> CheckResult:
    return CheckResult(name=name, passed=passed, detail=detail, fix="" if passed else fix)
