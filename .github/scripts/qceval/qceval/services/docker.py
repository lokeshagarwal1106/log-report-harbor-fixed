"""Docker service: build an image and run commands in it (a thin docker-CLI wrapper)."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


def safe_tag(name: str) -> str:
    """Normalize a task slug into a legal Docker repo name (lowercase [a-z0-9._-]).
    Task slugs like 489__SCICOMP-CODE-2026-005 otherwise make docker build fail.
    """
    t = re.sub(r"[^a-z0-9._-]", "-", name.lower()).strip("-._")
    return t or "img"


@dataclass
class CmdResult:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class DockerService:
    def __init__(self, *, default_platform: str | None = None, timeout: int = 10800):
        self.default_platform = default_platform
        self.timeout = timeout

    @staticmethod
    def available() -> bool:
        """True only if a working docker daemon is reachable."""
        import shutil
        if shutil.which("docker") is None:
            return False
        try:
            p = subprocess.run(["docker", "info"], capture_output=True, timeout=10)
            return p.returncode == 0
        except Exception:
            return False

    def build(self, context_dir: str | Path, *, tag: str,
              platform: str | None = None, network: bool = True) -> CmdResult:
        cmd = ["docker", "build", "-t", tag]
        if platform or self.default_platform:
            cmd += ["--platform", platform or self.default_platform]
        if not network:
            cmd += ["--network", "none"]
        cmd.append(str(context_dir))
        return self._run(cmd)

    def run(self, tag: str, command: str, *, mounts: list[str] | None = None,
            workdir: str | None = None, network: bool = True,
            env: list[str] | None = None) -> CmdResult:
        cmd = ["docker", "run", "--rm"]
        for m in mounts or []:
            cmd += ["-v", m]
        # `-e KEY` (no value) forwards the host env var into the container. The
        # in-container verifier (test.sh -> llm_judge.py) needs ANTHROPIC/OPENAI keys.
        for k in env or []:
            cmd += ["-e", k]
        if workdir:
            cmd += ["-w", workdir]
        if not network:
            cmd += ["--network", "none"]
        cmd += [tag, "bash", "-lc", command]
        return self._run(cmd)

    def _run(self, cmd: list[str]) -> CmdResult:
        try:
            p = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout
            )
            return CmdResult(p.returncode, p.stdout, p.stderr)
        except subprocess.TimeoutExpired:
            return CmdResult(124, "", f"timeout after {self.timeout}s")
        except FileNotFoundError:
            return CmdResult(127, "", "docker CLI not found")
