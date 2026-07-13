"""Shared mechanisms layers call, so layer bodies stay small. You pass the prompt,
the targets, and the output spec as plain arguments.
"""
from __future__ import annotations

from typing import Any

from .result import CheckResult, LayerResult, compute_verdict


def llm_judge(
    ctx,
    *,
    prompt: str,
    targets: dict[str, Any],
    dimensions: list[str],
    critical: set[str] | frozenset[str] = frozenset(),
    pass_at: int = 7,
    documents: list[dict] | None = None,
) -> LayerResult:
    """Run an LLM judge and turn its dimension scores into a verdict.

    prompt is the system prompt (judging instructions + the dimension list).
    targets are named blobs appended to the user message. documents are optional
    provider-native attachments ({"name", "media_type", "data": bytes}) forwarded
    to ctx.llm.judge; None keeps the request identical to the text-only path.
    A dimension scoring
    below pass_at fails. A critical dimension forces REJECT only when it scores
    two or more points below pass_at (a clear defect); exactly one point below
    is treated as borderline — the 3-sample median measurably flaps by one point
    run-to-run — and downgrades to a non-critical fail (NEEDS_REVIEW, a human
    call instead of an auto-REJECT).
    """
    if ctx.llm is None:
        from .result import skip
        return skip("no llm capability")

    user = _assemble(targets)
    raw_scores = ctx.llm.judge(prompt, user, documents=documents)
    by_id = {d.id: d for d in raw_scores}

    # If the judge returned scores but NONE match the declared dimensions, the prompt
    # and the layer's dimension list have drifted apart. That's a contract failure, not
    # a content rejection — surface it as ERROR so it's fixed, rather than silently
    # fail-closing every dimension and REJECTing the (possibly fine) task.
    if raw_scores and not (set(dimensions) & set(by_id)):
        from .result import error
        return error(
            f"judge returned no declared dimensions; got {sorted(by_id)}, "
            f"expected any of {dimensions} (prompt/dimension drift)")

    checks: list[CheckResult] = []
    for dim in dimensions:
        entry = by_id.get(dim)
        if entry is not None and entry.score is not None:
            score = entry.score
            rationale = entry.rationale
        else:
            # The judge failed to score this dimension (absent, or unusable value, or
            # no quorum across samples). That is judge noncompliance — it is NOT
            # evidence the task is defective, so it must never REJECT a task: a
            # formatting slip would silently destroy a good task. Surface it as a
            # non-critical failure (NEEDS_REVIEW) so a human looks.
            detail = (entry.rationale if entry is not None and entry.rationale
                      else "dimension absent from judge response")
            checks.append(CheckResult(
                name=dim, passed=False,
                severity="major",
                detail=f"not scored by the judge: {detail}",
                fix="re-run QC; if it persists, the judge prompt and the layer's "
                    "dimension list have drifted apart",
            ))
            continue
        passed = score >= pass_at
        borderline = (not passed) and score == pass_at - 1
        # A critical REJECT must be UNCONTESTED. When one sample passes the bar while
        # the median fails ([1,1,10], [4,4,10]), the judges dispute the facts — and a
        # disputed finding is evidence for a human, not for an auto-REJECT. Observed in
        # production: a REJECT/APPROVE flip on an identical commit, and a REJECT whose
        # low samples quoted an instruction sentence that does not exist. A unanimous
        # failure ([1,1,1], [4,5,6]) still rejects.
        samples = tuple(getattr(entry, "samples", ()) or ())
        contested = (dim in critical and not passed and not borderline
                     and any(s >= pass_at for s in samples))
        spread_txt = (f"; samples {', '.join(str(s) for s in samples)}"
                      if len(samples) > 1 and len(set(samples)) > 1 else "")
        checks.append(CheckResult(
            name=dim,
            passed=passed,
            severity="critical" if (dim in critical and not borderline and not contested) else "major",
            detail=(f"score {score}/10 (pass>={pass_at}{spread_txt})."
                    + (" borderline — one point below the bar; review, not auto-reject."
                       if borderline and dim in critical else "")
                    + (" contested — the samples split and one clears the bar; review, "
                       "not auto-reject." if contested else "")
                    + f" {rationale}").strip(),
            fix="" if passed else f"address: {dim}",
        ))
    return LayerResult(verdict=compute_verdict(checks), checks=checks)


def _assemble(targets: dict[str, Any]) -> str:
    parts: list[str] = []
    for name, value in targets.items():
        if value is None:
            body = "(absent)"
        elif isinstance(value, (dict, list)):
            import json
            full = json.dumps(value, indent=1)
            # Fits the verifier's task-authored checkers whole (check_programmatic
            # + check_structural + test.sh top out ~56 KB) so it never penalizes
            # coverage it could not see; the marker below fires if a target overflows.
            body = full[:80000]
        else:
            full = str(value)
            body = full[:60000]
        if value is not None and len(body) < len(full):
            body += f"\n...[truncated {len(full) - len(body)} chars]"
        parts.append(f"<{name}>\n{body}\n</{name}>")
    return "\n\n".join(parts)
