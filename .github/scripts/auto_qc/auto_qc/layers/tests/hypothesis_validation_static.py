from __future__ import annotations

import re

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_REQUIRED_VERDICT_FIELDS = (
    "hypothesis_verdict",
)
# Strong signals that the controlled vocab is being declared. Bare "supported" is
# excluded — it false-fires on ordinary prose ("Python is supported", etc.).
_VERDICT_SIGNALS = ("not_supported", "inconclusive", "partially_supported")
_DESIGN_MD_PATTERN = re.compile(r"\bdesign\.md\b", re.IGNORECASE)


class HypothesisValidationStatic(ProgrammaticLayer):
    layer_name = "hypothesis_validation_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "hyp_val_design_md_required_in_instruction",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "hypothesis_validation":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not "
                    "'hypothesis_validation'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._design_md_required_in_instruction(inputs),
            self._answer_json_verdict_field(inputs),
            self._controlled_vocab_documented(inputs),
            self._solve_py_present(inputs),
        ]

    def _design_md_required_in_instruction(self, inputs: TaskInputs) -> CheckResult:
        text = inputs.instruction_text or ""
        if not text:
            return CheckResult(
                name="hyp_val_design_md_required_in_instruction",
                passed=False,
                detail="instruction.md absent — can't verify design.md requirement",
                fix=(
                    "Create instruction.md and explicitly require results/design.md as a deliverable. "
                    "hypothesis_validation tasks must mandate design.md as a lightweight pre-registration "
                    "artifact containing the hypothesis, variables, controls, validation method, "
                    "primary metric, decision rule, and known limitations."
                ),
            )
        if not _DESIGN_MD_PATTERN.search(text):
            return CheckResult(
                name="hyp_val_design_md_required_in_instruction",
                passed=False,
                detail=(
                    "instruction.md does not mention design.md; "
                    "hypothesis_validation tasks must mandate this pre-registration artifact"
                ),
                fix=(
                    "Add a deliverable line to instruction.md mandating results/design.md. Recommended: "
                    "'/home/agent/results/design.md — A lightweight pre-registration document with the "
                    "hypothesis, variables or controls, validation method, primary metric, decision rule, "
                    "uncertainty or sensitivity plan, and known limitations.'"
                ),
            )
        return CheckResult(
            name="hyp_val_design_md_required_in_instruction",
            passed=True,
            detail="instruction.md references design.md",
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
                name="hyp_val_answer_json_verdict_field",
                passed=False,
                detail=(
                    f"task.toml [expected_output] schema missing canonical "
                    f"verdict field(s): {', '.join(missing)}"
                ),
                fix=(
                    "Add the missing field(s) to `answer_json_keys` under [expected_output.schema] in task.toml. "
                    f"hypothesis_validation tasks must declare: {', '.join(_REQUIRED_VERDICT_FIELDS)}. "
                    "This field carries the controlled-vocabulary verdict (supported / not_supported / "
                    "inconclusive / partially_supported) tied to the decision rule."
                ),
            )
        return CheckResult(
            name="hyp_val_answer_json_verdict_field",
            passed=True,
            detail="hypothesis_verdict field declared",
        )

    def _controlled_vocab_documented(self, inputs: TaskInputs) -> CheckResult:
        text = (inputs.instruction_text or "").lower()
        if not text:
            return CheckResult(
                name="hyp_val_controlled_vocab_documented",
                passed=True,
                detail="instruction.md absent (deferred to upstream check)",
            )
        hits = [v for v in _VERDICT_SIGNALS if v in text]
        if len(hits) < 2:
            return CheckResult(
                name="hyp_val_controlled_vocab_documented",
                passed=False,
                detail=(
                    f"instruction.md mentions {len(hits)} of {len(_VERDICT_SIGNALS)} "
                    "distinctive verdict values; expected at least 2"
                ),
                fix=(
                    "Document the controlled verdict vocabulary in instruction.md. Specify that the "
                    "agent must use one of: `supported`, `not_supported`, `inconclusive`, or "
                    "`partially_supported`. Without this, the agent may invent a task-specific vocabulary "
                    "that breaks downstream comparison."
                ),
            )
        return CheckResult(
            name="hyp_val_controlled_vocab_documented",
            passed=True,
            detail=f"distinctive vocab values present: {', '.join(sorted(hits))}",
        )

    def _solve_py_present(self, inputs: TaskInputs) -> CheckResult:
        solve_py = inputs.solution_files.get("solution/solve.py")
        if solve_py is None:
            return CheckResult(
                name="hyp_val_solve_py_present",
                passed=False,
                detail="solution/solve.py absent — no reference validation pipeline",
                fix=(
                    "Create solution/solve.py containing the deterministic reference validation. "
                    "It should load provided data, run the reference simulation/audit/analysis, "
                    "compute key metrics, generate required figures, and write design.md / report.md / "
                    "answer.json. Keep seeds fixed where stochastic simulation is used."
                ),
            )
        return CheckResult(
            name="hyp_val_solve_py_present",
            passed=True,
            detail=f"solution/solve.py present ({len(solve_py)} chars)",
        )
