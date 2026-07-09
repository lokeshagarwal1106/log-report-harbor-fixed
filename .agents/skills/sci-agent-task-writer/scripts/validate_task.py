#!/usr/bin/env python3
"""Pre-flight validation for Agentic SciCode tasks.

Task layout (spec/ is eliminated; instruction.md and task.toml are authored):

    tasks/<name>/
    +-- instruction.md   standard preamble + science + Deliverables section
    +-- task.toml        [task] name/description/keywords,
    |                    [metadata] domain/task_type/tags,
    |                    [agent], [environment], [verifier]
    +-- README.md        task record (reviewer-facing)
    +-- tests/           check_programmatic.py, check_structural.py,
    |                    llm_judge.py, judge_config.json, rubric.json, test.sh
    +-- solution/        solve.py, report.md (+design.md for
    |                    hypothesis_validation, *.png rules per type)
    +-- environment/     Dockerfile (+data/ rules per type)

Checks: required files per task type, every Python file compiles, every JSON
file parses, rubric.json schema rules, task.toml (the approved rich schema:
[metadata] domain/task_type/tags with one tag per COG/TOOL/DATA/INT/TSK
taxonomy; [task]/[input_data]/[expected_output.schema]/[eval_config]/
[reference_solution] sections; eval weights matching the task type), non-empty
HIDDEN_CASES in tests/check_programmatic.py for code_generation and
error_diagnosis, Dockerfile data COPY wiring, instruction.md preamble and
Deliverables heading, and leftover template placeholders.

Usage:
    python3 validate_task.py <task_dir> [--type <task_type>] [--json]

If --type is omitted the task type is read from task.toml [metadata].
Placeholder scanning covers instruction.md, README.md, task.toml, tests/
(except tests/llm_judge.py, whose prompt uses {{ }} for str.format escaping),
and solution/. environment/data/ contents are task inputs and are not scanned.

Exit code 0 if no FAIL, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

try:
    import tomllib
except ImportError:
    tomllib = None  # Python < 3.11: task.toml type inference unavailable, pass --type

TASK_TYPES: dict[str, str] = {
    "code_generation": "code_generation",
    "end_to_end": "end_to_end",
    "end_to_end_analysis": "end_to_end",
    "error_diagnosis": "error_diagnosis",
    "hypothesis_validation": "hypothesis_validation",
    "literature_synthesis": "literature_synthesis",
    "result_interpretation": "result_interpretation",
    "tool_orchestration": "tool_orchestration",
}

ALLOWED_CATEGORIES: frozenset[str] = frozenset({
    "Scientific Correctness",
    "Source Grounding",
    "Execution & Validation",
    "Communication",
    "Completeness",
})

TAXONOMIES: tuple[str, ...] = ("COG", "TOOL", "DATA", "INT", "TSK")

# Unfilled template placeholder: {{UPPER_SNAKE}} with at least two chars. The
# two-char floor avoids flagging legitimate f-string / str.format brace escapes
# of single capital letters (e.g. \hat{{K}}, {{W}}) in real solution code.
PLACEHOLDER_RE = re.compile(r"\{\{\s*[A-Z][A-Z0-9_]+\s*\}\}")

# A negative criterion prohibits a behavior (an anti-gaming / anti-hardcoding
# gate). By convention every rubric must carry at least one, phrased with the
# fixed marker "Must not" (see reference/rubric-writing.md). Enforcing one exact
# phrase keeps this check unambiguous instead of guessing intent from prose.
NEGATIVE_RE = re.compile(r"must\s+not", re.IGNORECASE)

BINARY_SUFFIXES: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".pyc", ".npz", ".npy",
    ".zip", ".tar", ".gz", ".parquet", ".h5", ".hdf5", ".pkl", ".so",
})

COPY_DATA_RE = re.compile(
    r"^\s*COPY\s+(?:--\S+\s+)*\.?/?data/?\s+/home/agent/data/?\s*$",
    re.MULTILINE,
)

INSTALL_RE = re.compile(
    r"^\s*RUN\b.*\b(pip3?\s+install|apt(?:-get)?\s+.*install|conda\s+install"
    r"|mamba\s+install|micromamba\s+install|uv\s+pip\s+install|npm\s+install"
    r"|cargo\s+install|apk\s+add|yum\s+install)\b",
    re.MULTILINE,
)

DOMAIN_RE = re.compile(r"^SCI-\d{2}$")

# Task id like SCI11-HYP-2026-481, PHYS-CODE-2026-001, SCI08-E2E-2026-1061.
TASK_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]*-[A-Z0-9]+-20\d{2}-\d+\b")

# Harbor requires [task].name in org/name format (each segment starts alphanumeric,
# then [A-Za-z0-9._-]; no leading dot, no '..'). A bare name fails harbor validation.
TASK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")

EMPTY_HIDDEN_CASES_RE = re.compile(r"HIDDEN_CASES\s*(?::[^=\n]+)?=\s*\[\s*\]")


@dataclass(frozen=True)
class TypeSpec:
    data_dir: str
    hidden_cases: bool = False
    broken_project: bool = False
    design_md: bool = False
    png_min: int = 0
    png_max: Optional[int] = None
    rubric_min: int = 15
    rubric_max: int = 25


# Golden figures are required only where the per-type instructions mandate them:
# hypothesis_validation (1-3) and literature_synthesis. Figures are optional for
# the other types, so png_min stays 0 there. png_max is the per-type figure
# budget from the task-type specs (end_to_end 0-2; the rest 1-3); exceeding it
# WARNs rather than FAILs since a figure-heavy golden is a soft-quality signal.
TYPE_SPECS: dict[str, TypeSpec] = {
    # code_generation and error_diagnosis figures are unbounded here to match QC,
    # whose golden_figures layer skips those two types entirely (figures optional,
    # not a graded deliverable). Other types keep the per-type soft cap.
    "code_generation": TypeSpec(data_dir="optional", hidden_cases=True),
    "end_to_end": TypeSpec(data_dir="required", png_max=2),
    "error_diagnosis": TypeSpec(
        data_dir="required", hidden_cases=True, broken_project=True
    ),
    "hypothesis_validation": TypeSpec(
        data_dir="required", design_md=True, png_min=1, png_max=3,
    ),
    "literature_synthesis": TypeSpec(
        data_dir="required", png_min=1, png_max=3, rubric_min=20, rubric_max=30,
    ),
    "result_interpretation": TypeSpec(data_dir="required", png_max=3),
    "tool_orchestration": TypeSpec(data_dir="required", png_max=3),
}

ALWAYS_REQUIRED: tuple[str, ...] = (
    "instruction.md",
    "task.toml",
    "README.md",
    "tests/rubric.json",
    "tests/check_programmatic.py",
    "tests/check_structural.py",
    "tests/llm_judge.py",
    "tests/judge_config.json",
    "tests/test.sh",
    "solution/solve.py",
    "solution/solve.sh",
    "solution/report.md",
    "environment/Dockerfile",
)


@dataclass
class Report:
    results: list[dict[str, str]] = field(default_factory=list)

    def add(self, status: str, check: str, message: str) -> None:
        self.results.append({"status": status, "check": check, "message": message})

    def passed(self, check: str, message: str) -> None:
        self.add("PASS", check, message)

    def warn(self, check: str, message: str) -> None:
        self.add("WARN", check, message)

    def fail(self, check: str, message: str) -> None:
        self.add("FAIL", check, message)

    @property
    def has_fail(self) -> bool:
        return any(r["status"] == "FAIL" for r in self.results)


def normalize_type(raw: str) -> Optional[str]:
    return TASK_TYPES.get(raw.strip().lower().replace("-", "_"))


def load_task_toml(task_dir: Path, report: Report) -> Optional[dict[str, Any]]:
    toml_path = task_dir / "task.toml"
    if not toml_path.is_file():
        return None
    if tomllib is None:
        report.warn(
            "task.toml",
            "tomllib unavailable (Python < 3.11); skipping task.toml checks, pass --type explicitly",
        )
        return None
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        report.fail("task.toml", f"task.toml failed to parse: {exc}")
        return None
    report.passed("task.toml", "task.toml parses")
    return data


def check_task_toml(toml_data: dict[str, Any], report: Report) -> Optional[str]:
    """Validate [metadata] domain and task_type; return the normalized type."""
    metadata = toml_data.get("metadata")
    if not isinstance(metadata, dict):
        report.fail("task.toml", "task.toml has no [metadata] table")
        return None

    domain = metadata.get("domain")
    if isinstance(domain, str) and DOMAIN_RE.match(domain):
        report.passed("task.toml", f"[metadata] domain {domain!r} matches SCI-NN")
    else:
        report.fail("task.toml", f"[metadata] domain {domain!r} must match ^SCI-\\d{{2}}$")

    raw = metadata.get("task_type")
    if not isinstance(raw, str):
        report.fail("task.toml", "[metadata] task_type is missing or not a string")
        return None
    normalized = normalize_type(raw)
    if normalized is None:
        report.fail("task.toml", f"[metadata] task_type {raw!r} is not a known type")
    else:
        report.passed("task.toml", f"[metadata] task_type {raw!r} is a known type")
    return normalized


def check_task_toml_schema(toml_data: dict[str, Any], task_type: Optional[str], report: Report) -> None:
    """Validate the approved rich task.toml schema beyond [metadata]."""
    for section in ("task", "input_data", "expected_output", "eval_config", "reference_solution"):
        if isinstance(toml_data.get(section), dict):
            report.passed("task.toml", f"[{section}] present")
        else:
            report.fail("task.toml", f"[{section}] table is missing")

    # Harbor contract: it identifies a task by [task].name and captures the agent's
    # deliverables via the top-level artifacts list. A task missing either is not
    # runnable through harbor (there is no wrap script at authoring/delivery time).
    task_tbl = toml_data.get("task")
    if isinstance(task_tbl, dict):
        nm = task_tbl.get("name")
        if isinstance(nm, str) and TASK_NAME_RE.match(nm):
            report.passed("task.toml", f"[task] name {nm!r} in org/name format")
        else:
            report.fail(
                "task.toml",
                f"[task] name must be 'org/name' format for harbor (e.g. sciagent/<dir>), got {nm!r}",
            )

    artifacts = toml_data.get("artifacts")
    if isinstance(artifacts, list) and "/home/agent/results" in artifacts:
        report.passed("task.toml", "artifacts includes /home/agent/results")
    else:
        report.fail("task.toml", 'top-level artifacts must be a list including "/home/agent/results"')

    schema = toml_data.get("expected_output", {})
    schema = schema.get("schema") if isinstance(schema, dict) else None
    if not isinstance(schema, dict):
        report.fail("task.toml", "[expected_output.schema] table is missing")
    else:
        for key in ("answer_json_keys", "code_files", "figures", "report_sections"):
            if not isinstance(schema.get(key), list):
                report.fail("task.toml", f"[expected_output.schema] {key} must be a list")

    ev = toml_data.get("eval_config")
    if isinstance(ev, dict):
        pw, jw = ev.get("programmatic_weight"), ev.get("llm_judge_weight")
        want = (0.15, 0.85) if task_type == "literature_synthesis" else (0.30, 0.70)
        if (pw, jw) == want:
            report.passed("task.toml", f"[eval_config] weights {pw}/{jw} match {task_type}")
        else:
            report.fail(
                "task.toml",
                f"[eval_config] weights {pw}/{jw} should be {want[0]}/{want[1]} for {task_type}",
            )
        if ev.get("rubric_file") != "tests/rubric.json":
            report.fail("task.toml", "[eval_config] rubric_file must be 'tests/rubric.json'")


def is_nonempty_dir(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def check_hidden_cases(task_dir: Path, task_type: str, report: Report) -> None:
    path = task_dir / "tests" / "check_programmatic.py"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("hidden_cases", f"tests/check_programmatic.py is not readable as UTF-8: {exc}")
        return
    if "HIDDEN_CASES" not in text:
        report.fail(
            "hidden_cases",
            f"tests/check_programmatic.py has no HIDDEN_CASES list (required for {task_type})",
        )
    elif EMPTY_HIDDEN_CASES_RE.search(text):
        report.fail(
            "hidden_cases",
            f"tests/check_programmatic.py HIDDEN_CASES is empty (required non-empty for {task_type})",
        )
    else:
        report.passed("hidden_cases", "tests/check_programmatic.py defines non-empty HIDDEN_CASES")


def check_required_files(task_dir: Path, spec: TypeSpec, task_type: str, report: Report) -> None:
    for rel in ALWAYS_REQUIRED:
        if (task_dir / rel).is_file():
            report.passed("files", f"{rel} exists")
        else:
            report.fail("files", f"{rel} is missing (required for all types)")

    if spec.hidden_cases:
        check_hidden_cases(task_dir, task_type, report)

    if spec.design_md:
        if (task_dir / "solution" / "design.md").is_file():
            report.passed("files", "solution/design.md exists")
        else:
            report.fail("files", f"solution/design.md is missing (required for {task_type})")

    data_dir = task_dir / "environment" / "data"
    if spec.data_dir == "required":
        if is_nonempty_dir(data_dir):
            report.passed("files", "environment/data/ exists and is non-empty")
        else:
            report.fail("files", f"environment/data/ missing or empty (required for {task_type})")

    if spec.broken_project:
        broken = data_dir / "broken_project"
        if is_nonempty_dir(broken):
            report.passed("files", "environment/data/broken_project/ exists and is non-empty")
        else:
            report.fail(
                "files",
                f"environment/data/broken_project/ missing or empty (required for {task_type})",
            )

    sol = task_dir / "solution"
    pngs = sorted(sol.glob("*.png")) + sorted(sol.glob("figures/*.png")) if sol.is_dir() else []
    if spec.png_min > 0 and len(pngs) < spec.png_min:
        report.fail(
            "files",
            f"solution figures (*.png or figures/*.png): found {len(pngs)}, "
            f"{task_type} requires at least {spec.png_min}",
        )
    elif spec.png_max is not None and len(pngs) > spec.png_max:
        report.warn(
            "files",
            f"solution figures: found {len(pngs)}, {task_type} figure budget is at most {spec.png_max}",
        )
    elif spec.png_min > 0:
        report.passed("files", f"solution figures: found {len(pngs)} figure(s)")


def iter_task_files(task_dir: Path) -> list[Path]:
    # eval/ holds committed baseline runs (agent output), not task-authored files.
    skip = {"__pycache__", ".git", "eval"}
    return sorted(
        p for p in task_dir.rglob("*")
        if p.is_file() and not (skip & set(p.parts))
    )


def check_python_compiles(task_dir: Path, report: Report) -> None:
    py_files = [p for p in iter_task_files(task_dir) if p.suffix == ".py"]
    if not py_files:
        report.warn("python", "no .py files found under the task directory")
        return
    for path in py_files:
        rel = path.relative_to(task_dir)
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
            report.passed("python", f"{rel} compiles")
        except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
            report.fail("python", f"{rel} does not compile: {exc}")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def check_json_parses(task_dir: Path, report: Report) -> dict[Path, Any]:
    parsed: dict[Path, Any] = {}
    for path in iter_task_files(task_dir):
        if path.suffix != ".json":
            continue
        rel = path.relative_to(task_dir)
        try:
            parsed[path] = load_json(path)
            report.passed("json", f"{rel} parses")
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            report.fail("json", f"{rel} does not parse: {exc}")
    return parsed


def check_rubric(task_dir: Path, spec: TypeSpec, parsed: dict[Path, Any], report: Report) -> None:
    path = task_dir / "tests" / "rubric.json"
    data = parsed.get(path)
    if data is None:
        return
    rubrics = data.get("rubrics") if isinstance(data, dict) else None
    if not isinstance(rubrics, list):
        report.fail("rubric", "tests/rubric.json must have a top-level 'rubrics' array")
        return

    n = len(rubrics)
    if spec.rubric_min <= n <= spec.rubric_max:
        report.passed("rubric", f"{n} criteria (allowed {spec.rubric_min}-{spec.rubric_max})")
    else:
        report.fail("rubric", f"{n} criteria, expected {spec.rubric_min}-{spec.rubric_max}")

    ids = [item.get("id") for item in rubrics if isinstance(item, dict)]
    if ids == list(range(1, n + 1)):
        report.passed("rubric", "ids are sequential from 1")
    else:
        report.fail("rubric", "ids must be sequential integers starting at 1")

    missing_fields: list[str] = []
    bad_weights: list[str] = []
    bad_categories: list[str] = []
    categories: set[str] = set()
    negative_found = False
    todo_items: list[str] = []
    for i, item in enumerate(rubrics, start=1):
        if not isinstance(item, dict):
            missing_fields.append(f"item {i} is not an object")
            continue
        for key in ("category", "weight", "criterion", "description"):
            if key not in item:
                missing_fields.append(f"item {i} missing '{key}'")
        weight = item.get("weight")
        if not (isinstance(weight, int) and not isinstance(weight, bool) and 1 <= weight <= 5):
            bad_weights.append(f"item {i} weight={weight!r}")
        category = item.get("category")
        if category in ALLOWED_CATEGORIES:
            categories.add(category)
        else:
            bad_categories.append(f"item {i} category={category!r}")
        criterion = str(item.get("criterion", ""))
        description = str(item.get("description", ""))
        if NEGATIVE_RE.search(criterion) or NEGATIVE_RE.search(description):
            negative_found = True
        if "TODO:" in criterion or "TODO:" in description:
            todo_items.append(f"item {i}")

    if missing_fields:
        report.fail("rubric", "missing fields: " + "; ".join(missing_fields[:5]))
    else:
        report.passed("rubric", "every item has category, weight, criterion, description")
    if bad_weights:
        report.fail("rubric", "weights must be integers 1-5: " + "; ".join(bad_weights[:5]))
    else:
        report.passed("rubric", "all weights are integers 1-5")
    valid_weights = [
        item["weight"] for item in rubrics
        if isinstance(item, dict) and isinstance(item.get("weight"), int)
        and not isinstance(item.get("weight"), bool)
    ]
    if valid_weights and len(set(valid_weights)) == 1:
        report.warn(
            "rubric",
            f"all {len(valid_weights)} weights are identical ({valid_weights[0]}); "
            "vary weights and reserve 5 for the central criteria",
        )
    elif valid_weights and max(valid_weights) < 4:
        report.warn(
            "rubric",
            f"no criterion has weight >= 4 (max is {max(valid_weights)}); "
            "give the central criteria more weight than peripheral ones",
        )
    else:
        report.passed("rubric", "weights vary with a high-weight central criterion")
    if bad_categories:
        report.fail("rubric", "unknown categories: " + "; ".join(bad_categories[:5]))
    else:
        report.passed("rubric", "all categories are from the allowed five")
    if len(categories) >= 3:
        report.passed("rubric", f"spans {len(categories)} categories (need at least 3)")
    else:
        report.fail("rubric", f"spans only {len(categories)} categories, need at least 3")
    if negative_found:
        report.passed("rubric", "contains at least one negative criterion (Must NOT)")
    else:
        report.fail("rubric", "no negative criterion found (need at least one 'Must NOT')")
    if todo_items:
        report.fail("rubric", "TODO: left in criteria: " + ", ".join(todo_items[:10]))
    else:
        report.passed("rubric", "no TODO: markers in criteria")


def check_tags(toml_data: Optional[dict[str, Any]], report: Report) -> None:
    if toml_data is None:
        return
    metadata = toml_data.get("metadata")
    if not isinstance(metadata, dict):
        return
    tags = metadata.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        report.fail("labels", "task.toml [metadata] tags must be a list of strings")
        return
    missing = [
        t for t in TAXONOMIES
        if not any(tag.startswith(f"{t}-") for tag in tags)
    ]
    if missing:
        report.fail("labels", "taxonomies with no tag: " + ", ".join(missing))
    else:
        report.passed("labels", "at least one tag per taxonomy (COG/TOOL/DATA/INT/TSK)")


def check_dockerfile(task_dir: Path, report: Report) -> None:
    path = task_dir / "environment" / "Dockerfile"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("dockerfile", f"environment/Dockerfile is not readable as UTF-8: {exc}")
        return
    data_dir = task_dir / "environment" / "data"
    has_copy = COPY_DATA_RE.search(text) is not None
    if is_nonempty_dir(data_dir):
        if has_copy:
            report.passed("dockerfile", "COPY data/ /home/agent/data/ present")
        else:
            report.fail(
                "dockerfile",
                "environment/data/ is non-empty but Dockerfile has no COPY data/ /home/agent/data line",
            )
    elif has_copy:
        report.warn(
            "dockerfile",
            "Dockerfile copies data/ but environment/data/ is missing or empty; docker build will fail",
        )
    if INSTALL_RE.search(text):
        report.passed("dockerfile", "installs packages beyond the base image")
    else:
        report.warn("dockerfile", "no install commands found; base image only")


def check_instruction_md(task_dir: Path, report: Report) -> None:
    path = task_dir / "instruction.md"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("instruction", f"instruction.md is not readable as UTF-8: {exc}")
        return
    if "**Execution mode:**" in text:
        report.passed("instruction", "instruction.md contains the standard preamble (Execution mode)")
    else:
        report.warn("instruction", "instruction.md has no '**Execution mode:**' standard preamble")
    if re.search(r"^##\s+Deliverables\b", text, re.MULTILINE):
        report.passed("instruction", "instruction.md has a '## Deliverables' heading")
    else:
        report.warn("instruction", "instruction.md has no '## Deliverables' heading")


def authored_files(task_dir: Path) -> list[Path]:
    paths: list[Path] = [
        task_dir / "instruction.md",
        task_dir / "README.md",
        task_dir / "task.toml",
    ]
    for root in (task_dir / "tests", task_dir / "solution"):
        if root.is_dir():
            paths.extend(
                p for p in sorted(root.rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts
            )
    return [p for p in paths if p.is_file() and p.suffix not in BINARY_SUFFIXES]


def check_placeholders(task_dir: Path, report: Report) -> None:
    offenders: list[str] = []
    for path in authored_files(task_dir):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        # Only unfilled template placeholders ({{UPPER_SNAKE}}), not Python
        # str.format / f-string brace escaping ({{, {{value}}) in real code.
        if PLACEHOLDER_RE.search(text):
            offenders.append(str(path.relative_to(task_dir)))
    if offenders:
        report.fail("placeholders", "files still contain '{{' placeholders: " + ", ".join(offenders))
    else:
        report.passed("placeholders", "no '{{' template placeholders in authored files")

    instruction = task_dir / "instruction.md"
    if instruction.is_file():
        try:
            if "<!--" in instruction.read_text(encoding="utf-8"):
                report.warn("placeholders", "instruction.md still contains HTML comments (<!--)")
            else:
                report.passed("placeholders", "instruction.md has no leftover HTML comments")
        except UnicodeDecodeError:
            report.fail("placeholders", "instruction.md is not readable as UTF-8")


def check_task_id_consistency(task_dir: Path, toml_data: Optional[dict[str, Any]], report: Report) -> None:
    """Warn when a task id other than task.toml [metadata].task_id appears in authored
    files (a stale id left over from migration)."""
    if toml_data is None:
        return
    metadata = toml_data.get("metadata")
    if not isinstance(metadata, dict):
        return
    task_id = metadata.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        report.warn("task_id", "[metadata] task_id missing; cannot cross-check for stale ids")
        return
    others: dict[str, set[str]] = {}
    for path in authored_files(task_dir):
        if path.name == "task.toml":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for found in set(TASK_ID_RE.findall(text)):
            if found != task_id:
                others.setdefault(found, set()).add(str(path.relative_to(task_dir)))
    if others:
        detail = "; ".join(
            f"{mid} in {', '.join(sorted(files)[:3])}" for mid, files in list(others.items())[:5]
        )
        report.warn("task_id", f"task_id is {task_id!r} but other id(s) appear in authored files: {detail}")
    else:
        report.passed("task_id", f"task_id {task_id!r} is consistent across authored files")


def check_schema_consistency(
    task_dir: Path, toml_data: Optional[dict[str, Any]], parsed: dict[Path, Any], report: Report
) -> None:
    """Warn on off-template [expected_output.schema] keys and on answer_json_keys that
    do not match solution/answer.json's top-level keys."""
    if toml_data is None:
        return
    eo = toml_data.get("expected_output")
    schema = eo.get("schema") if isinstance(eo, dict) else None
    if not isinstance(schema, dict):
        return
    allowed = {"answer_json_keys", "code_files", "figures", "report_sections"}
    extra = [k for k in schema if k not in allowed]
    if extra:
        report.warn(
            "schema",
            "off-template [expected_output.schema] keys (skill defines only "
            "answer_json_keys/code_files/figures/report_sections): " + ", ".join(sorted(extra)),
        )
    keys = schema.get("answer_json_keys")
    ans = parsed.get(task_dir / "solution" / "answer.json")
    if isinstance(keys, list) and isinstance(ans, dict):
        declared = {k for k in keys if isinstance(k, str)}
        actual = set(ans.keys())
        missing, extra_ans = declared - actual, actual - declared
        if missing or extra_ans:
            bits = []
            if missing:
                bits.append("declared but absent from answer.json: " + ", ".join(sorted(missing)))
            if extra_ans:
                bits.append("in answer.json but not declared: " + ", ".join(sorted(extra_ans)))
            report.warn("schema", "answer_json_keys mismatch — " + "; ".join(bits))
        else:
            report.passed("schema", "answer_json_keys match solution/answer.json top-level keys")


