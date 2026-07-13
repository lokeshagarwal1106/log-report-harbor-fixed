"""Fingerprint of a task's grading-relevant content.

store_run.py stamps this into each eval cell's meta.json at store time;
render_report.py recomputes it at report time. A mismatch means the task changed
after the cell was recorded, so the cell's reward says nothing about the CURRENT
task and must not certify its difficulty.

Only files that affect an agent run's reward are hashed: instruction.md (what the
agent sees), task.toml (weights and schema), environment/ (image + data), tests/
(graders, rubric, judge config). solution/ and README.md are deliberately
excluded — they are reviewer/oracle material and changing them does not change
what an agent would have scored.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

GRADING_PATHS = ("instruction.md", "task.toml", "environment", "tests")


def task_fingerprint(task_dir: Path) -> str:
    h = hashlib.sha256()
    for top in GRADING_PATHS:
        p = task_dir / top
        if p.is_file():
            files = [p]
        elif p.is_dir():
            files = sorted(q for q in p.rglob("*") if q.is_file())
        else:
            continue
        for f in files:
            rel = f.relative_to(task_dir).as_posix()
            h.update(rel.encode())
            h.update(b"\0")
            try:
                h.update(f.read_bytes())
            except OSError:
                h.update(b"<unreadable>")
            h.update(b"\0")
    return h.hexdigest()
