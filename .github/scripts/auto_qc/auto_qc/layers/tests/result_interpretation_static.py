from __future__ import annotations

import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_REQUIRED_VERDICT_FIELDS = (
    "claim_verdict",
)
_FULL_PIPELINE_PATTERNS = (
    r"\braw\s+data\s+(?:processing|ingestion|pipeline)\b",
    r"\bfull\s+(?:analysis\s+)?pipeline\b",
    r"\bfit\s+(?:the\s+)?model\s+from\s+scratch\b",
    r"\bfeature\s+engineering\s+pipeline\b",
    r"\bpreprocess\s+the\s+raw\b",
)
_FOLLOWUP_PATTERN = re.compile(
    r"\b(?:follow[\s-]?ups?|next\s+(?:checks?|steps?|experiments?|analy(?:sis|ses)))\b",
    re.IGNORECASE,
)
# PDFs are typically paper sources, not result artifacts — excluded so PDF-only data/ fails.
_RESULT_ARTIFACT_EXTENSIONS = (".csv", ".tsv", ".json", ".parquet", ".npz", ".png", ".jpg")


class ResultInterpretationStatic(ProgrammaticLayer):
    layer_name = "result_interpretation_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "result_interp_data_has_result_artifacts",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "result_interpretation":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not "
                    "'result_interpretation'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._data_has_result_artifacts(inputs),
            self._answer_json_verdict_field(inputs),
            self._no_full_pipeline_required(inputs),
            self._followup_section_required(inputs),
        ]

    def _data_has_result_artifacts(self, inputs: TaskInputs) -> CheckResult:
        candidates = [
            p for p in inputs.data_inventory
            if p.startswith("data/")
            and any(p.lower().endswith(ext) for ext in _RESULT_ARTIFACT_EXTENSIONS)
        ]
        if not candidates:
            return CheckResult(
                name="result_interp_data_has_result_artifacts",
                passed=False,
                detail=(
                    "no result-artifact files (CSV/JSON/PNG/etc) under data/; "
                    "result_interpretation requires precomputed artifacts to interpret"
                ),
                fix=(
                    "Add precomputed result artifacts to data/ — tables (CSV/TSV/Parquet), figures (PNG/JPG), "
                    "model outputs (JSON/NPZ), or extracted result cards. result_interpretation tasks start "
                    "from existing artifacts; if the agent must produce the primary results from raw data, "
                    "the task is mis-typed (likely end_to_end or hypothesis_validation)."
                ),
            )
        return CheckResult(
            name="result_interp_data_has_result_artifacts",
            passed=True,
            detail=f"{len(candidates)} result-artifact file(s) in data/",
        )

    def _answer_json_verdict_field(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        declared_keys = set(schema.get("answer_json_keys") or [])
        schema_text = repr(schema)
        missing = [
            f for f in _REQUIRED_VERDICT_FIELDS
            if f not in declared_keys and f not in schema_text
        ]
        if missing:
            return CheckResult(
                name="result_interp_answer_json_verdict_field",
                passed=False,
                detail=(
                    f"task.toml [expected_output] schema missing canonical "
                    f"verdict field(s): {', '.join(missing)}"
                ),
                fix=(
                    "Add the missing field(s) to `answer_json_keys` under [expected_output.schema] in task.toml. "
                    f"result_interpretation tasks must declare: {', '.join(_REQUIRED_VERDICT_FIELDS)}. "
                    "Per spec the controlled vocabulary is supported|partially_supported|not_supported|inconclusive."
                ),
            )
        return CheckResult(
            name="result_interp_answer_json_verdict_field",
            passed=True,
            detail="claim_verdict field declared",
        )

    def _no_full_pipeline_required(self, inputs: TaskInputs) -> CheckResult:
        text = inputs.instruction_text or ""
        if not text:
            return CheckResult(
                name="result_interp_no_full_pipeline_required",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        hits = [
            pat for pat in _FULL_PIPELINE_PATTERNS
            if re.search(pat, text, re.IGNORECASE)
        ]
        if hits:
            return CheckResult(
                name="result_interp_no_full_pipeline_required",
                passed=False,
                detail=(
                    f"instruction.md mentions raw-data/full-pipeline construction "
                    f"({len(hits)} pattern hit(s)); result_interpretation should start "
                    "from provided artifacts"
                ),
                expanded="\n".join(hits),
                fix=(
                    "Remove raw-data-processing / full-pipeline requirements from instruction.md. "
                    "Result Interpretation tasks must start from precomputed result artifacts in data/. "
                    "If the agent must build the pipeline before there are results to interpret, "
                    "reclassify the task as end_to_end or hypothesis_validation."
                ),
            )
        return CheckResult(
            name="result_interp_no_full_pipeline_required",
            passed=True,
            detail="no raw-data/full-pipeline language in instruction.md",
        )

    def _followup_section_required(self, inputs: TaskInputs) -> CheckResult:
        text = inputs.instruction_text or ""
        if not text:
            return CheckResult(
                name="result_interp_followup_section_required",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        if not _FOLLOWUP_PATTERN.search(text):
            return CheckResult(
                name="result_interp_followup_section_required",
                passed=False,
                detail=(
                    "instruction.md does not mention follow-up checks / next steps; "
                    "result_interpretation should require concrete follow-up tied to uncertainty"
                ),
                fix=(
                    "Add a Limitations and Follow-up section requirement to instruction.md. "
                    "Require the agent to propose at least 1-2 concrete follow-up analyses or experiments "
                    "tied to the observed results, limitations, confounders, or uncertainty. "
                    "Reject generic 'more research is needed' prose; follow-up must be evidence-tied."
                ),
            )
        return CheckResult(
            name="result_interp_followup_section_required",
            passed=True,
            detail="follow-up / next-step language present in instruction.md",
        )
