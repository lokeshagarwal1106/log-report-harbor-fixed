#!/usr/bin/env python3
"""Materialize a rubric-pipeline JSON payload into the task layout the pipeline reads.

Usage: payload_to_task.py <payload.json> <out_root>

Stdlib-only (runs before poetry install). Reads the payload, writes
  <out_root>/tasks_0/<task_id>/...                    (task files)
  <out_root>/evals/<task_id>/<combo>/001/run/...      (trajectories)
and prints the materialized task dir path on stdout. tasks_0/ + evals/ as siblings
is the layout the pipeline's repo_root()/evals_root() discovery expects.

Payload schema (repository_dispatch client_payload):
{
  "task_id": "my_task",                # required; dir name, [A-Za-z0-9_.-]
  "callback_url": "https://...",       # optional; workflow POSTs results here
  "stop_after": "calibrate",           # optional; forwarded to --stop-after
  "task": {                            # task files; every field optional except rubric
    "rubric": {...} | "<json string>",       # -> tests/rubric.json  (pipeline requires it)
    "instruction": "...",                    # -> instruction.md
    "task_toml": "...",                      # -> task.toml
    "golden_solution": "...",                # -> golden_solution.md
    "browsing_sources": "...",               # -> browsing_sources.md
    "files": {                               # any other file, by relative path
      "solution/solve.py":            {"content": "..."},
      "tests/check_programmatic.py":  {"url": "https://..."},
      "data/input.csv":               {"content_b64": "..."}
    }
  },
  "trajectories": {                    # -> evals/<task_id>/<combo>/001/run/trajectory.json[.gz]
    "codex__gpt-5":  {"url": "https://..."},
    "claude-code__claude-sonnet-4-6": {"content": {...}}   # or "content_b64"
  }
}

Each file value is one of: {"content": str|obj} (obj is JSON-dumped),
{"content_b64": base64-of-bytes}, or {"url": presigned-GET-url}. Gzipped trajectory
bytes (magic 1f8b) are written as trajectory.json.gz. client_payload is size-capped
by GitHub (~64 KB), so large content (trajectories, data) should come via url.
"""
from __future__ import annotations

import base64
import gzip
import json
import re
import sys
import urllib.request
from pathlib import Path

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_FETCH_CAP = 256 * 1024 * 1024  # 256 MB per fetched file
_GZIP_MAGIC = b"\x1f\x8b"


def _die(msg: str) -> None:
    print(f"::error::payload_to_task: {msg}", file=sys.stderr)
    sys.exit(2)


def _fetch(url: str) -> bytes:
    if not url.startswith(("https://", "http://")):
        _die(f"refusing non-http url: {url[:80]}")
    req = urllib.request.Request(url, headers={"User-Agent": "rubric-pipeline-payload"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read(_FETCH_CAP + 1)
    if len(data) > _FETCH_CAP:
        _die(f"fetched file exceeds {_FETCH_CAP} bytes: {url[:80]}")
    return data


def _file_bytes(spec, label: str) -> bytes:
    """Resolve one file spec ({content|content_b64|url}) to bytes."""
    if not isinstance(spec, dict):
        _die(f"{label}: file spec must be an object with content/content_b64/url")
    if "content" in spec:
        c = spec["content"]
        return (c if isinstance(c, str) else json.dumps(c, indent=1)).encode("utf-8")
    if "content_b64" in spec:
        try:
            return base64.b64decode(spec["content_b64"], validate=True)
        except Exception as exc:
            _die(f"{label}: bad content_b64 ({exc})")
    if "url" in spec:
        return _fetch(spec["url"])
    _die(f"{label}: file spec needs one of content/content_b64/url")
    raise AssertionError  # unreachable


def _write(root: Path, rel: str, data: bytes) -> None:
    p = (root / rel)
    if not p.resolve().is_relative_to(root.resolve()):
        _die(f"path escapes the task dir: {rel}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def main() -> int:
    if len(sys.argv) != 3:
        _die("usage: payload_to_task.py <payload.json> <out_root>")
    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out_root = Path(sys.argv[2])

    task_id = payload.get("task_id") or ""
    if not _NAME.match(task_id):
        _die(f"task_id missing or invalid: {task_id!r}")
    task = payload.get("task") or {}

    task_dir = out_root / "tasks_0" / task_id

    # shorthand text fields -> their canonical filenames
    shorthand = {
        "instruction": "instruction.md",
        "task_toml": "task.toml",
        "golden_solution": "golden_solution.md",
        "browsing_sources": "browsing_sources.md",
    }
    for key, rel in shorthand.items():
        if task.get(key):
            _write(task_dir, rel, str(task[key]).encode("utf-8"))

    # rubric: the one file the pipeline hard-requires
    rubric = task.get("rubric")
    if rubric is None:
        _die("task.rubric is required (the pipeline reads tests/rubric.json)")
    rubric_text = rubric if isinstance(rubric, str) else json.dumps(rubric, indent=1)
    try:
        json.loads(rubric_text)
    except Exception as exc:
        _die(f"task.rubric is not valid JSON ({exc})")
    _write(task_dir, "tests/rubric.json", rubric_text.encode("utf-8"))

    # arbitrary extra files
    for rel, spec in (task.get("files") or {}).items():
        if rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
            _die(f"illegal file path: {rel}")
        _write(task_dir, rel, _file_bytes(spec, f"task.files[{rel}]"))

    # trajectories -> evals/<task_id>/<combo>/001/run/trajectory.json[.gz]
    for combo, spec in (payload.get("trajectories") or {}).items():
        if not _NAME.match(combo):
            _die(f"illegal trajectory combo name: {combo!r}")
        data = _file_bytes(spec, f"trajectories[{combo}]")
        name = "trajectory.json.gz" if data[:2] == _GZIP_MAGIC else "trajectory.json"
        if name == "trajectory.json":
            try:
                json.loads(data.decode("utf-8"))
            except Exception as exc:
                _die(f"trajectories[{combo}] is not valid JSON ({exc})")
        else:
            try:
                json.loads(gzip.decompress(data).decode("utf-8"))
            except Exception as exc:
                _die(f"trajectories[{combo}] gzip does not contain valid JSON ({exc})")
        rel = Path("evals") / task_id / combo / "001" / "run" / name
        _write(out_root, str(rel), data)

    print(task_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
