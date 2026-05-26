"""Render a trajectory.json (ATIF) as the linear text the grader sees."""
from __future__ import annotations

import gzip
import json
from pathlib import Path


def _load_trajectory(path: Path) -> dict | list:
    """Load trajectory JSON.
    - If path ends in .gz: open as gzip.
    - If path ends in .json: read directly when present; otherwise fall back
      to a sibling <path>.gz (handles callers wired to legacy .json names
      after we switched store_run.py to write .gz).
    Any other suffix raises ValueError."""
    p = Path(path)
    if p.suffix == ".gz":
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    if p.suffix == ".json":
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
        gz = p.with_suffix(".json.gz")
        if gz.is_file():
            with gzip.open(gz, "rt", encoding="utf-8") as f:
                return json.load(f)
        raise FileNotFoundError(str(p))
    raise ValueError(f"unrecognised trajectory path suffix: {p}")


def render_full(golden_path: Path, *, max_chars_per_field: int = 2500) -> str:
    """Chronological render (commands + observations + messages); tolerates steps / trajectory / events wrap-keys or a bare list. Accepts trajectory.json OR trajectory.json.gz."""
    try:
        data = _load_trajectory(Path(golden_path))
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        print(f"WARN: render_full could not parse {golden_path}: {exc}", flush=True)
        return f"(golden trajectory unparseable: {str(exc)[:120]})"
    if isinstance(data, list):
        steps = data
    elif isinstance(data, dict):
        steps = data.get("steps") or data.get("trajectory") or data.get("events") or []
    else:
        steps = []

    out: list[str] = []
    for step in steps:
        sid = step.get("step_id", "?")
        src = step.get("source", "?")
        out.append(f"\n========== STEP {sid} ({src}) ==========")
        msg = (step.get("message") or "").strip()
        if msg:
            out.append(f"MESSAGE:\n{msg[:max_chars_per_field]}")
        for tc in step.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            args = tc.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {"_raw": args[:300]}
            kk = args.get("keystrokes") or args.get("command") or ""
            if kk:
                out.append(f"COMMAND:\n{str(kk)[:max_chars_per_field]}")
            else:
                name = str(tc.get("name") or "")
                if name:
                    out.append(f"TOOL: {name}  args={list(args.keys())}")
        for r in (step.get("observation") or {}).get("results") or []:
            if not isinstance(r, dict):
                continue
            c = r.get("content") or ""
            if c:
                out.append(f"OBSERVATION:\n{str(c)[:max_chars_per_field]}")
    return "\n".join(out)
