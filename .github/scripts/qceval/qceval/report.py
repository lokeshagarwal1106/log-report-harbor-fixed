"""Aggregate layer results into a gate decision and render it."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .registry import LayerDef, registered
from .result import LayerResult, Verdict

_GLYPH = {"APPROVE": "✓", "NEEDS_REVIEW": "•", "REJECT": "✗",
          "ERROR": "⚠", "SKIPPED": "–"}
_RANK = {"REJECT": 3, "ERROR": 2, "NEEDS_REVIEW": 1, "APPROVE": 0, "SKIPPED": 0}


@dataclass
class GateDecision:
    verdict: Verdict
    blocking_failures: list[LayerResult] = field(default_factory=list)
    advisory_findings: list[LayerResult] = field(default_factory=list)
    results: list[LayerResult] = field(default_factory=list)


def _blocking_map() -> dict[str, bool]:
    return {ld.name: ld.blocking for ld in registered()}


def aggregate(results: list[LayerResult]) -> GateDecision:
    """Roll the per-layer verdicts into one gate decision.

    An EMPTY result set is ERROR, never APPROVE. If no layer ran at all, nothing was
    verified, and calling that a pass is how a misconfigured invocation becomes a green
    check: `qceval run --phase post` selects no phases (run is the PRE stage), so the
    engine returned [], this seeded worst="APPROVE", and the job exited 0 while the step
    claiming to quarantine bad runs had quarantined nothing. Mirrors
    result.compute_verdict([]), which already treats "no checks" as ERROR.

    An all-SKIPPED result set is the same fail-closed condition: layers were selected,
    but none verified anything.  SKIPPED remains neutral when at least one substantive
    layer result exists, so per-type and optional-capability layers do not downgrade an
    otherwise valid run.
    """
    if not results:
        return GateDecision(verdict="ERROR", results=[])
    if all(result.verdict == "SKIPPED" for result in results):
        return GateDecision(verdict="ERROR", results=results)

    blocking = _blocking_map()
    worst: Verdict = "APPROVE"
    bfail, advisory = [], []
    for r in results:
        is_blocking = blocking.get(r.layer_name, True)
        if r.verdict in ("REJECT", "ERROR", "NEEDS_REVIEW"):
            if is_blocking:
                bfail.append(r)
                if _RANK[r.verdict] > _RANK[worst]:
                    worst = r.verdict
            else:
                advisory.append(r)
    return GateDecision(verdict=worst, blocking_failures=bfail,
                        advisory_findings=advisory, results=results)


def to_markdown(decision: GateDecision) -> str:
    lines = [f"## QC gate: **{decision.verdict}**", ""]
    if not decision.results:
        lines.append(
            "- ⚠ **no layers ran** — nothing was verified, so this is an ERROR, not a pass. "
            "Check the invocation: `run` is the pre stage (static/llm/docker/harness) and "
            "`post`/`corpus` are separate subcommands, so a `--phase` that names none of the "
            "current stage's phases selects nothing."
        )
        return "\n".join(lines)
    for r in decision.results:
        g = _GLYPH.get(r.verdict, "?")
        note = r.notes or (r.error or "")
        lines.append(f"- {g} `{r.layer_name}` [{r.phase}] **{r.verdict}**" + (f"  {note}" if note else ""))
        for c in r.checks:
            if not c.passed or c.findings:
                glyph = "✓" if c.passed else "✗"
                advisory = "  _(passing dimension; advisory findings)_" if c.passed else ""
                lines.append(
                    f"    - {glyph} {c.name}: {c.detail}"
                    + (f"  _fix:_ {c.fix}" if c.fix else "")
                    + advisory
                )
                for index, finding in enumerate(c.findings, 1):
                    label = f"`{finding.finding_id}`" if finding.finding_id else f"Finding {index}"
                    support = (f" ({finding.support}/{finding.sample_count} samples)"
                               if finding.sample_count >= 1 else "")
                    body = finding.summary
                    if finding.locations:
                        body += f" [location: {', '.join(finding.locations)}]"
                    if finding.evidence:
                        body += f" [evidence: {'; '.join(finding.evidence)}]"
                    if finding.impact:
                        body += f" [impact: {finding.impact}]"
                    if finding.fix:
                        body += f" [fix: {finding.fix}]"
                    lines.append(f"        {index}. {label}{support}: {body}")
    return "\n".join(lines)


def to_json(decision: GateDecision) -> str:
    return json.dumps({
        "verdict": decision.verdict,
        "results": [r.to_dict() for r in decision.results],
    }, indent=2)
