"""Verdicts and the result helpers layers use.

A layer returns a LayerResult, built via check() / checks() / skip(). The engine
fills layer_name / stage / phase afterward from the registration metadata.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Verdict = Literal["APPROVE", "NEEDS_REVIEW", "REJECT", "ERROR", "SKIPPED"]
Severity = Literal["critical", "major", "minor"]
# Every stage the registry can assign. "corpus" was missing, so the type lied about
# registry._PHASE_STAGE, which maps phase="corpus" -> stage="corpus".
Stage = Literal["pre", "post", "corpus"]


@dataclass(frozen=True)
class Finding:
    """One independently actionable LLM-judge finding.

    ``finding_id`` is a stable, source-anchored identifier supplied by the judge
    (normally path + symbol/criterion/section + failure mode).  ``support`` is
    computed by the consensus layer; it is never trusted from model output.
    Findings are evidence attached to a dimension and do not independently alter
    that dimension's score, severity, or verdict.
    """

    finding_id: str = ""
    summary: str = ""
    locations: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    impact: str = ""
    fix: str = ""
    support: int = 1
    sample_count: int = 1
    # Internal identity assigned only after a separate LLM has adjudicated that
    # independently worded sample findings describe the same defect.  It is excluded
    # from equality/repr and from the serialized QC artifact; model output can never
    # set it through the tolerant parser.
    _canonical_key: str = field(default="", repr=False, compare=False)


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    severity: Severity = "major"
    detail: str = ""
    fix: str = ""
    findings: tuple[Finding, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        for finding in out["findings"]:
            finding.pop("_canonical_key", None)
        return out


@dataclass
class LayerResult:
    # layer_name / stage / phase are stamped by the engine after the layer runs.
    layer_name: str = ""
    stage: Stage = "pre"
    phase: str = "static"
    verdict: Verdict = "ERROR"
    checks: list[CheckResult] = field(default_factory=list)
    notes: str = ""
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["checks"] = [c.to_dict() for c in self.checks]
        return out


def compute_verdict(items: list[CheckResult]) -> Verdict:
    if not items:
        return "ERROR"
    if any((not c.passed) and c.severity == "critical" for c in items):
        return "REJECT"
    if all(c.passed for c in items):
        return "APPROVE"
    return "NEEDS_REVIEW"


def check(
    name: str,
    passed: bool,
    *,
    critical: bool = False,
    detail: str = "",
    fix: str = "",
    extra: dict[str, Any] | None = None,
) -> LayerResult:
    cr = CheckResult(
        name=name,
        passed=passed,
        severity="critical" if critical else "major",
        detail=detail,
        fix=fix,
    )
    return LayerResult(verdict=compute_verdict([cr]), checks=[cr], extra=extra or {})


def checks(
    items: list[CheckResult],
    *,
    notes: str = "",
    extra: dict[str, Any] | None = None,
) -> LayerResult:
    return LayerResult(
        verdict=compute_verdict(items),
        checks=list(items),
        notes=notes,
        extra=extra or {},
    )


def ok(name: str, detail: str = "") -> CheckResult:
    return CheckResult(name=name, passed=True, detail=detail)


def fail(name: str, *, fix: str, critical: bool = False, detail: str = "") -> CheckResult:
    return CheckResult(
        name=name, passed=False,
        severity="critical" if critical else "major",
        detail=detail, fix=fix,
    )


def skip(reason: str) -> LayerResult:
    return LayerResult(verdict="SKIPPED", notes=reason)


def error(message: str) -> LayerResult:
    return LayerResult(verdict="ERROR", error=message)
