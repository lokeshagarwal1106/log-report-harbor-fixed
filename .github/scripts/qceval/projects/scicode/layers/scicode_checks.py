"""SciCode-only layers: deterministic per-task-type structural policy + environment.

These complement the engine's adapter-driven tasktype_verifier (LLM) with cheap,
exact checks derived from the skill's reference/task-types/ specs.
"""
from __future__ import annotations

import re

from qceval import Context, LayerResult, checks, skip
from qceval.registry import layer
from qceval.result import CheckResult

# The per-task-type static layers (tasktype.py) are gone: every check they carried was
# either a presence/enum/count fact validate_task.py enforces (and skill_validator
# re-runs in CI), an idiom whitelist whose question the tasktype_verifier judge owns,
# or a gate against module names that exist nowhere. This file holds only the
# environment check, which is not task-type-specific.


def _repository(ref: str) -> str:
    """The repository component of an image reference: strip the @digest, then the
    :tag (a colon counts as a tag separator only after the last slash, so a
    registry:port/repo reference keeps its port)."""
    ref = ref.split("@", 1)[0]
    slash, colon = ref.rfind("/"), ref.rfind(":")
    if colon > slash:
        ref = ref[:colon]
    return ref


def _from_image_refs(df: str) -> list[str]:
    """The EXTERNAL image reference of each FROM line, parsed per the Dockerfile
    grammar: `FROM [--platform=<p>] <image-ref> [AS <alias>]` (after folding
    backslash line continuations). A FROM whose reference names an earlier build
    stage's alias is an internal stage copy, not an image pull, and is excluded.
    """
    folded = re.sub(r"\\\r?\n", " ", df)
    refs: list[str] = []
    aliases: set[str] = set()  # stage names are case-insensitive
    for line in folded.splitlines():
        tokens = line.split()
        if not tokens or tokens[0].upper() != "FROM":
            continue
        operands = [t for t in tokens[1:] if not t.startswith("--")]
        if not operands:
            continue
        ref = operands[0]
        if len(operands) >= 3 and operands[1].upper() == "AS":
            aliases.add(operands[2].lower())
        if ref.lower() not in aliases:
            refs.append(ref)
    return refs


@layer(phase="static", blocking=True)
def scicode_environment(ctx: Context) -> LayerResult:
    """Every external FROM image is on the manifest allowlist.

    Exact parse, not substring: the old check matched any allowlist repo name as a
    substring of the whole FROM line, so `FROM ubuntu AS python-builder` PASSED
    ("python" in the alias) while `FROM continuumio/miniconda3` FAILED (repository
    not equal to any allowlisted name, but the substring test also missed it) —
    both wrong. The repository component of the parsed image reference must equal
    an allowlisted repository exactly.
    """
    t = ctx.task
    df = t.dockerfile
    if df is None:
        return skip("no Dockerfile")
    bases = ctx.manifest.extra.get("base_images", ["python:3.11-slim"])
    allowed = {_repository(b) for b in bases}
    refs = _from_image_refs(df)
    # An unparameterised ref has an exact repository; a $VAR/${VAR} ref cannot be
    # resolved statically and is reported as off-allowlist rather than guessed at.
    off = [r for r in refs if _repository(r) not in allowed]
    ok = bool(refs) and not off
    detail = (f"external FROM image(s): {refs}" if refs
              else "no FROM line with an external image")
    items = [check_item("base_image_allowlisted", ok, detail,
                        f"every FROM image's repository must be one of {bases}; "
                        f"off-allowlist: {off or refs}")]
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
