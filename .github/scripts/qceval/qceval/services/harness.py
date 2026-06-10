"""Harness service: the seam to Harbor/Modal.

run_reference(task_dir, solution_dir) returns the verifier reward. It delegates to
the project adapter's reference_runner when present, else shells out to harbor.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


class HarnessService:
    def __init__(self, adapter=None, *, timeout: int = 3600):
        self.adapter = adapter
        self.timeout = timeout

    @staticmethod
    def available(adapter=None) -> bool:
        """Available if a project adapter provides reference_runner, or harbor is on PATH."""
        if adapter is not None and hasattr(adapter, "reference_runner"):
            return True
        import shutil
        return shutil.which("harbor") is not None

    def run_reference(self, task_dir: str | Path, solution_dir: str | Path | None = None) -> float:
        """Reward (0..1) of running solution_dir (default: the golden) through the
        task's own verifier in the canonical container."""
        if self.adapter is not None and hasattr(self.adapter, "reference_runner"):
            return float(self.adapter.reference_runner(Path(task_dir), solution_dir))
        return self._default_harbor(Path(task_dir), solution_dir)

    def _default_harbor(self, task_dir: Path, solution_dir: Path | None) -> float:
        cmd = ["harbor", "run", "--agent", "oracle", "--path", str(task_dir)]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            raise RuntimeError("harbor unavailable")
        # convention: reward written to reward.txt under the trial dir
        for rt in task_dir.rglob("reward.txt"):
            try:
                return float(rt.read_text().strip())
            except Exception:
                continue
        raise RuntimeError(f"no reward.txt produced (harbor exit {p.returncode})")