def check_testsh_weights(task_dir: Path, toml_data: Optional[dict[str, Any]], report: Report) -> None:
    """Warn when tests/test.sh does not reference the eval_config reward weights (a
    silent programmatic/judge weight mismatch)."""
    if toml_data is None:
        return
    ev = toml_data.get("eval_config")
    if not isinstance(ev, dict):
        return
    pw, jw = ev.get("programmatic_weight"), ev.get("llm_judge_weight")
    if not (isinstance(pw, (int, float)) and isinstance(jw, (int, float))):
        return
    path = task_dir / "tests" / "test.sh"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return

    def variants(x: float) -> set[str]:
        g = f"{x:g}"
        out = {g, f"{x:.2f}"}
        if g.startswith("0."):
            out.add(g[1:])
        return out

    pw_found = any(v in text for v in variants(pw))
    jw_found = any(v in text for v in variants(jw))
    if pw_found and jw_found:
        report.passed("test.sh", f"test.sh references the eval_config weights ({pw}/{jw})")
    else:
        missing = []
        if not pw_found:
            missing.append(f"programmatic_weight {pw}")
        if not jw_found:
            missing.append(f"llm_judge_weight {jw}")
        report.warn(
            "test.sh",
            "test.sh does not appear to use eval_config " + " or ".join(missing)
            + "; confirm the reward combination matches task.toml",
        )


