from __future__ import annotations

import re
from typing import Any

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_VALID_DOMAINS = frozenset({
    "SCI-01", "SCI-02", "SCI-03", "SCI-04", "SCI-05", "SCI-06", "SCI-07",
    "SCI-08", "SCI-09", "SCI-10", "SCI-11", "SCI-12", "SCI-13",
})
_VALID_TASK_TYPES = frozenset({
    "end_to_end", "tool_orchestration", "hypothesis_validation",
    "literature_synthesis", "code_generation", "result_interpretation",
    "error_diagnosis",
})
_TAG_FAMILIES = ("COG", "TOOL", "DATA", "INT", "TSK")
_TAG_PATTERN = re.compile(r"^(COG|TOOL|DATA|INT|TSK)-\d{2,}$")
_TASK_ID_PATTERN = re.compile(r"^[A-Z]+-[A-Z0-9]+-\d{4}-\d{3,}$")
_MIN_INSTRUCTION_WORDS = 50

class InstructionStatic(ProgrammaticLayer):
    layer_name = "instruction_static"
    stage = "instruction"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "instruction_present_min_words",
        "task_toml_schema_valid",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.instruction_text is None and not inputs.task_toml_data:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md and task.toml both absent",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        out: list[CheckResult] = []
        out.append(self._instruction_present(inputs))
        out.append(self._task_toml_schema(inputs))
        out.append(self._task_id_format(inputs))
        out.append(self._domain_valid(inputs))
        out.append(self._task_type_valid(inputs))
        out.append(self._tags_valid(inputs))
        out.append(self._tags_complete(inputs))
        out.append(self._instruction_no_environment_data(inputs))
        return out

    def _instruction_present(self, inputs: TaskInputs) -> CheckResult:
        if inputs.instruction_text is None:
            return CheckResult(
                name="instruction_present_min_words",
                passed=False,
                detail="instruction.md absent",
            )
        word_count = len(inputs.instruction_text.split())
        if word_count < _MIN_INSTRUCTION_WORDS:
            return CheckResult(
                name="instruction_present_min_words",
                passed=False,
                detail=f"instruction.md has {word_count} words (min {_MIN_INSTRUCTION_WORDS})",
            )
        return CheckResult(
            name="instruction_present_min_words",
            passed=True,
            detail=f"{word_count} words",
        )

    def _task_toml_schema(self, inputs: TaskInputs) -> CheckResult:
        toml = inputs.task_toml_data
        if not toml:
            return CheckResult(
                name="task_toml_schema_valid",
                passed=False,
                detail="task.toml absent or empty",
            )
        missing_sections = [s for s in ("task", "metadata") if s not in toml]
        if missing_sections:
            return CheckResult(
                name="task_toml_schema_valid",
                passed=False,
                detail=f"missing top-level section(s): {', '.join(missing_sections)}",
            )
        meta = toml.get("metadata") or {}
        missing_meta = [
            k for k in ("task_id", "domain", "level", "task_type", "tags")
            if k not in meta
        ]
        type_issues: list[str] = []
        if not isinstance(meta.get("level"), int):
            type_issues.append(f"metadata.level should be int, got {type(meta.get('level')).__name__}")
        if not isinstance(meta.get("tags"), list):
            type_issues.append(f"metadata.tags should be list, got {type(meta.get('tags')).__name__}")
        problems = []
        if missing_meta:
            problems.append(f"missing metadata key(s): {', '.join(missing_meta)}")
        problems.extend(type_issues)
        if problems:
            return CheckResult(
                name="task_toml_schema_valid",
                passed=False,
                detail="; ".join(problems),
            )
        return CheckResult(
            name="task_toml_schema_valid",
            passed=True,
        )

    def _task_id_format(self, inputs: TaskInputs) -> CheckResult:
        task_id = (inputs.task_toml_data.get("metadata") or {}).get("task_id")
        if task_id is None:
            return CheckResult(
                name="task_id_format",
                passed=False,
                detail="metadata.task_id missing",
            )
        if not isinstance(task_id, str) or not _TASK_ID_PATTERN.match(task_id):
            return CheckResult(
                name="task_id_format",
                passed=False,
                detail=(
                    f"task_id {task_id!r} does not match "
                    "DOMAIN-TYPE-YEAR-NUMBER (e.g. BIO-E2E-2026-001)"
                ),
            )
        return CheckResult(name="task_id_format", passed=True, detail=task_id)

    def _domain_valid(self, inputs: TaskInputs) -> CheckResult:
        domain = (inputs.task_toml_data.get("metadata") or {}).get("domain")
        if domain is None:
            return CheckResult(
                name="domain_in_valid_set",
                passed=False,
                detail="metadata.domain missing",
            )
        if domain not in _VALID_DOMAINS:
            return CheckResult(
                name="domain_in_valid_set",
                passed=False,
                detail=(
                    f"domain {domain!r} not in valid set "
                    f"(SCI-01..SCI-13, case-sensitive)"
                ),
            )
        return CheckResult(name="domain_in_valid_set", passed=True, detail=domain)

    def _task_type_valid(self, inputs: TaskInputs) -> CheckResult:
        tt = (inputs.task_toml_data.get("metadata") or {}).get("task_type")
        if tt is None:
            return CheckResult(
                name="task_type_in_valid_set",
                passed=False,
                detail="metadata.task_type missing",
            )
        if tt not in _VALID_TASK_TYPES:
            return CheckResult(
                name="task_type_in_valid_set",
                passed=False,
                detail=f"task_type {tt!r} not in valid set: {sorted(_VALID_TASK_TYPES)}",
            )
        return CheckResult(name="task_type_in_valid_set", passed=True, detail=tt)

    def _tags_valid(self, inputs: TaskInputs) -> CheckResult:
        tags = (inputs.task_toml_data.get("metadata") or {}).get("tags") or []
        if not isinstance(tags, list):
            return CheckResult(
                name="tags_reference_valid_secondary",
                passed=False,
                detail="metadata.tags is not a list",
            )
        bad = [t for t in tags if not (isinstance(t, str) and _TAG_PATTERN.match(t))]
        if bad:
            return CheckResult(
                name="tags_reference_valid_secondary",
                passed=False,
                detail=f"{len(bad)} tag(s) not matching FAMILY-NN pattern: {bad[:5]}",
            )
        return CheckResult(
            name="tags_reference_valid_secondary",
            passed=True,
            detail=f"{len(tags)} tags",
        )

    def _tags_complete(self, inputs: TaskInputs) -> CheckResult:
        tags = (inputs.task_toml_data.get("metadata") or {}).get("tags") or []
        if not isinstance(tags, list):
            return CheckResult(
                name="tags_composition_complete",
                passed=False,
                detail="metadata.tags is not a list",
            )
        families_present = {
            t.split("-", 1)[0] for t in tags
            if isinstance(t, str) and "-" in t
        }
        missing = [f for f in _TAG_FAMILIES if f not in families_present]
        if missing:
            return CheckResult(
                name="tags_composition_complete",
                passed=False,
                detail=f"missing tag family/families: {', '.join(missing)}",
            )
        return CheckResult(
            name="tags_composition_complete",
            passed=True,
            detail=f"all {len(_TAG_FAMILIES)} families present",
        )

    def _instruction_no_environment_data(self, inputs: TaskInputs) -> CheckResult:
        if inputs.instruction_text is None:
            return CheckResult(
                name="instruction_no_environment_data",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        hits = [
            (i + 1, line)
            for i, line in enumerate(inputs.instruction_text.splitlines())
            if "environment/data" in line
        ]
        if hits:
            return CheckResult(
                name="instruction_no_environment_data",
                passed=False,
                detail=f"instruction.md references `environment/data/` on {len(hits)} line(s)",
                expanded="\n".join(f"  line {n}: {line.strip()}" for n, line in hits[:10]),
            )
        return CheckResult(name="instruction_no_environment_data", passed=True)
