"""Resolves the latest submission per agent__model combo from evals/<task>/<combo>/<attempt-id>/, so calibration isn't double-counted across reruns."""
from __future__ import annotations

from pathlib import Path


def task_name(task_dir: Path) -> str:
    """Extract the bare task id slug from a tasks_0/<task> path."""
    return Path(task_dir).resolve().name


def repo_root(task_dir: Path) -> Path:
    """Find the repo root by walking up until we see both tasks_0/ and evals/.

    Falls back to task_dir.parent.parent if neither is found (lets the caller
    keep going even if the layout is unusual; downstream lookups will just
    return empty lists).
    """
    p = Path(task_dir).resolve()
    for ancestor in [p, *p.parents]:
        if (ancestor / "evals").is_dir() and (ancestor / "tasks_0").is_dir():
            return ancestor
    return p.parent.parent


def evals_root(task_dir: Path) -> Path:
    return repo_root(task_dir) / "evals" / task_name(task_dir)


def find_submissions(task_dir: Path) -> list[Path]:
    """One submission per combo (latest attempt). Returns paths to the agent
    output dir to feed into the judge.

    - submissions are sorted by combo name for determinism
    - within each combo, attempts are sorted lexicographically (= chronologically
      because attempt-ids are UTC timestamps) and the last is used
    - prefers attempt/results/, falls back to attempt/ itself
    """
    eval_dir = evals_root(task_dir)
    if not eval_dir.is_dir():
        return []

    submissions: list[Path] = []
    for combo_dir in sorted(p for p in eval_dir.iterdir() if p.is_dir()):
        attempts = sorted(p for p in combo_dir.iterdir() if p.is_dir())
        if not attempts:
            continue
        latest = attempts[-1]
        results = latest / "results"
        submissions.append(results if results.is_dir() else latest)
    return submissions


def find_trajectory_paths(task_dir: Path) -> dict[str, Path]:
    """One (combo, latest-attempt) → trajectory path. Prefers trajectory.json.gz
    (new commits, gzipped to stay under GitHub's 100 MB push limit) and falls
    back to trajectory.json (legacy committed history). Returns keys like
    "codex__gpt-5" → Path("evals/<task>/codex__gpt-5/<attempt>/run/trajectory.json{.gz}").
    """
    eval_dir = evals_root(task_dir)
    if not eval_dir.is_dir():
        return {}

    out: dict[str, Path] = {}
    for combo_dir in sorted(p for p in eval_dir.iterdir() if p.is_dir()):
        attempts = sorted(p for p in combo_dir.iterdir() if p.is_dir())
        if not attempts:
            continue
        latest = attempts[-1]
        traj_gz = latest / "run" / "trajectory.json.gz"
        traj    = latest / "run" / "trajectory.json"
        if traj_gz.is_file():
            out[combo_dir.name] = traj_gz
        elif traj.is_file():
            out[combo_dir.name] = traj
    return out


def _read_file(p: Path, *, max_chars: int = 8000) -> str:
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"(unreadable: {exc!r})"
    if len(text) > max_chars:
        return text[:max_chars] + f"\n... ({len(text)-max_chars} more chars truncated)"
    return text


def golden_context(task_dir: Path, *,
                   include_solution_code: bool = True,
                   include_verifier: bool = False,
                   include_structural_check: bool = False,
                   include_browsing_sources: bool = False,
                   max_chars_per_file: int = 8000) -> str:
    """Bundle golden_solution.md + reference code + supporting writeups + verifier sources as one prompt context."""
    parts: list[str] = []

    # 1. Always: the writeup
    writeup = task_dir / "golden_solution.md"
    if writeup.is_file():
        parts.append("## golden_solution.md (expert writeup)\n")
        parts.append(_read_file(writeup, max_chars=max_chars_per_file))

    # 2. Reference implementation
    if include_solution_code:
        solution_dir = task_dir / "solution"
        if solution_dir.is_dir():
            solve_py = solution_dir / "solve.py"
            if solve_py.is_file():
                parts.append("\n## solution/solve.py (reference implementation)\n```python\n"
                             + _read_file(solve_py, max_chars=max_chars_per_file)
                             + "\n```")
            solve_sh = solution_dir / "solve.sh"
            if solve_sh.is_file():
                parts.append("\n## solution/solve.sh\n```bash\n"
                             + _read_file(solve_sh, max_chars=2000)
                             + "\n```")
            # Other supporting markdown (design.md, report.md, etc).
            for md in sorted(solution_dir.glob("*.md")):
                parts.append(f"\n## solution/{md.name}\n"
                             + _read_file(md, max_chars=max_chars_per_file))
            # Figures: list names, don't embed binary content.
            fig_names = sorted([f.name for f in solution_dir.iterdir()
                                if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf", ".svg")])
            if fig_names:
                parts.append(f"\n## solution/ figures generated by solve.py\n- "
                             + "\n- ".join(fig_names))
            # Other artifacts (answer.json, etc.)
            for f in sorted(solution_dir.iterdir()):
                if f.suffix.lower() in (".json",) and f.is_file():
                    parts.append(f"\n## solution/{f.name}\n```json\n"
                                 + _read_file(f, max_chars=4000) + "\n```")

    # 3. Programmatic verifier (what's actually being checked)
    if include_verifier:
        verifier = task_dir / "tests" / "check_programmatic.py"
        if verifier.is_file():
            parts.append("\n## tests/check_programmatic.py (deterministic checks)\n```python\n"
                         + _read_file(verifier, max_chars=max_chars_per_file)
                         + "\n```")

    # 4. Structural / format gates
    if include_structural_check:
        structural = task_dir / "tests" / "check_structural.py"
        if structural.is_file():
            parts.append("\n## tests/check_structural.py (file/format gates)\n```python\n"
                         + _read_file(structural, max_chars=4000)
                         + "\n```")

    # 5. Browsing sources (where the task came from)
    if include_browsing_sources:
        sources = task_dir / "browsing_sources.md"
        if sources.is_file():
            parts.append("\n## browsing_sources.md\n"
                         + _read_file(sources, max_chars=4000))

    if not parts:
        return "(no golden context available)"
    return "\n".join(parts)
