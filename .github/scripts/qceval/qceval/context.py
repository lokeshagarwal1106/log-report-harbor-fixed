"""Context, TaskBundle, RunGrid: typed, lazy, defensive access to artifacts.

Layers consume these, never raw paths, so a missing or malformed file degrades to
None instead of crashing the layer.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Iterator

from .config import Manifest

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

# Pruned during full-tree walks so a task that vendors a repo or node_modules
# doesn't make the static layers walk tens of thousands of files.
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv",
                       ".mypy_cache", ".pytest_cache", "dist", "build", ".idea"})

# LLM QC needs the actual agent-visible contract text, not a filename heuristic or a
# silently truncated excerpt. Include only whole UTF-8 files. Files that do not fit are
# named explicitly as unavailable so a judge cannot assume their unseen content fills a
# prompt/schema gap. _assemble caps dictionary targets at 80,000 characters; leave room
# for JSON escaping and the omission manifest.
_AGENT_VISIBLE_FILE_MAX_BYTES = 60_000
_AGENT_VISIBLE_TARGET_MAX_CHARS = 75_000


def _read_text(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None


def _read_json(p: Path) -> Any | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


class TaskBundle:
    """One task directory (pre-Harbor)."""

    def __init__(self, task_dir: str | Path):
        self.dir = Path(task_dir)

    def path(self, rel: str) -> Path:
        return self.dir / rel

    def text(self, rel: str) -> str | None:
        return _read_text(self.dir / rel)

    def json(self, rel: str) -> Any | None:
        return _read_json(self.dir / rel)

    def exists(self, rel: str) -> bool:
        return (self.dir / rel).exists()

    def files(self, *globs: str) -> list[Path]:
        out: list[Path] = []
        for g in globs:
            if any(ch in g for ch in "*?[") or "/" in g:
                out.extend(p for p in self.dir.glob(g) if p.is_file())
            else:
                p = self.dir / g
                if p.is_file():
                    out.append(p)
        seen, uniq = set(), []
        for p in out:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq

    def has_dir(self, glob: str) -> bool:
        return any(p.is_dir() for p in self.dir.glob(glob))

    def iter_files(self, *, skip_heavy: bool = True) -> Iterator[Path]:
        """Walk the tree with vendored/generated dirs pruned. Layers that scan the
        whole tree should use this rather than dir.rglob."""
        for root, dirs, files in os.walk(self.dir):
            if skip_heavy:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                yield Path(root) / name

    @cached_property
    def instruction(self) -> str | None:
        return self.text("instruction.md")

    @cached_property
    def toml_text(self) -> str | None:
        return self.text("task.toml")

    @cached_property
    def toml(self) -> dict:
        raw = self.toml_text
        if not raw:
            return {}
        try:
            return tomllib.loads(raw)
        except Exception:
            return {}

    @property
    def task_type(self) -> str | None:
        t = self.toml
        return t.get("metadata", {}).get("task_type") or t.get("task_type")

    @cached_property
    def dockerfile(self) -> str | None:
        for rel in ("environment/Dockerfile", "Dockerfile"):
            txt = self.text(rel)
            if txt is not None:
                return txt
        return None

    @cached_property
    def rubric(self) -> Any | None:
        for rel in ("tests/rubric.json", "verifiers/rubric.json"):
            r = self.json(rel)
            if r is not None:
                return r
        return None

    @property
    def data_dir(self) -> Path | None:
        """The shipped data dir. SciCode keeps data at environment/data/ (COPY'd into
        the data mount); there is no root-level data/."""
        d = self.dir / "environment" / "data"
        return d if d.is_dir() else None

    def data_inventory(self) -> str:
        d = self.data_dir
        if d is None:
            return "(no data dir)"
        return "\n".join(
            f"{p.relative_to(d)} ({p.stat().st_size} B)"
            for p in sorted(d.rglob("*")) if p.is_file()
        ) or "(empty)"

    def agent_visible_text_files(self) -> dict[str, Any]:
        """Whole UTF-8 contents from the agent's mounted data directory.

        This is an evidence attachment, not a classifier: every file is attempted without
        filename, suffix, keyword, or pattern selection. Binary, oversized, unreadable, or
        over-budget files remain visible in the omission manifest and in data_inventory().
        No partial content is ever returned as though it were complete.
        """
        d = self.data_dir
        if d is None:
            return {
                "files": {},
                "omitted": [],
                "note": "no environment/data directory",
            }

        note = (
            "Only complete UTF-8 files appear in files. An omitted file supplies no "
            "evidence about its contents; consult data_inventory for the complete listing."
        )
        included: dict[str, str] = {}
        included_order: list[tuple[str, int]] = []
        omitted: list[dict[str, Any]] = []

        def payload() -> dict[str, Any]:
            return {"files": included, "omitted": omitted, "note": note}

        def fits_assembly_limit() -> bool:
            # Match helpers._assemble exactly. This proves the target is attached whole;
            # a raw character budget would be unsound because JSON escaping can expand it.
            return len(json.dumps(payload(), indent=1)) <= _AGENT_VISIBLE_TARGET_MAX_CHARS

        for path in sorted(p for p in d.rglob("*") if p.is_file()):
            rel = path.relative_to(d).as_posix()
            if path.is_symlink():
                omitted.append({
                    "path": rel,
                    "size_bytes": None,
                    "reason": "symbolic link is not attached as evidence",
                })
                continue
            try:
                raw = path.read_bytes()
            except OSError as exc:
                omitted.append({
                    "path": rel,
                    "size_bytes": None,
                    "reason": f"unreadable: {type(exc).__name__}",
                })
                continue
            if len(raw) > _AGENT_VISIBLE_FILE_MAX_BYTES:
                omitted.append({
                    "path": rel,
                    "size_bytes": len(raw),
                    "reason": "larger than whole-file attachment limit",
                })
                continue
            try:
                text = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                omitted.append({
                    "path": rel,
                    "size_bytes": len(raw),
                    "reason": "not UTF-8 text",
                })
                continue
            included[rel] = text
            if not fits_assembly_limit():
                included.pop(rel)
                omitted.append({
                    "path": rel,
                    "size_bytes": len(raw),
                    "reason": "whole-file serialized evidence budget exhausted",
                })
                continue
            included_order.append((rel, len(raw)))

        # Later omission records can consume the remaining target budget. Remove whole
        # files (never prefixes) until the final serialized object is provably below the
        # assembler's 80,000-character cap.
        while included_order and not fits_assembly_limit():
            rel, size = included_order.pop()
            included.pop(rel)
            omitted.append({
                "path": rel,
                "size_bytes": size,
                "reason": "whole-file serialized evidence budget exhausted",
            })

        if not fits_assembly_limit():
            # Pathological file counts can make even the omission manifest too large.
            # Collapse it explicitly instead of letting _assemble silently truncate it.
            omitted_count = len(omitted)
            omitted[:] = [{
                "path": "(omission manifest unavailable)",
                "size_bytes": None,
                "reason": (
                    f"{omitted_count} files were unavailable and their manifest exceeded "
                    "the evidence budget; use data_inventory for the listing"
                ),
            }]
            while included_order and not fits_assembly_limit():
                rel, _size = included_order.pop()
                included.pop(rel)
                omitted_count += 1
                omitted[0]["reason"] = (
                    f"{omitted_count} files were unavailable and their manifest exceeded "
                    "the evidence budget; use data_inventory for the listing"
                )

        return payload()

    def dockerfile_copies(self) -> list[tuple[str, str]]:
        """[(src, dest)] from COPY/ADD lines.

        COPY --from=<stage> lines are skipped: they reference an earlier build
        stage, not the build context. Both the shell and JSON-array forms parse.
        """
        out: list[tuple[str, str]] = []
        for line in (self.dockerfile or "").splitlines():
            m = re.match(r"\s*(?:COPY|ADD)\s+(.+)", line, re.IGNORECASE)
            if not m:
                continue
            body = m.group(1)
            if re.search(r"--from=", body, re.IGNORECASE):
                continue
            if body.lstrip().startswith("["):
                items = re.findall(r'"([^"]+)"', body)
            else:
                items = [p for p in body.split() if not p.startswith("--")]
            if len(items) >= 2:
                out.append((items[0], items[-1]))
        return out

    def copies_into(self, dest_prefix: str) -> list[str]:
        return [src for src, dest in self.dockerfile_copies()
                if dest.startswith(dest_prefix)]

    @staticmethod
    def matches(name: str, globs: list[str]) -> bool:
        return any(fnmatch.fnmatch(name, g) or fnmatch.fnmatch(name, f"*/{g}")
                   for g in globs)


@dataclass(frozen=True)
class RunCell:
    task: str
    model: str
    run: str
    path: Path


class RunGrid:
    """A grid of (task, model, run) cells under a runs root (post-Harbor)."""

    def __init__(self, runs_root: str | Path, *,
                 expected_models: list[str] | None = None,
                 expected_runs: list[str] | None = None):
        self.root = Path(runs_root)
        self.expected_models = expected_models
        self.expected_runs = expected_runs or ["run-1"]

    def cells(self) -> list[RunCell]:
        out: list[RunCell] = []
        if not self.root.is_dir():
            return out
        for task_dir in sorted(p for p in self.root.iterdir() if p.is_dir()):
            models = self.expected_models or [
                p.name for p in sorted(task_dir.iterdir()) if p.is_dir()
            ]
            for model in models:
                for run in self.expected_runs:
                    out.append(RunCell(task_dir.name, model, run, task_dir / model / run))
        return out


@dataclass
class Context:
    manifest: Manifest
    project_dir: Path | None = None
    adapter: Any | None = None
    task: TaskBundle | None = None           # pre stage
    runs: RunGrid | None = None              # post stage
    corpus: list[TaskBundle] | None = None   # corpus stage
    llm: Any | None = None
    docker: Any | None = None
    harness: Any | None = None
    cache: dict[str, Any] = field(default_factory=dict)
    _lock: Any = field(default=None, repr=False)

    def lock(self):
        """Process-local lock guarding shared cache writes (e.g. the image build)
        when layers in a phase run concurrently."""
        if self._lock is None:
            import threading
            self._lock = threading.Lock()
        return self._lock

    def capabilities(self) -> set[str]:
        caps = set()
        if self.llm is not None:
            caps.add("llm")
        if self.docker is not None:
            caps.add("docker")
        if self.harness is not None:
            caps.add("harness")
        return caps

    def prompt(self, rel: str) -> str:
        if self.project_dir is None:
            raise FileNotFoundError(f"no project_dir set; cannot load prompt {rel}")
        p = self.project_dir / "prompts" / rel
        txt = _read_text(p)
        if txt is None:
            raise FileNotFoundError(f"prompt not found: {p}")
        return txt
