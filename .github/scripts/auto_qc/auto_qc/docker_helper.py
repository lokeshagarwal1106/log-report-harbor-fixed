from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

DOCKER_BUILD_TIMEOUT_SEC = 600  # 10 min — cold builds can take a while
DOCKER_RUN_TIMEOUT_SEC = 120    # 2 min per cheap probe

@dataclass(frozen=True)
class DockerProbe:
    """Result of one `docker run` invocation."""

    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

def docker_available() -> bool:
    """Whether the docker CLI is on PATH."""
    return shutil.which("docker") is not None

def build_image(environment_dir: Path, tag: str) -> DockerProbe:
    """Run `docker build -t <tag> <environment_dir>`."""
    if not environment_dir.is_dir():
        return DockerProbe(
            exit_code=2,
            stdout="",
            stderr=f"environment dir does not exist: {environment_dir}",
        )
    if not docker_available():
        return DockerProbe(
            exit_code=127,
            stdout="",
            stderr="docker CLI not on PATH",
        )
    try:
        result = subprocess.run(
            ["docker", "build", "-t", tag, str(environment_dir)],
            capture_output=True,
            text=True,
            timeout=DOCKER_BUILD_TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return DockerProbe(
            exit_code=124,
            stdout="",
            stderr=f"docker build timed out after {DOCKER_BUILD_TIMEOUT_SEC}s",
        )
    return DockerProbe(
        exit_code=result.returncode,
        stdout=result.stdout or "",
        stderr=result.stderr or "",
    )

def run_in_image(
    tag: str,
    command: list[str],
    *,
    mounts: dict[Path, str] | None = None,
    read_only_mounts: dict[Path, str] | None = None,
    workdir: str | None = None,
    timeout_sec: int = DOCKER_RUN_TIMEOUT_SEC,
) -> DockerProbe:
    """Run a command inside a built image."""
    if not docker_available():
        return DockerProbe(127, "", "docker CLI not on PATH")

    argv = ["docker", "run", "--rm"]
    if workdir:
        argv += ["-w", workdir]
    for host, container in (mounts or {}).items():
        argv += ["-v", f"{host}:{container}"]
    for host, container in (read_only_mounts or {}).items():
        argv += ["-v", f"{host}:{container}:ro"]
    argv += [tag, *command]

    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return DockerProbe(
            exit_code=124,
            stdout="",
            stderr=f"docker run timed out after {timeout_sec}s",
        )
    return DockerProbe(
        exit_code=result.returncode,
        stdout=result.stdout or "",
        stderr=result.stderr or "",
    )

def cleanup_image(tag: str) -> None:
    """Best-effort removal of a built image."""
    if not docker_available():
        return
    subprocess.run(
        ["docker", "rmi", "-f", tag],
        capture_output=True,
        timeout=30,
        check=False,
    )
