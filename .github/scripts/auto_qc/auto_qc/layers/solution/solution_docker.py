from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from ...ast_utils import parse_python, top_level_imports
from ...docker_helper import (
    build_image,
    cleanup_image,
    docker_available,
    run_in_image,
)
from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

class SolutionDocker(ProgrammaticLayer):
    layer_name = "solution_docker"
    stage = "solution"
    execution_phase = 2

    critical_checks: frozenset[str] = frozenset({"solve_py_imports_in_image"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if "solution/solve.py" not in inputs.solution_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="solution/solve.py absent",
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
        tag = f"auto-qc-sol:{inputs.task_dir.name}-{uuid.uuid4().hex[:8]}"

        build = build_image(environment_dir, tag)
        if not build.ok:
            return [
                CheckResult(
                    name="solve_py_imports_in_image",
                    passed=False,
                    detail=f"docker build failed (exit {build.exit_code})",
                    expanded=(build.stderr or build.stdout)[-1500:],
                ),
                CheckResult(
                    name="solve_sh_under_prod_mounts",
                    passed=False,
                    detail="skipped — image build failed",
                ),
            ]

        try:
            imports_check = self._check_imports(inputs, tag)
            solve_sh_check = self._check_solve_sh(inputs, tag)
        finally:
            cleanup_image(tag)
        return [imports_check, solve_sh_check]

    def _check_imports(self, inputs: TaskInputs, tag: str) -> CheckResult:
        solve_py = inputs.solution_files["solution/solve.py"]
        parsed = parse_python(solve_py)
        if parsed.tree is None:
            return CheckResult(
                name="solve_py_imports_in_image",
                passed=False,
                detail=f"solve.py parse error: {parsed.parse_error}",
            )
        imports = top_level_imports(parsed.tree)
        if not imports:
            return CheckResult(
                name="solve_py_imports_in_image",
                passed=True,
                detail="solve.py has no top-level imports",
            )
        # Probe imports as a single python -c call to avoid 1 docker run per import.
        script = "; ".join(f"import {imp}" for imp in imports)
        probe = run_in_image(tag, ["python", "-c", script], timeout_sec=120)
        if not probe.ok:
            return CheckResult(
                name="solve_py_imports_in_image",
                passed=False,
                detail=f"top-level imports failed (exit {probe.exit_code})",
                expanded=probe.stderr[-1500:],
            )
        return CheckResult(
            name="solve_py_imports_in_image",
            passed=True,
            detail=f"{len(imports)} import(s) succeeded: {', '.join(imports)}",
        )

    def _check_solve_sh(self, inputs: TaskInputs, tag: str) -> CheckResult:
        if "solution/solve.sh" not in inputs.solution_files:
            return CheckResult(
                name="solve_sh_under_prod_mounts",
                passed=True,
                detail="solve.sh absent (vacuous)",
            )
        host_solution = inputs.task_dir / "solution"
        host_data = inputs.task_dir / "data"
        if not host_solution.is_dir():
            return CheckResult(
                name="solve_sh_under_prod_mounts",
                passed=True,
                detail="solution/ absent on host (vacuous)",
            )
        # solve.sh writes go to a writable solution mount (matches harbor fix);
        with tempfile.TemporaryDirectory() as tmp_root:
            sol_copy = Path(tmp_root) / "solution"
            import shutil
            shutil.copytree(host_solution, sol_copy)
            mounts = {sol_copy.resolve(): "/home/agent/solution"}
            ro_mounts = {}
            if host_data.is_dir():
                ro_mounts[host_data.resolve()] = "/home/agent/data"
            probe = run_in_image(
                tag,
                ["bash", "/home/agent/solution/solve.sh"],
                mounts=mounts,
                read_only_mounts=ro_mounts,
                workdir="/home/agent/solution",
                timeout_sec=300,
            )
        if not probe.ok:
            return CheckResult(
                name="solve_sh_under_prod_mounts",
                passed=False,
                detail=f"solve.sh failed under prod mount layout (exit {probe.exit_code})",
                expanded=(probe.stderr or probe.stdout)[-1500:],
            )
        return CheckResult(
            name="solve_sh_under_prod_mounts",
            passed=True,
            detail="solve.sh ran cleanly under prod mounts",
        )
