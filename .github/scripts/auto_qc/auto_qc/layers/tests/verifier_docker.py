from __future__ import annotations

import json
import tempfile
import uuid
from pathlib import Path

from ...docker_helper import (
    build_image,
    cleanup_image,
    docker_available,
    run_in_image,
)
from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

class VerifierDocker(ProgrammaticLayer):
    layer_name = "verifier_docker"
    stage = "tests"
    execution_phase = 2

    critical_checks: frozenset[str] = frozenset({"check_uses_output_runtime"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        has_any = any(
            p.startswith("tests/check_") or p == "tests/llm_judge.py"
            for p in inputs.tests_files
        )
        if not has_any:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="no tests/check_*.py or tests/llm_judge.py present",
            )
        if not (inputs.task_dir / "environment" / "Dockerfile").is_file():
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="environment/Dockerfile absent",
            )
        if not docker_available():
            return Applies(
                Applicability.WAITING_ON,
                reason="docker CLI not available on PATH",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        environment_dir = inputs.task_dir / "environment"
        tag = f"auto-qc-ver:{inputs.task_dir.name}-{uuid.uuid4().hex[:8]}"

        build = build_image(environment_dir, tag)
        if not build.ok:
            stub = CheckResult(
                name="check_uses_output_runtime",
                passed=False,
                detail=f"docker build failed (exit {build.exit_code})",
                expanded=(build.stderr or build.stdout)[-1500:],
                fix=(
                    "Fix the Docker build error shown above. Common causes: a misspelled package name "
                    "in a `pip install` or `apt-get install` line, a broken base-image tag, or a COPY "
                    "of a file that doesn't exist in the build context. "
                    "Run `docker build environment/` locally to reproduce and iterate quickly."
                ),
            )
            return [stub, *self._all_skipped(["llm_judge_missing_inputs",
                                              "llm_judge_malformed_response"])]
        try:
            out = []
            if "tests/check_programmatic.py" in inputs.tests_files:
                out.append(self._check_uses_output(inputs, tag))
            else:
                out.append(CheckResult(
                    name="check_uses_output_runtime",
                    passed=True,
                    detail="tests/check_programmatic.py absent (vacuous)",
                ))
            if "tests/llm_judge.py" in inputs.tests_files:
                out.append(self._llm_judge_missing(inputs, tag))
                out.append(self._llm_judge_malformed(inputs, tag))
            else:
                out.append(CheckResult(
                    name="llm_judge_missing_inputs",
                    passed=True,
                    detail="tests/llm_judge.py absent (vacuous)",
                ))
                out.append(CheckResult(
                    name="llm_judge_malformed_response",
                    passed=True,
                    detail="tests/llm_judge.py absent (vacuous)",
                ))
        finally:
            cleanup_image(tag)
        return out

    def _all_skipped(self, names: list[str]) -> list[CheckResult]:
        return [
            CheckResult(
                name=n,
                passed=False,
                detail="skipped — image build failed",
                fix="Fix the Docker build failure reported by `check_uses_output_runtime` above; these checks will re-run once the image builds successfully.",
            )
            for n in names
        ]

    def _check_uses_output(self, inputs: TaskInputs, tag: str) -> CheckResult:
        # Stage tests/ + an empty probe dir; assert nothing under
        host_tests = inputs.task_dir / "tests"
        with tempfile.TemporaryDirectory() as tmp_root:
            tmp = Path(tmp_root)
            probe_output = tmp / "probe_output"
            probe_output.mkdir()
            probe_result = tmp / "probe_result.json"
            probe_result.write_text("{}")

            probe = run_in_image(
                tag,
                [
                    "python", "/home/agent/tests/check_programmatic.py",
                    "--output", "/home/agent/probe_output",
                    "--result-file", "/home/agent/probe_result.json",
                ],
                mounts={
                    host_tests.resolve(): "/home/agent/tests",
                    probe_output.resolve(): "/home/agent/probe_output",
                    probe_result.resolve(): "/home/agent/probe_result.json",
                },
                timeout_sec=60,
            )
        ref_count = (probe.stderr.count("/home/agent/results")
                     + probe.stdout.count("/home/agent/results"))
        if ref_count > 0:
            return CheckResult(
                name="check_uses_output_runtime",
                passed=False,
                detail=(
                    f"check_programmatic.py references /home/agent/results "
                    f"{ref_count} time(s) at runtime when given --output elsewhere"
                ),
                expanded=(probe.stderr or probe.stdout)[-1000:],
                fix=(
                    "Replace every hardcoded `/home/agent/results` path in tests/check_programmatic.py "
                    "with `args.output` (or equivalent). The harness calls the script with "
                    "`--output <path>` and that path may differ from /home/agent/results during "
                    "re-verification runs. Hardcoding breaks re-verify. "
                    "Parse `--output` with argparse and use that variable throughout."
                ),
            )
        return CheckResult(
            name="check_uses_output_runtime",
            passed=True,
            detail="check_programmatic.py honors --output (no /home/agent/results reads)",
        )

    def _llm_judge_missing(self, inputs: TaskInputs, tag: str) -> CheckResult:
        host_tests = inputs.task_dir / "tests"
        with tempfile.TemporaryDirectory() as tmp_root:
            empty = Path(tmp_root) / "empty"
            empty.mkdir()
            probe = run_in_image(
                tag,
                [
                    "python", "/home/agent/tests/llm_judge.py",
                    "--agent-output", "/home/agent/empty",
                ],
                mounts={
                    host_tests.resolve(): "/home/agent/tests",
                    empty.resolve(): "/home/agent/empty",
                },
                timeout_sec=60,
            )
        # llm_judge.py with missing inputs should exit cleanly with a
        if "Traceback" in (probe.stderr or ""):
            return CheckResult(
                name="llm_judge_missing_inputs",
                passed=False,
                detail="llm_judge.py crashed with uncaught traceback on missing inputs",
                expanded=probe.stderr[-1500:],
                fix=(
                    "Add a guard in tests/llm_judge.py that handles a missing or empty agent-output "
                    "directory gracefully — return a score of 0 (or a structured error dict) "
                    "rather than crashing. "
                    "Wrap file-open calls in try/except and check that expected files exist before "
                    "reading them. The harness may call llm_judge.py with an empty output dir "
                    "when the agent produced nothing."
                ),
            )
        return CheckResult(
            name="llm_judge_missing_inputs",
            passed=True,
            detail="llm_judge.py degrades gracefully on missing inputs",
        )

    def _llm_judge_malformed(self, inputs: TaskInputs, tag: str) -> CheckResult:
        host_tests = inputs.task_dir / "tests"
        with tempfile.TemporaryDirectory() as tmp_root:
            empty = Path(tmp_root) / "empty"
            empty.mkdir()
            # Write minimal artifacts so script gets past file checks.
            (empty / "report.md").write_text("# placeholder\n" * 50)
            (empty / "answer.json").write_text("{}")
            probe = run_in_image(
                tag,
                [
                    "bash", "-c",
                    'ANTHROPIC_API_KEY=invalid python /home/agent/tests/llm_judge.py '
                    '--agent-output /home/agent/empty',
                ],
                mounts={
                    host_tests.resolve(): "/home/agent/tests",
                    empty.resolve(): "/home/agent/empty",
                },
                timeout_sec=60,
            )
        if "Traceback" in (probe.stderr or "") and "JSONDecodeError" in (probe.stderr or ""):
            return CheckResult(
                name="llm_judge_malformed_response",
                passed=False,
                detail="llm_judge.py crashed on malformed/missing LLM response",
                expanded=probe.stderr[-1500:],
                fix=(
                    "Wrap the LLM response parsing in tests/llm_judge.py with a try/except "
                    "that catches json.JSONDecodeError (and similar parse errors). "
                    "When the API returns an unexpected format or an error body, the script "
                    "should return a score of 0 with an explanatory message rather than crashing. "
                    "This guard is required because the judge may run with an invalid/expired API key in CI."
                ),
            )
        return CheckResult(
            name="llm_judge_malformed_response",
            passed=True,
            detail="llm_judge.py handles malformed/missing response without JSON crash",
        )
