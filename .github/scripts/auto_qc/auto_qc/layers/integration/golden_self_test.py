from __future__ import annotations

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

class GoldenSelfTest(ProgrammaticLayer):
    layer_name = "golden_self_test"
    stage = "integration"
    execution_phase = 3

    threshold: float = 0.9
    critical_checks: frozenset[str] = frozenset({"reward_above_threshold"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.solution_inventory or not inputs.tests_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="solution/ or tests/ absent",
            )
        return Applies(
            Applicability.WAITING_ON,
            reason="handled by .github/workflows/golden-self-test.yml (cohabit)",
        )

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        # Unreachable: applicability() always returns WAITING_ON.
        raise NotImplementedError(
            "golden_self_test: handled by .github/workflows/golden-self-test.yml"
        )
