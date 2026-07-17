"""Shared mechanisms layers call, so layer bodies stay small. You pass the prompt,
the targets, and the output spec as plain arguments.
"""
from __future__ import annotations

from typing import Any
from dataclasses import replace

from .result import CheckResult, Finding, LayerResult, compute_verdict


_FINDINGS_CONTRACT = """
## Exhaustive findings contract (authoritative)

In addition to `id`, `score`, and the dimension-level `rationale`, EVERY dimension
object must contain `findings`. `findings` is an exhaustive JSON array of every
distinct, independently actionable, substantiated defect for that dimension. Do not
stop after the first or most important defect, and do not combine separate defects
merely because they have the same general failure class. Defects at different source
locations are separate findings. Use multiple locations only when one defect is a
single cross-artifact contradiction.

Each finding must have exactly these fields:
`finding_id` (stable and source-anchored), `summary`, `locations` (array), `evidence`
(array), `impact`, and `fix`. Prefer a `finding_id` shaped like
`dimension::artifact::precise-locator::defect-class` so independent samples identify
the same defect consistently. Put score synthesis, positive evidence, and any requested score
calibration in `rationale`; put defects in `findings`. Return `findings: []` when the
dimension has no definite defect. This contract overrides any earlier request to emit
only one issue in a rationale. Return only the prompt's requested JSON object.
"""


def _prompt_with_findings_contract(prompt: str) -> str:
    return f"{prompt.rstrip()}\n\n{_FINDINGS_CONTRACT.strip()}\n"


def _legacy_findings(
    entry, pass_at: int, *, include_selected: bool = False
) -> tuple[Finding, ...]:
    """Preserve distinct old-schema rationales from failing samples.

    New prompts return structured findings. If one sample ignores that contract, its
    otherwise-discarded rationale is still surfaced rather than silently lost. The
    representative consensus rationale stays in ``detail`` and is not duplicated here.
    """
    groups: dict[str, tuple[str, int]] = {}
    order: list[str] = []
    selected = (entry.rationale or "").strip()
    raw_sample_rationales = tuple(
        getattr(entry, "sample_rationales", ()) or ()
    )
    samples = [
        (sample.score, (sample.text or "").strip(),
         bool(sample.had_structured_findings))
        for sample in raw_sample_rationales
    ]
    if entry.score is not None:
        samples = [sample for _, sample in sorted(
            enumerate(samples), key=lambda item: (
                item[1][0] is None,
                abs(item[1][0] - entry.score)
                if item[1][0] is not None else 0,
                item[0],
            ))]
    selected_key = " ".join(selected.lower().split())
    represented = {
        " ".join(value.lower().split())
        for finding in tuple(getattr(entry, "findings", ()) or ())
        for value in (finding.summary, finding.impact, finding.fix)
        if value and value.strip()
    }
    # A direct service result has no raw sample_rationales, so its selected rationale is
    # real source evidence and must be synthesized for an unexpected dimension. A
    # consensus result has sample_count and may replace ``rationale`` with no-quorum
    # boilerplate; never manufacture that generated text into a finding.
    if (include_selected and selected_key and not raw_sample_rationales
            and not getattr(entry, "sample_count", 0)):
        samples.append((entry.score, selected, False))
    for score, text, had_structured_findings in samples:
        key = " ".join(text.lower().split())
        selected_sample = key == selected_key
        if (had_structured_findings or not text
                or (selected_sample and not include_selected)
                or (score is not None and score >= pass_at
                    and not include_selected)
                or key in represented):
            continue
        if key not in groups:
            groups[key] = (text, 1)
            order.append(key)
        else:
            groups[key] = (groups[key][0], groups[key][1] + 1)
    sample_count = (getattr(entry, "sample_count", 0)
                    or len(getattr(entry, "samples", ()) or ()) or 1)
    return tuple(
        Finding(summary=groups[key][0], support=groups[key][1],
                sample_count=sample_count)
        for key in order
    )


def _entry_findings(
    entry, pass_at: int, *, include_selected: bool = False
) -> tuple[Finding, ...]:
    structured = list(getattr(entry, "findings", ()) or ())
    # A legacy-only sample may describe the same defect as another sample's structured
    # finding. Count that physical sample as support without rendering a duplicate prose
    # finding. A sample that already emitted structured findings cannot add support twice.
    denominator = (getattr(entry, "sample_count", 0)
                   or len(getattr(entry, "samples", ()) or ()) or 1)
    matched_by_sample: dict[int, set[int]] = {}
    for rationale_index, sample in enumerate(
            tuple(getattr(entry, "sample_rationales", ()) or ())):
        if getattr(sample, "had_structured_findings", False):
            continue
        physical_sample = getattr(sample, "sample_index", -1)
        if not isinstance(physical_sample, int) or physical_sample < 0:
            # Direct callers predating sample identity still get conservative,
            # rationale-level accounting; consensus-produced records always carry it.
            physical_sample = denominator + rationale_index
        key = " ".join(str(getattr(sample, "text", "") or "").lower().split())
        if not key:
            continue
        for index, finding in enumerate(structured):
            if index in matched_by_sample.get(physical_sample, set()):
                continue
            represented = {
                " ".join(value.lower().split())
                for value in (finding.summary, finding.impact, finding.fix)
                if value and value.strip()
            }
            if key not in represented:
                continue
            structured[index] = replace(
                finding,
                support=min(denominator, finding.support + 1),
                sample_count=max(denominator, finding.sample_count),
            )
            matched_by_sample.setdefault(physical_sample, set()).add(index)
            break
    return tuple(structured) + _legacy_findings(
        entry, pass_at, include_selected=include_selected)


