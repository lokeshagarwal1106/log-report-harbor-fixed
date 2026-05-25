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
# Per reference/task-specific/literature-synthesis.md line 282: programmatic
# component is capped at 15% total score (all-or-nothing); judge must carry >= 85%.
_MAX_PROGRAMMATIC_WEIGHT = 0.15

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
            self._programmatic_weight_capped(inputs),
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
                fix=(
                    f"Add at least {_MIN_SOURCE_PDFS - len(pdfs)} more PDF(s) to data/ so the total "
                    f"reaches {_MIN_SOURCE_PDFS}. "
                    "Literature synthesis tasks require multiple papers to create genuine cross-source "
                    "reasoning pressure; tasks with fewer sources reduce to simple retrieval."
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
                fix=(
                    "Add the missing key(s) to `answer_json_keys` under [expected_output.schema] in task.toml. "
                    f"All literature_synthesis tasks must declare: {', '.join(_REQUIRED_SCHEMA_FIELDS)}. "
                    "These keys ensure the agent's answer.json captures the structured synthesis outputs "
                    "the rubric scores. Also mention them explicitly in instruction.md."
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
                fix=(
                    "Create browsing_sources.md at the task root listing the papers and sources "
                    "the agent should consult. "
                    "Include bibliographic details (title, authors, DOI or URL) for each PDF in data/. "
                    "This file is used by reviewers to verify source provenance and is required for all "
                    "literature_synthesis tasks."
                ),
            )
        if len(bs.strip()) < 50:
            return CheckResult(
                name="lit_synth_browsing_sources_present",
                passed=False,
                detail=f"browsing_sources.md too short ({len(bs.strip())} chars)",
                fix=(
                    "Expand browsing_sources.md to include meaningful content (at least 50 characters). "
                    "List each source paper with title, authors, and a DOI or URL. "
                    "A placeholder or stub file is not sufficient — reviewers rely on this file to "
                    "verify that source PDFs are legitimate and relevant."
                ),
            )
        return CheckResult(
            name="lit_synth_browsing_sources_present",
            passed=True,
            detail=f"browsing_sources.md present ({len(bs)} chars)",
        )

    def _programmatic_weight_capped(self, inputs: TaskInputs) -> CheckResult:
        cfg = inputs.task_toml_data.get("eval_config") or {}
        pw = cfg.get("programmatic_weight")
        if pw is None:
            return CheckResult(
                name="lit_synth_programmatic_weight_capped",
                passed=True,
                detail="programmatic_weight not declared (vacuous; defer to verifier_contract check)",
            )
        try:
            pw_f = float(pw)
        except (TypeError, ValueError):
            return CheckResult(
                name="lit_synth_programmatic_weight_capped",
                passed=False,
                detail=f"programmatic_weight={pw!r} is not numeric",
                fix=(
                    "Set `programmatic_weight` in task.toml [eval_config] to a numeric value "
                    f"between 0 and {_MAX_PROGRAMMATIC_WEIGHT}. "
                    f"literature_synthesis tasks cap programmatic at {_MAX_PROGRAMMATIC_WEIGHT} "
                    f"(0.15 / 0.85 split); the judge must carry the rest."
                ),
            )
        if pw_f > _MAX_PROGRAMMATIC_WEIGHT + 1e-9:
            return CheckResult(
                name="lit_synth_programmatic_weight_capped",
                passed=False,
                detail=(
                    f"programmatic_weight={pw_f} exceeds the literature_synthesis cap "
                    f"of {_MAX_PROGRAMMATIC_WEIGHT}"
                ),
                fix=(
                    f"Lower `programmatic_weight` in task.toml [eval_config] to at most "
                    f"{_MAX_PROGRAMMATIC_WEIGHT} and raise `llm_judge_weight` so they sum to 1.0. "
                    "Canonical split for literature_synthesis: programmatic_weight = 0.15, "
                    "llm_judge_weight = 0.85. The programmatic share is all-or-nothing — failing "
                    "any required programmatic check costs the full 15%."
                ),
            )
        return CheckResult(
            name="lit_synth_programmatic_weight_capped",
            passed=True,
            detail=f"programmatic_weight={pw_f} within cap of {_MAX_PROGRAMMATIC_WEIGHT}",
        )
