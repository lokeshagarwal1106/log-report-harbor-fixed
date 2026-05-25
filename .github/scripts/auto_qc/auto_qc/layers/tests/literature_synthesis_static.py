from __future__ import annotations

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_REQUIRED_SCHEMA_FIELDS = (
    "sources",
    "cross_source_findings",
    "assumption_applicability",
    "disagreements",
)
_MIN_SOURCE_PDFS = 3

class LiteratureSynthesisStatic(ProgrammaticLayer):
    layer_name = "literature_synthesis_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset()

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "literature_synthesis":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not "
                    "'literature_synthesis'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._min_source_papers(inputs),
            self._answer_json_schema_keys_present(inputs),
            self._browsing_sources_present(inputs),
        ]

    def _min_source_papers(self, inputs: TaskInputs) -> CheckResult:
        pdfs = [
            p for p in inputs.data_inventory
            if p.startswith("data/") and p.lower().endswith(".pdf")
        ]
        if len(pdfs) < _MIN_SOURCE_PDFS:
            return CheckResult(
                name="lit_synth_min_source_papers",
                passed=False,
                detail=(
                    f"{len(pdfs)} PDF(s) in data/; spec requires >= "
                    f"{_MIN_SOURCE_PDFS} for real synthesis pressure"
                ),
            )
        return CheckResult(
            name="lit_synth_min_source_papers",
            passed=True,
            detail=f"{len(pdfs)} PDFs in data/",
        )

    def _answer_json_schema_keys_present(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        declared_keys = set(schema.get("answer_json_keys") or [])
        # Also surface declared keys mentioned anywhere in the schema
        schema_text = repr(schema)
        missing = [
            key for key in _REQUIRED_SCHEMA_FIELDS
            if key not in declared_keys and key not in schema_text
        ]
        if missing:
            return CheckResult(
                name="lit_synth_answer_json_schema_keys_present",
                passed=False,
                detail=(
                    f"task.toml [expected_output].schema missing canonical "
                    f"key(s): {', '.join(missing)}"
                ),
            )
        return CheckResult(
            name="lit_synth_answer_json_schema_keys_present",
            passed=True,
            detail=f"all {len(_REQUIRED_SCHEMA_FIELDS)} canonical keys declared",
        )

    def _browsing_sources_present(self, inputs: TaskInputs) -> CheckResult:
        bs = inputs.browsing_sources_text
        if bs is None:
            return CheckResult(
                name="lit_synth_browsing_sources_present",
                passed=False,
                detail="browsing_sources.md absent",
            )
        if len(bs.strip()) < 50:
            return CheckResult(
                name="lit_synth_browsing_sources_present",
                passed=False,
                detail=f"browsing_sources.md too short ({len(bs.strip())} chars)",
            )
        return CheckResult(
            name="lit_synth_browsing_sources_present",
            passed=True,
            detail=f"browsing_sources.md present ({len(bs)} chars)",
        )
