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


class ErrorDiagnosisStatic(ProgrammaticLayer):
    layer_name = "error_diagnosis_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "error_diag_data_has_subdirectory",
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
            self._data_has_subdirectory(inputs),
            self._answer_json_bug_fields(inputs),
            self._bug_type_enum_valid(inputs),
        ]

    def _data_has_subdirectory(self, inputs: TaskInputs) -> CheckResult:
        # Per spec (project.md:4301, task-specific/error-diagnosis.md:61) an
        # error_diagnosis task must ship a broken project under data/ — the
        # canonical name is broken_project/, but the spec allows "an equivalent
        # clearly named local path". Naming clarity is a judgment call left to
        # human review; here we only verify that at least one subdirectory
        # exists under data/ so the agent has something to debug.
        data_dirs = {
            p.split("/")[1] for p in inputs.data_inventory
            if p.startswith("data/") and "/" in p[len("data/"):]
        }
        if not data_dirs:
            return CheckResult(
                name="error_diag_data_has_subdirectory",
                passed=False,
                detail="no subdirectory under data/ — error_diagnosis needs a broken project to debug",
                fix=(
                    "Create a subdirectory under data/ containing the deliberately-broken source "
                    "files the agent must diagnose. Canonical name per spec is `data/broken_project/`, "
                    "but any clearly named local path is accepted (e.g. `data/buggy_pipeline/`, "
                    "`data/legacy_codebase/`). Without this directory the agent has nothing to debug."
                ),
            )
        return CheckResult(
            name="error_diag_data_has_subdirectory",
            passed=True,
            detail=f"data/ contains {len(data_dirs)} subdirectory(ies): {', '.join(sorted(data_dirs))}",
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
                fix=(
                    "Add the missing field(s) to the `answer_json_keys` list under "
                    "[expected_output.schema] in task.toml. "
                    f"All error_diagnosis tasks must declare: {', '.join(_REQUIRED_BUG_FIELDS)}. "
                    "These keys are what the verifier checks in the agent's answer.json. "
                    "Also make sure the same keys appear in instruction.md so the agent knows to produce them."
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
                fix=(
                    "Fix the JSON syntax error in solution/answer.json. "
                    "Run `python -m json.tool solution/answer.json` locally to locate the exact line. "
                    "Common causes: trailing commas, unquoted keys, or mismatched brackets."
                ),
            )
        if not isinstance(answer, dict):
            return CheckResult(
                name="error_diag_bug_type_enum_valid",
                passed=False,
                detail="solution/answer.json is not a JSON object",
                fix=(
                    "Rewrite solution/answer.json so the top-level value is a JSON object `{}`, not "
                    "an array or primitive. The verifier expects `answer[\"bug_type\"]` and similar key look-ups."
                ),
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
                fix=(
                    f"Change `bug_type` in solution/answer.json to one of the canonical values: "
                    f"{sorted(_VALID_BUG_TYPES)}. "
                    f"The current value {bug_type!r} is not in the enum. "
                    "Pick the best-matching canonical type; use `\"other\"` only if none of the specific types apply."
                ),
            )
        return CheckResult(
            name="error_diag_bug_type_enum_valid",
            passed=True,
            detail=f"bug_type={bug_type!r} is canonical",
        )