def llm_judge(
    ctx,
    *,
    prompt: str,
    targets: dict[str, Any],
    dimensions: list[str],
    critical: set[str] | frozenset[str] = frozenset(),
    pass_at: int = 7,
    documents: list[dict] | None = None,
    text_limits: dict[str, int] | None = None,
) -> LayerResult:
    """Run an LLM judge and turn its dimension scores into a verdict.

    prompt is the system prompt (judging instructions + the dimension list).
    targets are named blobs appended to the user message. text_limits may raise or
    lower the character budget for specific plain-text targets without changing the
    default for every judge. documents are optional
    provider-native attachments ({"name", "media_type", "data": bytes}) forwarded
    to ctx.llm.judge; None keeps the request identical to the text-only path.
    A dimension approves only when every scored sample clears pass_at and every
    physical sample scored the dimension. Mixed pass/fail samples or a missing score
    produce NEEDS_REVIEW regardless of the median. A complete all-failing critical
    dimension forces REJECT only when its median is two or more points below pass_at
    (a clear defect); exactly one point below is borderline and produces NEEDS_REVIEW.
    """
    if ctx.llm is None:
        from .result import skip
        return skip("no llm capability")

    user = _assemble(targets, text_limits=text_limits)
    raw_scores = ctx.llm.judge(
        _prompt_with_findings_contract(prompt), user, documents=documents)
    by_id = {d.id: d for d in raw_scores}
    declared = set(dimensions)
    unexpected = [entry for entry in raw_scores if entry.id not in declared]

    # If NONE match, the prompt and dimension list have wholly drifted apart. Retain
    # the structured findings/checks below, then mark the layer ERROR at the end; an
    # infrastructure contract failure must not become content REJECT or lose evidence.
    total_drift = bool(raw_scores and not (set(dimensions) & set(by_id)))

    checks: list[CheckResult] = []
    if unexpected:
        # A partially drifted response used to lose every structured finding under
        # the misspelled/obsolete dimension: the matching dimensions were retained,
        # so the all-or-nothing drift guard above did not fire, but the unknown entry
        # was never rendered.  Preserve that evidence without pretending the typo is
        # the declared dimension or allowing judge noncompliance to reject the task.
        unexpected_findings = tuple(
            finding
            for entry in unexpected
            for finding in _entry_findings(entry, pass_at, include_selected=True)
        )
        checks.append(CheckResult(
            name="judge_schema_drift",
            passed=False,
            severity="major",
            detail=("judge returned undeclared dimension(s): "
                    + ", ".join(sorted({entry.id for entry in unexpected}))
                    + f"; expected only {dimensions}"),
            fix="re-run QC; if it persists, align the judge prompt and dimension list",
            findings=unexpected_findings,
        ))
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
                findings=_entry_findings(entry, pass_at) if entry is not None else (),
            ))
            continue
        samples = tuple(getattr(entry, "samples", ()) or ())
        sample_count = int(getattr(entry, "sample_count", 0) or 0)
        has_passing_sample = any(s >= pass_at for s in samples)
        has_failing_sample = any(s < pass_at for s in samples)
        contested = has_passing_sample and has_failing_sample
        incomplete = bool(sample_count and len(samples) < sample_count)

        # Median consensus chooses a representative score; it must not erase judge
        # disagreement.  A split such as [5,10,10] is neither an approval nor a
        # rejection: one judge found a potentially real defect and the others did not.
        # The same applies when a physical sample omitted or malformed this dimension.
        # NEEDS_REVIEW exists for exactly this uncertainty.  Only unanimous passing
        # samples approve, and only complete all-failing critical samples may reject.
        passed = score >= pass_at and not contested and not incomplete
        borderline = score < pass_at and score == pass_at - 1
        spread_txt = (f"; samples {', '.join(str(s) for s in samples)}"
                      if len(samples) > 1 and len(set(samples)) > 1 else "")
        checks.append(CheckResult(
            name=dim,
            passed=passed,
            severity=("critical" if dim in critical and not borderline
                      and not contested and not incomplete else "major"),
            detail=(f"score {score}/10 (pass>={pass_at}{spread_txt})."
                    + (" borderline — one point below the bar; review, not auto-reject."
                       if borderline and dim in critical else "")
                    + (" contested — samples split across the pass bar; review, not "
                       "approve or reject." if contested else "")
                    + (f" incomplete — only {len(samples)}/{sample_count} samples "
                       "scored this dimension; review, not approve or reject."
                       if incomplete else "")
                    + f" {rationale}").strip(),
            fix="" if passed else f"address: {dim}",
            findings=_entry_findings(entry, pass_at),
        ))
    if total_drift:
        return LayerResult(
            verdict="ERROR", checks=checks,
            error=(f"judge returned no declared dimensions; got {sorted(by_id)}, "
                   f"expected any of {dimensions} (prompt/dimension drift)"),
        )
    return LayerResult(verdict=compute_verdict(checks), checks=checks)


def _assemble(
    targets: dict[str, Any], *, text_limits: dict[str, int] | None = None,
) -> str:
    parts: list[str] = []
    for name, value in targets.items():
        if value is None:
            body = "(absent)"
        elif isinstance(value, (dict, list)):
            import json
            full = json.dumps(value, indent=1)
            # Fits the verifier's task-authored checker whole (check_programmatic
            # + test.sh top out ~48 KB) so it never penalizes coverage it could not
            # see; the marker below fires if a target overflows.
            body = full[:80000]
        else:
            full = str(value)
            body = full[:(text_limits or {}).get(name, 60000)]
        if value is not None and len(body) < len(full):
            body += f"\n...[truncated {len(full) - len(body)} chars]"
        parts.append(f"<{name}>\n{body}\n</{name}>")
    return "\n\n".join(parts)
