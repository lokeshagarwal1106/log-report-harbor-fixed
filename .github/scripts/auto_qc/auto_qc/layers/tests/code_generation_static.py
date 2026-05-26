from __future__ import annotations

import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_REQUIRED_IMPLEMENTATION_FIELDS = (
    "module_path",
    "entry_points",
)
_HARNESS_BOILERPLATE_PATTERNS = (
    r"\bmkdir\s+-p\b",
    r"\bcat\s+>\s*/home/agent/results",
    r"\becho\s+.+>\s*/home/agent/results",
    r"\bcreate\s+the\s+results\s+directory\b",
    r"\bwrite\s+(?:your\s+)?(?:output|file)s?\s+to\s+/home/agent/results",
)
# design.md is a hypothesis_validation deliverable; flag if listed as a path under results/.
_DESIGN_MD_PATH = re.compile(r"(?:/home/agent/)?results/design\.md", re.IGNORECASE)
_DESIGN_MD_WORD = re.compile(r"\bdesign\.md\b", re.IGNORECASE)


class CodeGenerationStatic(ProgrammaticLayer):
    layer_name = "code_generation_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "code_gen_no_harness_boilerplate",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "code_generation":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not "
                    "'code_generation'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._no_harness_boilerplate(inputs),
            self._answer_json_implementation_fields(inputs),
            self._no_design_md_requirement(inputs),
            self._solve_py_present(inputs),
        ]

    def _no_harness_boilerplate(self, inputs: TaskInputs) -> CheckResult:
        text = inputs.instruction_text or ""
        if not text:
            return CheckResult(
                name="code_gen_no_harness_boilerplate",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        hits = [
            pat for pat in _HARNESS_BOILERPLATE_PATTERNS
            if re.search(pat, text, re.IGNORECASE)
        ]
        if hits:
            return CheckResult(
                name="code_gen_no_harness_boilerplate",
                passed=False,
                detail=(
                    f"instruction.md contains {len(hits)} harness/file-writing "
                    f"boilerplate pattern(s); difficulty must come from the "
                    "scientific implementation, not from harness mechanics"
                ),
                expanded="\n".join(hits),
                fix=(
                    "Remove shell/file-writing boilerplate from instruction.md. "
                    "Per the spec: do not include `mkdir -p`, `echo ... > /home/agent/results/...`, "
                    "or any other instructions that teach the agent how to operate the harness. "
                    "Describe the scientific deliverables and the code contract; the harness handles file plumbing."
                ),
            )
        return CheckResult(
            name="code_gen_no_harness_boilerplate",
            passed=True,
            detail="no harness/file-writing boilerplate patterns found",
        )

    def _answer_json_implementation_fields(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        declared_keys = set(schema.get("answer_json_keys") or [])
        schema_text = repr(schema)
        missing = [
            f for f in _REQUIRED_IMPLEMENTATION_FIELDS
            if f not in declared_keys and f not in schema_text
        ]
        if missing:
            return CheckResult(
                name="code_gen_answer_json_implementation_fields",
                passed=False,
                detail=(
                    f"task.toml [expected_output] schema missing canonical "
                    f"implementation field(s): {', '.join(missing)}"
                ),
                fix=(
                    "Add the missing field(s) to `answer_json_keys` under [expected_output.schema] in task.toml. "
                    f"code_generation tasks must declare at least: {', '.join(_REQUIRED_IMPLEMENTATION_FIELDS)}. "
                    "These let verifier import the submitted module and call the documented entry points. "
                    "Also mention them in instruction.md so the agent knows to populate answer.json."
                ),
            )
        return CheckResult(
            name="code_gen_answer_json_implementation_fields",
            passed=True,
            detail=f"all {len(_REQUIRED_IMPLEMENTATION_FIELDS)} canonical implementation fields declared",
        )

    def _no_design_md_requirement(self, inputs: TaskInputs) -> CheckResult:
        text = inputs.instruction_text or ""
        if not text:
            return CheckResult(
                name="code_gen_no_design_md_requirement",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        # Strong signal: results/design.md (or /home/agent/results/design.md) listed as a path.
        # Weak signal: bare "design.md" near a deliverables marker — scan all occurrences so
        # cross-type comparative prose doesn't shadow a later real requirement.
        if _DESIGN_MD_PATH.search(text):
            return self._design_md_failure(detail="instruction.md lists results/design.md as a path")
        lower = text.lower()
        neg_markers = ("unlike", "instead of", "not require", "no design.md")
        req_markers = ("deliverable", "required", "must produce", "must write", "write a")
        for m in _DESIGN_MD_WORD.finditer(lower):
            idx = m.start()
            window = lower[max(0, idx - 200): idx + 200]
            if any(neg in window for neg in neg_markers):
                continue
            if any(req in window for req in req_markers):
                return self._design_md_failure(
                    detail="instruction.md appears to require design.md as a deliverable"
                )
        return CheckResult(
            name="code_gen_no_design_md_requirement",
            passed=True,
            detail="design.md not required as a deliverable (correct for code_generation)",
        )

    @staticmethod
    def _design_md_failure(detail: str) -> CheckResult:
        return CheckResult(
            name="code_gen_no_design_md_requirement",
            passed=False,
            detail=f"{detail}; per spec this belongs to hypothesis_validation only",
            fix=(
                "Remove the design.md requirement from instruction.md — that artifact belongs to "
                "hypothesis_validation. code_generation deliverables: results/code/, results/tests/, "
                "results/report.md, results/answer.json. If a design artifact is genuinely needed, "
                "reconsider classifying the task as hypothesis_validation."
            ),
        )

    def _solve_py_present(self, inputs: TaskInputs) -> CheckResult:
        solve_py = inputs.solution_files.get("solution/solve.py")
        if solve_py is None:
            return CheckResult(
                name="code_gen_solve_py_present",
                passed=False,
                detail="solution/solve.py absent — no reference implementation for hidden tests",
                fix=(
                    "Create solution/solve.py containing the deterministic reference implementation. "
                    "code_generation tasks require a runnable reference solution so hidden tests can "
                    "compare submitted outputs against known-correct outputs. The reference must use "
                    "the same exact public API (module path, function signatures) declared in instruction.md."
                ),
            )
        return CheckResult(
            name="code_gen_solve_py_present",
            passed=True,
            detail=f"solution/solve.py present ({len(solve_py)} chars)",
        )
