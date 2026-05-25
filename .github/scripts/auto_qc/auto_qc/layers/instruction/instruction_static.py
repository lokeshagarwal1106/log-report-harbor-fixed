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
# Accepts both project.md examples: "BIO-E2E-2026-001" (line 3234) and
# "SCI05-HYP-2026-003" (line 1045 — no hyphen between letters and digits).
_TASK_ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*-[A-Z0-9]+-\d{4}-\d{3,}$")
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
                fix="Create tasks/<task_name>/instruction.md. This is the prompt the agent sees; without it no task can be evaluated.",
            )
        word_count = len(inputs.instruction_text.split())
        if word_count < _MIN_INSTRUCTION_WORDS:
            return CheckResult(
                name="instruction_present_min_words",
                passed=False,
                detail=f"instruction.md has {word_count} words (min {_MIN_INSTRUCTION_WORDS})",
                fix=(
                    f"Expand instruction.md to at least {_MIN_INSTRUCTION_WORDS} words. "
                    "The instruction must give the agent enough context to understand the scientific goal, "
                    "describe the expected outputs (files, keys, format), and specify any constraints. "
                    "A thin stub instruction produces ambiguous agent behaviour and poor evaluation signal."
                ),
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
                fix=(
                    "Create tasks/<task_name>/task.toml with at minimum:\n"
                    "    [task]\n"
                    "    # task-level fields\n\n"
                    "    [metadata]\n"
                    "    task_id = \"DOMAIN-TYPE-YEAR-NNN\"\n"
                    "    domain  = \"SCI-01\"\n"
                    "    level   = 2\n"
                    "    task_type = \"end_to_end\"\n"
                    "    tags    = [\"COG-01\", \"TOOL-01\", \"DATA-01\", \"INT-01\", \"TSK-01\"]\n"
                    "task.toml is the authoritative metadata record and is required for CI to process the task."
                ),
            )
        missing_sections = [s for s in ("task", "metadata") if s not in toml]
        if missing_sections:
            return CheckResult(
                name="task_toml_schema_valid",
                passed=False,
                detail=f"missing top-level section(s): {', '.join(missing_sections)}",
                fix=(
                    "Add the missing top-level TOML section(s) to task.toml. "
                    "Both `[task]` and `[metadata]` are required. "
                    "Check that the section header spelling exactly matches (case-sensitive)."
                ),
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
                fix=(
                    "Fix the listed metadata field(s) in task.toml [metadata]. "
                    "All of task_id, domain, level, task_type, and tags are required. "
                    "`level` must be an integer (not a string), and `tags` must be a TOML array. "
                    "Example: `level = 2` and `tags = [\"COG-01\", \"TOOL-02\"]`."
                ),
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
                fix=(
                    "Add `task_id` to task.toml [metadata]. "
                    "The format is DOMAIN-TYPE-YEAR-NUMBER, e.g. `task_id = \"BIO-E2E-2026-001\"`. "
                    "Coordinate with your team lead to pick a unique number within the year."
                ),
            )
        if not isinstance(task_id, str) or not _TASK_ID_PATTERN.match(task_id):
            return CheckResult(
                name="task_id_format",
                passed=False,
                detail=(
                    f"task_id {task_id!r} does not match "
                    "DOMAIN-TYPE-YEAR-NUMBER (e.g. BIO-E2E-2026-001)"
                ),
                fix=(
                    "Fix `task_id` in task.toml [metadata] to match the pattern "
                    "DOMAIN-TYPE-YEAR-NUMBER where DOMAIN is two-to-four uppercase letters, "
                    "TYPE is an uppercase abbreviation, YEAR is four digits, and NUMBER is "
                    "three or more digits. Example: `task_id = \"BIO-E2E-2026-001\"`."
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
                fix=(
                    "Add `domain` to task.toml [metadata]. "
                    "Valid values are SCI-01 through SCI-13 (case-sensitive). "
                    "Example: `domain = \"SCI-04\"`."
                ),
            )
        if domain not in _VALID_DOMAINS:
            return CheckResult(
                name="domain_in_valid_set",
                passed=False,
                detail=(
                    f"domain {domain!r} not in valid set "
                    f"(SCI-01..SCI-13, case-sensitive)"
                ),
                fix=(
                    f"Replace `domain = {domain!r}` in task.toml [metadata] with one of the "
                    "13 valid identifiers: SCI-01 through SCI-13. "
                    "The value is case-sensitive — use uppercase SCI-XX exactly."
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
                fix=(
                    "Add `task_type` to task.toml [metadata]. "
                    f"Valid values: {sorted(_VALID_TASK_TYPES)}. "
                    "Example: `task_type = \"end_to_end\"`."
                ),
            )
        if tt not in _VALID_TASK_TYPES:
            return CheckResult(
                name="task_type_in_valid_set",
                passed=False,
                detail=f"task_type {tt!r} not in valid set: {sorted(_VALID_TASK_TYPES)}",
                fix=(
                    f"Replace `task_type = {tt!r}` in task.toml [metadata] with one of the "
                    f"valid values: {sorted(_VALID_TASK_TYPES)}. "
                    "The value must match exactly (lowercase, underscores)."
                ),
            )
        return CheckResult(name="task_type_in_valid_set", passed=True, detail=tt)

    def _tags_valid(self, inputs: TaskInputs) -> CheckResult:
        tags = (inputs.task_toml_data.get("metadata") or {}).get("tags") or []
        if not isinstance(tags, list):
            return CheckResult(
                name="tags_reference_valid_secondary",
                passed=False,
                detail="metadata.tags is not a list",
                fix=(
                    "Change `tags` in task.toml [metadata] to a TOML array. "
                    "Example: `tags = [\"COG-01\", \"TOOL-02\", \"DATA-01\", \"INT-01\", \"TSK-03\"]`."
                ),
            )
        bad = [t for t in tags if not (isinstance(t, str) and _TAG_PATTERN.match(t))]
        if bad:
            return CheckResult(
                name="tags_reference_valid_secondary",
                passed=False,
                detail=f"{len(bad)} tag(s) not matching FAMILY-NN pattern: {bad[:5]}",
                fix=(
                    "Fix the malformed tag(s) listed above in task.toml [metadata] tags. "
                    "Each tag must match the pattern FAMILY-NN where FAMILY is one of "
                    f"{list(_TAG_FAMILIES)} and NN is two or more digits. "
                    "Example: `\"COG-01\"`, `\"TOOL-12\"`. Remove or correct any tags that don't match."
                ),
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
                fix=(
                    "Change `tags` in task.toml [metadata] to a TOML array. "
                    "Example: `tags = [\"COG-01\", \"TOOL-02\", \"DATA-01\", \"INT-01\", \"TSK-03\"]`."
                ),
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
                fix=(
                    f"Add at least one tag from each missing family to task.toml [metadata] tags. "
                    f"All five families are required: {list(_TAG_FAMILIES)}. "
                    "Each tag looks like FAMILY-NN (e.g. `\"INT-01\"`). "
                    "Consult the tag taxonomy doc to pick the most appropriate code per family."
                ),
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
                fix=(
                    "Rewrite the line(s) in instruction.md that mention `environment/data/` to reference "
                    "`/home/agent/data/` instead — that's the path the agent sees at runtime. "
                    "Per project spec, environment/data/ must not exist at all; the canonical data "
                    "location is tasks/<task>/data/ (bind-mounted to /home/agent/data/)."
                ),
            )
        return CheckResult(name="instruction_no_environment_data", passed=True)
