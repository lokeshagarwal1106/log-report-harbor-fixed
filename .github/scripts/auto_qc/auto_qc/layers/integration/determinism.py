from __future__ import annotations

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

class Determinism(ProgrammaticLayer):
    layer_name = "determinism"
    stage = "integration"
    execution_phase = 3

    n_runs: int = 2
    critical_checks: frozenset[str] = frozenset({"answer_json_within_tolerance"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.solution_inventory:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="solution/ absent",
            )
        return Applies(
            Applicability.WAITING_ON,
            reason="handled by .github/workflows/determinism-check.yml (cohabit)",
        )

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        raise NotImplementedError(
            "determinism: handled by .github/workflows/determinism-check.yml"
        )
