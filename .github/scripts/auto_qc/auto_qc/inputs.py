from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:
    import tomli as tomllib  # type: ignore[import-not-found, no-redef]

_OPTIONAL_TEXT_FILES = (
    "instruction.md",
    "browsing_sources.md",
    "golden_solution.md",
    "source_dataset.md",
)

_TEXTUAL_SUFFIXES = frozenset({
    ".md", ".txt", ".csv", ".json", ".yaml", ".yml",
    ".tsv", ".log", ".rst", ".py", ".sh", ".toml",
})

@dataclass(frozen=True)
class TaskInputs:
    """Snapshot of one task directory at QC time. All text utf-8-decoded"""

    task_dir: Path
    task_type: str | None
    task_toml_text: str
    task_toml_data: dict[str, Any]
    instruction_text: str | None
    browsing_sources_text: str | None
    golden_solution_text: str | None
    source_dataset_text: str | None
    data_inventory: tuple[str, ...] = ()
    tests_inventory: tuple[str, ...] = ()
    solution_inventory: tuple[str, ...] = ()
    environment_inventory: tuple[str, ...] = ()
    tests_files: dict[str, str] = field(default_factory=dict)
    solution_files: dict[str, str] = field(default_factory=dict)

def _read_text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

def _inventory(root: Path) -> tuple[str, ...]:
    if not root.is_dir():
        return ()
    return tuple(
        str(p.relative_to(root.parent))
        for p in sorted(root.rglob("*")) if p.is_file()
    )

def _textual_files(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in _TEXTUAL_SUFFIXES:
            out[str(p.relative_to(root.parent))] = p.read_text(encoding="utf-8", errors="replace")
    return out

def load_task_inputs(task_dir: Path) -> TaskInputs:
    task_dir = task_dir.resolve()
    if not task_dir.is_dir():
        raise FileNotFoundError(f"not a directory: {task_dir}")
    toml_path = task_dir / "task.toml"
    if not toml_path.is_file():
        raise FileNotFoundError(f"missing task.toml in {task_dir}")
    toml_text = toml_path.read_text(encoding="utf-8", errors="replace")
    toml_data = tomllib.loads(toml_text)
    meta = toml_data.get("metadata") if isinstance(toml_data.get("metadata"), dict) else None
    task_type = meta.get("task_type") if meta else None
    optional = {name: _read_text(task_dir / name) for name in _OPTIONAL_TEXT_FILES}
    return TaskInputs(
        task_dir=task_dir,
        task_type=task_type,
        task_toml_text=toml_text,
        task_toml_data=toml_data,
        instruction_text=optional["instruction.md"],
        browsing_sources_text=optional["browsing_sources.md"],
        golden_solution_text=optional["golden_solution.md"],
        source_dataset_text=optional["source_dataset.md"],
        data_inventory=_inventory(task_dir / "data"),
        tests_inventory=_inventory(task_dir / "tests"),
        solution_inventory=_inventory(task_dir / "solution"),
        environment_inventory=_inventory(task_dir / "environment"),
        tests_files=_textual_files(task_dir / "tests"),
        solution_files=_textual_files(task_dir / "solution"),
    )
