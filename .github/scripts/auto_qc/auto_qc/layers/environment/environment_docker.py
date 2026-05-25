from __future__ import annotations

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

class EnvironmentDocker(ProgrammaticLayer):
    layer_name = "environment_docker"
    stage = "environment"
    execution_phase = 2

    critical_checks: frozenset[str] = frozenset({
        "dockerfile_builds",
        "data_reachable_container",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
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
        tag = f"auto-qc-env:{inputs.task_dir.name}-{uuid.uuid4().hex[:8]}"

        build = build_image(environment_dir, tag)
        if not build.ok:
            return [
                CheckResult(
                    name="dockerfile_builds",
                    passed=False,
                    detail=f"docker build failed (exit {build.exit_code})",
                    expanded=(build.stderr or build.stdout)[-2000:],
                    fix=(
                        "Fix the Dockerfile build error shown above. Common causes:\n"
                        "  - Misspelled package name in `pip install` or `apt-get install`\n"
                        "  - Broken or outdated base image tag (e.g. a distro version that was removed)\n"
                        "  - COPY of a file that doesn't exist in the build context\n"
                        "Run `docker build environment/` locally to reproduce and iterate quickly."
                    ),
                ),
                CheckResult(
                    name="data_reachable_container",
                    passed=False,
                    detail="skipped — image build failed",
                    fix="Fix the Docker build failure reported by `dockerfile_builds` above; this check will re-run once the image builds successfully.",
                ),
            ]
        try:
            data_check = self._check_data_reachable(inputs, tag)
        finally:
            cleanup_image(tag)
        return [
            CheckResult(
                name="dockerfile_builds",
                passed=True,
                detail=f"image built as {tag}",
            ),
            data_check,
        ]

    def _check_data_reachable(self, inputs: TaskInputs, tag: str) -> CheckResult:
        # Mount host data/ at /home/agent/data/ (matching prod), then ls.
        host_data = inputs.task_dir / "data"
        host_files = {p[len("data/"):] for p in inputs.data_inventory if p.startswith("data/")}
        if not host_files:
            return CheckResult(
                name="data_reachable_container",
                passed=True,
                detail="no host data/ files (vacuous)",
            )
        if not host_data.is_dir():
            return CheckResult(
                name="data_reachable_container",
                passed=True,
                detail="host data/ absent (vacuous)",
            )
        probe = run_in_image(
            tag,
            ["find", "/home/agent/data", "-type", "f", "-printf", "%P\\n"],
            read_only_mounts={host_data.resolve(): "/home/agent/data"},
            timeout_sec=60,
        )
        if not probe.ok:
            return CheckResult(
                name="data_reachable_container",
                passed=False,
                detail=f"`find /home/agent/data` failed (exit {probe.exit_code})",
                expanded=probe.stderr[-1000:],
                fix=(
                    "The `find` command inside the container failed, which usually means "
                    "/home/agent/data does not exist or is not accessible in the image. "
                    "Do not create /home/agent/data inside the Dockerfile — it is bind-mounted "
                    "by the harness at runtime. Ensure the Dockerfile does not delete or shadow "
                    "that path, and that `find` is available in the image."
                ),
            )
        container_files = {line.strip() for line in probe.stdout.splitlines() if line.strip()}
        missing = sorted(host_files - container_files)
        if missing:
            return CheckResult(
                name="data_reachable_container",
                passed=False,
                detail=f"{len(missing)} host data file(s) missing inside container",
                expanded="\n".join(missing[:15]),
                fix=(
                    "The listed data file(s) are present on the host under data/ but were not "
                    "found when the directory was bind-mounted at /home/agent/data inside the container. "
                    "Check for Dockerfile `RUN` steps that alter /home/agent/data, COPY lines that "
                    "shadow the mount target, or .dockerignore rules that exclude files from the build context. "
                    "The data directory is always supplied by the mount; do not COPY it into the image."
                ),
            )
        return CheckResult(
            name="data_reachable_container",
            passed=True,
            detail=f"{len(container_files)} file(s) present at /home/agent/data/",
        )
