from __future__ import annotations

import json

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_REQUIRED_BUG_FIELDS = (
    "bug_file",
    "bug_type",
    "root_cause_summary",
    "changed_files",
    "fixed",
)

_VALID_BUG_TYPES = frozenset({
    "indexing", "orientation", "unit_conversion",
    "statistical_formula", "parser", "sparse_access",
    "numerical_stability", "data_alignment", "other",
})

# Common names experts use for the broken project sub-dir.
_BROKEN_PROJECT_NAMES = (
    "broken_project", "broken-project",
    "broken_pipeline", "broken-pipeline",
    "broken_package", "broken-package",
    "broken_code", "broken-code",
    "broken",
)

class ErrorDiagnosisStatic(ProgrammaticLayer):
    layer_name = "error_diagnosis_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "error_diag_broken_project_present",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "error_diagnosis":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not 'error_diagnosis'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._broken_project_present(inputs),
            self._answer_json_bug_fields(inputs),
            self._bug_type_enum_valid(inputs),
        ]

    def _broken_project_present(self, inputs: TaskInputs) -> CheckResult:
        # A "broken project" lives under data/ as a sub-directory whose
        data_dirs = {
            p.split("/")[1] for p in inputs.data_inventory
            if p.startswith("data/") and "/" in p[len("data/"):]
        }
        present = sorted(d for d in data_dirs if d.lower() in _BROKEN_PROJECT_NAMES)
        if not present:
            return CheckResult(
                name="error_diag_broken_project_present",
                passed=False,
                detail=(
                    "no `data/broken_project/` (or equivalent: "
                    f"{', '.join(_BROKEN_PROJECT_NAMES[:4])}, ...) found"
                ),
            )
        return CheckResult(
            name="error_diag_broken_project_present",
            passed=True,
            detail=f"broken project dir(s): {', '.join(present)}",
        )

    def _answer_json_bug_fields(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        declared_keys = set(schema.get("answer_json_keys") or [])
        schema_text = repr(schema)
        missing = [
            f for f in _REQUIRED_BUG_FIELDS
            if f not in declared_keys and f not in schema_text
        ]
        if missing:
            return CheckResult(
                name="error_diag_answer_json_bug_fields",
                passed=False,
                detail=(
                    f"task.toml [expected_output] schema missing canonical bug "
                    f"field(s): {', '.join(missing)}"
                ),
            )
        return CheckResult(
            name="error_diag_answer_json_bug_fields",
            passed=True,
            detail=f"all {len(_REQUIRED_BUG_FIELDS)} canonical bug fields declared",
        )

    def _bug_type_enum_valid(self, inputs: TaskInputs) -> CheckResult:
        answer_path = inputs.task_dir / "solution" / "answer.json"
        if not answer_path.is_file():
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=True,
                detail="solution/answer.json absent (vacuous)",
            )
        try:
            answer = json.loads(answer_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=False,
                detail=f"solution/answer.json parse error: {exc.msg}",
            )
        if not isinstance(answer, dict):
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=False,
                detail="solution/answer.json is not a JSON object",
            )
        if "bug_type" not in answer:
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=True,
                detail="solution/answer.json has no bug_type field (vacuous)",
            )
        bug_type = answer["bug_type"]
        if bug_type not in _VALID_BUG_TYPES:
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=False,
                detail=(
                    f"solution/answer.json bug_type={bug_type!r} not in canonical "
                    f"enum: {sorted(_VALID_BUG_TYPES)}"
                ),
            )
        return CheckResult(
            name="error_diag_bug_type_enum_valid",
            passed=True,
            detail=f"bug_type={bug_type!r} is canonical",
        )
