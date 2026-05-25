from __future__ import annotations

from pathlib import Path

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

# Tracked models (in eval-baseline.yml matrix). Update if matrix changes.
_TRACKED_MODELS = ("codex/gpt-5", "claude-code/sonnet")

class CalibrationBand(ProgrammaticLayer):
    layer_name = "calibration_band"
    stage = "integration"
    execution_phase = 3

    band_low: float = 0.35
    band_high: float = 0.65
    critical_checks: frozenset[str] = frozenset({"calibration_within_band"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        eval_dir = inputs.task_dir / "eval"
        if not eval_dir.is_dir():
            return Applies(
                Applicability.WAITING_ON,
                reason="needs eval-baseline (~2 hr); no eval/ artifact yet",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        per_model: dict[str, float | str] = {}
        for model in _TRACKED_MODELS:
            reward_path = inputs.task_dir / "eval" / model / "reward.txt"
            if not reward_path.is_file():
                per_model[model] = "missing"
                continue
            try:
                reward = float(reward_path.read_text(encoding="utf-8").strip().splitlines()[0])
            except (ValueError, IndexError) as exc:
                per_model[model] = f"unparseable: {exc!r}"
                continue
            per_model[model] = reward

        out_of_band: list[str] = []
        missing: list[str] = []
        for model, reward in per_model.items():
            if isinstance(reward, str):
                missing.append(f"{model}: {reward}")
                continue
            if not (self.band_low <= reward <= self.band_high):
                out_of_band.append(
                    f"{model}: {reward:.3f} (outside [{self.band_low}, {self.band_high}])"
                )

        if missing or out_of_band:
            problems = missing + out_of_band
            return [CheckResult(
                name="calibration_within_band",
                passed=False,
                detail=f"{len(problems)} model(s) failing calibration",
                expanded="\n".join(problems),
                fix=(
                    f"The task's difficulty must be calibrated so both tracked models score between "
                    f"{self.band_low} and {self.band_high}. "
                    "If a model scores too low, simplify the task (reduce scope, add hints in the instruction, "
                    "or narrow the required output). "
                    "If a model scores too high, increase difficulty (add constraints, require deeper analysis, "
                    "or add adversarial elements). "
                    "Re-run the eval baseline after adjustments to confirm the band is met."
                ),
            )]
        return [CheckResult(
            name="calibration_within_band",
            passed=True,
            detail=" | ".join(
                f"{m}={r:.3f}" for m, r in per_model.items() if isinstance(r, float)
            ),
        )]
