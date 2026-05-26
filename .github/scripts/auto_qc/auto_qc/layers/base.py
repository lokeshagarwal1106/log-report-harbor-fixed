from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from ..inputs import TaskInputs
from ..llm import complete, complete_async
from ..scoring import Verdict, compute_verdict

Stage = Literal[
    "sourcing", "instruction", "environment", "solution", "tests", "integration"
]
ExecutionPhase = Literal[1, 2, 3, 4]

class Applicability(str, Enum):
    DISPATCHES = "dispatches"
    HIDDEN = "hidden"
    NOT_YET_AUTHORED = "not_yet_authored"
    WAITING_ON = "waiting_on"

@dataclass(frozen=True)
class Applies:
    state: Applicability
    reason: str = ""

@dataclass(frozen=True)
class DimensionScore:
    id: str
    score: int
    rationale: str
    critical: bool

@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str = ""
    expanded: str = ""
    # Short actionable remediation rendered as "Fix:" under failing checks.
    # Populate for every passed=False site so writers know what to change.
    fix: str = ""

@dataclass
class LayerResult:
    task_dir: str
    layer_name: str
    stage: Stage
    execution_phase: ExecutionPhase
    applicability: Applicability = Applicability.DISPATCHES
    applicability_reason: str = ""
    verdict: Verdict = "ERROR"
    mean_score: float = 0.0
    dimensions: list[DimensionScore] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    notes: str = ""
    error: str | None = None
    raw_response: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["dimensions"] = [asdict(d) for d in self.dimensions]
        out["checks"] = [asdict(c) for c in self.checks]
        out["applicability"] = self.applicability.value
        return out

class Layer(ABC):
    layer_name: str = ""
    stage: Stage = "instruction"
    execution_phase: ExecutionPhase = 1

    def applicability(self, inputs: TaskInputs) -> Applies:
        return Applies(Applicability.DISPATCHES)

    @abstractmethod
    def run(self, inputs: TaskInputs) -> LayerResult: ...

    def _new_result(self) -> LayerResult:
        return LayerResult(
            task_dir="",
            layer_name=self.layer_name,
            stage=self.stage,
            execution_phase=self.execution_phase,
        )

class ProgrammaticLayer(Layer):
    critical_checks: frozenset[str] = frozenset()

    @abstractmethod
    def check(self, inputs: TaskInputs) -> list[CheckResult]: ...

    def run(self, inputs: TaskInputs) -> LayerResult:
        result = self._new_result()
        result.task_dir = str(inputs.task_dir)
        try:
            checks = list(self.check(inputs))
            result.checks = checks
            result.verdict, result.mean_score = self._verdict(checks)
        except Exception as exc:
            result.verdict = "ERROR"
            result.error = f"{type(exc).__name__}: {exc}"
        return result

    def _verdict(self, checks: list[CheckResult]) -> tuple[Verdict, float]:
        if not checks:
            return "ERROR", 0.0
        passed = sum(1 for c in checks if c.passed)
        score = passed / len(checks) * 10.0
        if any((not c.passed) and c.name in self.critical_checks for c in checks):
            return "REJECT", score
        if passed < len(checks):
            return "NEEDS_REVIEW", score
        return "APPROVE", score

class LlmJudgeLayer(Layer):
    prompt_filename: str = ""
    dimension_ids: tuple[str, ...] = ()
    critical_dimensions: frozenset[str] = frozenset()
    prompt_root: Path = Path(__file__).resolve().parents[2] / "prompts"

    @abstractmethod
    def build_user_message(self, inputs: TaskInputs) -> str: ...

    @abstractmethod
    def parse_response(self, raw: str) -> list[DimensionScore]: ...

    def collect_images(self, inputs: TaskInputs) -> list[dict]:
        return []

    def prompt_path(self) -> Path:
        return self.prompt_root / self.stage / self.prompt_filename

    def load_system_prompt(self) -> str:
        path = self.prompt_path()
        if not path.is_file():
            raise FileNotFoundError(f"system prompt missing: {path}")
        return path.read_text(encoding="utf-8")

    # Rationale-compression thresholds (mirrors the renderer's failing-dim filter
    # so we never compress text the renderer will suppress).
    _COMPRESS_SCORE_CUTOFF: int = 7
    _COMPRESS_CHAR_THRESHOLD: int = 1200

    def _compress_dimensions(self, dims: list[DimensionScore]) -> list[DimensionScore]:
        """Sync compress: rebuild only the low-score, oversize dims."""
        from ..llm import compress_rationale
        out: list[DimensionScore] = []
        for d in dims:
            if (d.score < self._COMPRESS_SCORE_CUTOFF
                    and len(d.rationale or "") > self._COMPRESS_CHAR_THRESHOLD):
                new_rat = compress_rationale(d.rationale, max_chars=self._COMPRESS_CHAR_THRESHOLD)
                out.append(DimensionScore(
                    id=d.id, score=d.score, rationale=new_rat,
                    critical=d.critical,
                ))
            else:
                out.append(d)
        return out

    async def _compress_dimensions_async(self, dims: list[DimensionScore]) -> list[DimensionScore]:
        """Async-safe compress: parallelize per-dim LLM calls via asyncio.gather
        so one slow compress doesn't serialize the rest."""
        import asyncio
        from ..llm import compress_rationale_async
        targets: list[tuple[int, DimensionScore]] = [
            (i, d) for i, d in enumerate(dims)
            if d.score < self._COMPRESS_SCORE_CUTOFF
            and len(d.rationale or "") > self._COMPRESS_CHAR_THRESHOLD
        ]
        if not targets:
            return dims
        compressed = await asyncio.gather(*(
            compress_rationale_async(d.rationale, max_chars=self._COMPRESS_CHAR_THRESHOLD)
            for _, d in targets
        ))
        out = list(dims)
        for (i, _orig), new_rat in zip(targets, compressed):
            d = dims[i]
            out[i] = DimensionScore(
                id=d.id, score=d.score, rationale=new_rat, critical=d.critical,
            )
        return out

    def run(self, inputs: TaskInputs) -> LayerResult:
        result = self._new_result()
        result.task_dir = str(inputs.task_dir)
        try:
            raw = complete(
                system=self.load_system_prompt(),
                user=self.build_user_message(inputs),
                images=self.collect_images(inputs) or None,
            )
            result.raw_response = raw
            dims = self.parse_response(raw)
            result.dimensions = self._compress_dimensions(dims)
            result.verdict, result.mean_score = compute_verdict(result.dimensions)
        except Exception as exc:
            result.verdict = "ERROR"
            result.error = f"{type(exc).__name__}: {exc}"
        return result

    async def run_async(self, inputs: TaskInputs) -> LayerResult:
        result = self._new_result()
        result.task_dir = str(inputs.task_dir)
        try:
            raw = await complete_async(
                system=self.load_system_prompt(),
                user=self.build_user_message(inputs),
                images=self.collect_images(inputs) or None,
            )
            result.raw_response = raw
            dims = self.parse_response(raw)
            result.dimensions = await self._compress_dimensions_async(dims)
            result.verdict, result.mean_score = compute_verdict(result.dimensions)
        except Exception as exc:
            result.verdict = "ERROR"
            result.error = f"{type(exc).__name__}: {exc}"
        return result