def print_report(report: Report, task_dir: Path, task_type: str) -> None:
    print(f"Task: {task_dir}")
    print(f"Type: {task_type}")
    for status in ("PASS", "WARN", "FAIL"):
        rows = [r for r in report.results if r["status"] == status]
        if not rows:
            continue
        print(f"\n{status} ({len(rows)})")
        for r in rows:
            print(f"  [{r['check']}] {r['message']}")
    counts = {s: sum(1 for r in report.results if r["status"] == s) for s in ("PASS", "WARN", "FAIL")}
    verdict = "FAIL" if report.has_fail else "PASS"
    print(f"\nResult: {verdict} ({counts['PASS']} pass, {counts['WARN']} warn, {counts['FAIL']} fail)")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate an Agentic SciCode task directory.")
    parser.add_argument("task_dir", type=Path)
    parser.add_argument("--type", dest="task_type", default=None,
                        help="Task type; snake_case or kebab-case accepted.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = parser.parse_args(argv)

    task_dir: Path = args.task_dir.resolve()
    if not task_dir.is_dir():
        print(f"error: {task_dir} is not a directory", file=sys.stderr)
        return 1

    report = Report()
    toml_data = load_task_toml(task_dir, report)
    toml_type: Optional[str] = None
    if toml_data is not None:
        toml_type = check_task_toml(toml_data, report)

    task_type: Optional[str] = None
    if args.task_type is not None:
        task_type = normalize_type(args.task_type)
        if task_type is None:
            print(
                f"error: unknown task type {args.task_type!r}; expected one of: "
                + ", ".join(sorted(set(TYPE_SPECS))),
                file=sys.stderr,
            )
            return 1
    else:
        task_type = toml_type
        if task_type is None and not report.has_fail:
            print(
                "error: no --type given and task_type not found in task.toml [metadata]; "
                "pass --type <task_type>",
                file=sys.stderr,
            )
            return 1

    if task_type is not None:
        spec = TYPE_SPECS[task_type]
        check_required_files(task_dir, spec, task_type, report)
        check_python_compiles(task_dir, report)
        parsed = check_json_parses(task_dir, report)
        check_rubric(task_dir, spec, parsed, report)
        check_tags(toml_data, report)
        if toml_data is not None:
            check_task_toml_schema(toml_data, task_type, report)
            check_task_id_consistency(task_dir, toml_data, report)
            check_schema_consistency(task_dir, toml_data, parsed, report)
            check_testsh_weights(task_dir, toml_data, report)
        check_instruction_md(task_dir, report)
        check_dockerfile(task_dir, report)
        check_placeholders(task_dir, report)

    exit_code = 1 if report.has_fail else 0
    if args.json:
        payload = {
            "task_dir": str(task_dir),
            "task_type": task_type,
            "results": report.results,
            "counts": {
                s: sum(1 for r in report.results if r["status"] == s)
                for s in ("PASS", "WARN", "FAIL")
            },
            "exit_code": exit_code,
        }
        print(json.dumps(payload, indent=2))
    else:
        print_report(report, task_dir, task_type or "unknown")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
