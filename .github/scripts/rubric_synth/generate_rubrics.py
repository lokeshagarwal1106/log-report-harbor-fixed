#!/usr/bin/env python3
"""Generate SciCode task rubrics with Codex CLI."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
PROMPT_DIR = ROOT / "prompt"
RUN_DIR = ROOT / "runs"

SCI_RUBRIC_GUIDANCE = PROMPT_DIR / "sci_rubric_guidance.md"
STANDARD_ADDENDUM = PROMPT_DIR / "prompt_addendum.md"
ADVERSARIAL_ADDENDUM = PROMPT_DIR / "prompt_addendum_adversarial.md"

DEFAULT_MODEL = "gpt-5.5"
DEFAULT_REASONING_EFFORT = "medium"
DEFAULT_SERVICE_TIER = "fast"
DEFAULT_EVAL_MODEL = "gpt-5"
DEFAULT_EVAL_MODEL_FALLBACK = "gpt-5.5"
DEFAULT_MAX_REVIEW_LOOPS = 5

NO_IMPROVEMENTS = "No Improvements are needed"

CATEGORIES = (
    "Scientific Correctness",
    "Source Grounding",
    "Execution & Validation",
    "Communication",
    "Completeness",
)

CALIBRATION_LEAK_PATTERNS = (
    re.compile(r"\beval[/\\]", re.IGNORECASE),
    re.compile(r"\bgpt-?5\b", re.IGNORECASE),
    re.compile(r"\bcalibration\b", re.IGNORECASE),
    re.compile(r"\bsupplied\s+gpt\b", re.IGNORECASE),
)

SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
}

SKIP_FILE_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
}


@dataclass(frozen=True)
class TaskPaths:
    root: Path
    name: str
    eval_model: str
    instruction: Path
    data_dir: Path
    tests_dir: Path
    check_programmatic: Path | None
    rubric_json: Path
    golden_solution: Path | None
    eval_trajectory: Path | None
    eval_results_dir: Path | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generate SciCode rubric JSON for a task directory. The primary "
            "output is <task_dir>/tests/rubric.json."
        )
    )
    parser.add_argument(
        "task_dir",
        type=Path,
        help="Path to a SciCode task directory containing instruction.md and data/.",
    )
    parser.add_argument(
        "--standard-only",
        action="store_true",
        help="Generate only the 10 standard rubrics.",
    )
    parser.add_argument(
        "--adversarial-only",
        action="store_true",
        help=(
            "Skip standard generation and use the existing tests/rubric.json "
            "first 10 items as the standard set."
        ),
    )
    parser.add_argument(
        "--eval-model",
        default=None,
        help=(
            "Eval folder name under eval/ used for adversarial mode. Defaults "
            f"to {DEFAULT_EVAL_MODEL}, falling back to {DEFAULT_EVAL_MODEL_FALLBACK} "
            f"when {DEFAULT_EVAL_MODEL} is not present."
        ),
    )
    parser.add_argument(
        "--max-review-loops",
        type=int,
        default=DEFAULT_MAX_REVIEW_LOOPS,
        help=(
            "Maximum review loops after each generation stage. Set to 0 to "
            "skip review loops."
        ),
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Codex model for rubric generation.",
    )
    parser.add_argument(
        "--reasoning-effort",
        default=DEFAULT_REASONING_EFFORT,
        help="Codex model_reasoning_effort value.",
    )
    parser.add_argument(
        "--service-tier",
        default=DEFAULT_SERVICE_TIER,
        help="Codex service_tier value.",
    )
    parser.add_argument(
        "--key",
        action="store_true",
        help=(
            "Force authentication with the API key in .env. Fail if no "
            "openai-key/openai-api-key entry is present; do not use an existing "
            "Codex login."
        ),
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Do not back up an existing tests/rubric.json before overwriting.",
    )

    args = parser.parse_args()
    if args.standard_only and args.adversarial_only:
        parser.error("--standard-only and --adversarial-only are mutually exclusive")
    if args.max_review_loops < 0:
        parser.error("--max-review-loops must be non-negative")
    return args


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path: Path, data: dict[str, Any]) -> None:
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def xml_block(tag: str, content: str, **attrs: str) -> str:
    attr_text = "".join(f' {key}="{value}"' for key, value in attrs.items())
    return f"<{tag}{attr_text}>\n{content.rstrip()}\n</{tag}>"


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())
    slug = slug.strip(".-")
    return slug or "task"


def require_file(path: Path, label: str) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"{label} is required and must be a file: {path}")
    return path


def require_dir(path: Path, label: str) -> Path:
    if not path.is_dir():
        raise NotADirectoryError(f"{label} is required and must be a directory: {path}")
    return path


def eval_model_has_required_inputs(root: Path, eval_model: str) -> bool:
    eval_root = root / "eval" / eval_model
    return (
        (eval_root / "run" / "trajectory.json").is_file()
        and (eval_root / "results").is_dir()
    )


def resolve_eval_model(
    root: Path,
    requested_eval_model: str | None,
    require_adversarial_inputs: bool,
) -> str:
    if requested_eval_model:
        return requested_eval_model

    if eval_model_has_required_inputs(root, DEFAULT_EVAL_MODEL):
        return DEFAULT_EVAL_MODEL
    if eval_model_has_required_inputs(root, DEFAULT_EVAL_MODEL_FALLBACK):
        return DEFAULT_EVAL_MODEL_FALLBACK

    if require_adversarial_inputs:
        raise FileNotFoundError(
            "No default eval inputs found. Expected either "
            f"eval/{DEFAULT_EVAL_MODEL}/run/trajectory.json plus results/ or "
            f"eval/{DEFAULT_EVAL_MODEL_FALLBACK}/run/trajectory.json plus results/ under {root}"
        )

    return DEFAULT_EVAL_MODEL


def discover_task(
    task_dir: Path,
    eval_model: str | None,
    require_standard_inputs: bool,
    require_adversarial_inputs: bool,
) -> TaskPaths:
    root = task_dir.expanduser().resolve(strict=True)
    require_dir(root, "task directory")
    resolved_eval_model = resolve_eval_model(
        root,
        eval_model,
        require_adversarial_inputs,
    )

    instruction = require_file(root / "instruction.md", "instruction.md")
    data_dir = require_dir(root / "data", "data/")
    tests_dir = require_dir(root / "tests", "tests/")
    check_programmatic = tests_dir / "check_programmatic.py"
    if not check_programmatic.is_file():
        # Keep the checker optional here so rubric synthesis can inspect incomplete
        # drafts; canonical task validation requires it for every task type.
        check_programmatic = None
    rubric_json = tests_dir / "rubric.json"

    golden_solution = root / "golden_solution.md"
    if require_standard_inputs:
        require_file(golden_solution, "golden_solution.md")
    elif not golden_solution.is_file():
        golden_solution = None

    eval_root = root / "eval" / resolved_eval_model
    eval_trajectory = eval_root / "run" / "trajectory.json"
    eval_results_dir = eval_root / "results"
    if require_adversarial_inputs:
        require_file(eval_trajectory, f"eval/{resolved_eval_model}/run/trajectory.json")
        require_dir(eval_results_dir, f"eval/{resolved_eval_model}/results")
    elif not eval_trajectory.is_file() or not eval_results_dir.is_dir():
        eval_trajectory = None
        eval_results_dir = None

    return TaskPaths(
        root=root,
        name=root.name,
        eval_model=resolved_eval_model,
        instruction=instruction,
        data_dir=data_dir,
        tests_dir=tests_dir,
        check_programmatic=check_programmatic,
        rubric_json=rubric_json,
        golden_solution=golden_solution,
        eval_trajectory=eval_trajectory,
        eval_results_dir=eval_results_dir,
    )


def should_skip_dir(name: str) -> bool:
    return name in SKIP_DIR_NAMES


def should_skip_file(rel_path: Path) -> bool:
    if rel_path.as_posix() == "tests/rubric.json":
        return True
    if rel_path.suffix.lower() in SKIP_FILE_SUFFIXES:
        return True
    return False


def detect_file_kind(path: Path) -> str:
    try:
        sample = path.read_bytes()[:4096]
    except OSError:
        return "unknown"
    if b"\x00" in sample:
        return "binary"
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    return "text"


def copy_file_with_manifest(
    src: Path,
    dst: Path,
    rel_path: Path,
    manifest: list[dict[str, Any]],
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    manifest.append(
        {
            "path": rel_path.as_posix(),
            "bytes": src.stat().st_size,
            "kind": detect_file_kind(src),
        }
    )


def copy_relative_path(
    task_root: Path,
    context_root: Path,
    rel_path: str,
    manifest: list[dict[str, Any]],
) -> None:
    src = task_root / rel_path
    if not src.exists():
        return

    if src.is_file():
        rel = src.relative_to(task_root)
        if not should_skip_file(rel):
            copy_file_with_manifest(src, context_root / rel, rel, manifest)
        return

    for current_root, dir_names, file_names in os.walk(src):
        current = Path(current_root)
        dir_names[:] = sorted(
            name for name in dir_names if not should_skip_dir(name)
        )
        rel_current = current.relative_to(task_root)
        (context_root / rel_current).mkdir(parents=True, exist_ok=True)

        for file_name in sorted(file_names):
            file_path = current / file_name
            rel = file_path.relative_to(task_root)
            if should_skip_file(rel):
                continue
            copy_file_with_manifest(file_path, context_root / rel, rel, manifest)


def render_manifest(manifest: list[dict[str, Any]]) -> str:
    rows = sorted(manifest, key=lambda item: item["path"])
    lines = [
        "# Context Manifest",
        "",
        "| Path | Bytes | Kind |",
        "|---|---:|---|",
    ]
    for item in rows:
        lines.append(f"| `{item['path']}` | {item['bytes']} | {item['kind']} |")
    lines.append("")
    return "\n".join(lines)


def build_context(
    task: TaskPaths,
    mode: str,
    context_root: Path,
    phase_dir: Path,
    eval_model: str,
    standard_rubrics: dict[str, Any] | None = None,
) -> None:
    manifest: list[dict[str, Any]] = []

    common_paths = [
        "instruction.md",
        "data",
        "tests",
        "task.toml",
        "browsing_sources.md",
        "source_dataset.md",
        "environment/Dockerfile",
    ]
    for rel_path in common_paths:
        copy_relative_path(task.root, context_root, rel_path, manifest)

    if mode == "standard":
        copy_relative_path(task.root, context_root, "golden_solution.md", manifest)
        copy_relative_path(task.root, context_root, "solution", manifest)
    elif mode == "adversarial":
        if standard_rubrics is None:
            raise ValueError("adversarial context requires standard_rubrics")
        write_json(context_root / "existing_standard_rubric.json", standard_rubrics)
        manifest.append(
            {
                "path": "existing_standard_rubric.json",
                "bytes": (context_root / "existing_standard_rubric.json").stat().st_size,
                "kind": "text",
            }
        )
        copy_relative_path(
            task.root,
            context_root,
            f"eval/{eval_model}/run/trajectory.json",
            manifest,
        )
        copy_relative_path(
            task.root,
            context_root,
            f"eval/{eval_model}/results",
            manifest,
        )
    else:
        raise ValueError(f"unknown context mode: {mode}")

    manifest_text = render_manifest(manifest)
    write_text(context_root / "CONTEXT_MANIFEST.md", manifest_text)
    write_text(phase_dir / "context-manifest.md", manifest_text)


def parse_json_output(raw: str, label: str) -> dict[str, Any]:
    text = raw.strip()
    if not text:
        raise ValueError(f"{label} output is empty")
    if text.startswith("```") or text.endswith("```"):
        raise ValueError(f"{label} output must be raw JSON, not a markdown code fence")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} output is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} output must be a JSON object")
    return data


def normalize_criterion(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def validate_rubric_set(
    data: dict[str, Any],
    mode: str,
    existing_standard: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rubrics = data.get("rubrics")
    if not isinstance(rubrics, list):
        raise ValueError("rubric JSON must contain a top-level rubrics array")

    if mode == "standard":
        expected_count = 10
        expected_ids = list(range(1, 11))
        expected_counts = Counter({category: 2 for category in CATEGORIES})
    elif mode == "adversarial":
        expected_count = 10
        expected_ids = list(range(11, 21))
        expected_counts = Counter({category: 2 for category in CATEGORIES})
    elif mode == "final":
        expected_count = 20
        expected_ids = list(range(1, 21))
        expected_counts = Counter({category: 4 for category in CATEGORIES})
    else:
        raise ValueError(f"unknown validation mode: {mode}")

    if len(rubrics) != expected_count:
        raise ValueError(
            f"{mode} rubric count must be exactly {expected_count}, got {len(rubrics)}"
        )

    ids = [item.get("id") if isinstance(item, dict) else None for item in rubrics]
    if ids != expected_ids:
        raise ValueError(f"{mode} rubric ids must be {expected_ids}, got {ids}")

    category_counts: Counter[str] = Counter()
    normalized_criteria: list[str] = []
    existing_norms: set[str] = set()
    if existing_standard is not None:
        existing_norms = {
            normalize_criterion(item["criterion"])
            for item in existing_standard["rubrics"]
            if isinstance(item, dict) and isinstance(item.get("criterion"), str)
        }

    for index, item in enumerate(rubrics, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"rubric item {index} must be a JSON object")

        missing = [
            key
            for key in ("id", "category", "weight", "criterion", "description")
            if key not in item
        ]
        if missing:
            raise ValueError(f"rubric item {index} is missing {missing}")

        category = item["category"]
        if category not in CATEGORIES:
            raise ValueError(
                f"rubric item {index} has invalid category {category!r}; "
                f"expected one of {list(CATEGORIES)}"
            )
        category_counts[category] += 1

        weight = item["weight"]
        if isinstance(weight, bool) or not isinstance(weight, int) or not (1 <= weight <= 5):
            raise ValueError(f"rubric item {index} weight must be an integer from 1 to 5")

        for key in ("criterion", "description"):
            value = item[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"rubric item {index} {key} must be a non-empty string")

        if "source" in item and (
            not isinstance(item["source"], str) or not item["source"].strip()
        ):
            raise ValueError(f"rubric item {index} source must be a non-empty string")

        if "process_evaluation" in item and not isinstance(
            item["process_evaluation"], bool
        ):
            raise ValueError(f"rubric item {index} process_evaluation must be boolean")

        if mode in {"adversarial", "final"} and int(item["id"]) >= 11:
            checked_text = "\n".join(
                str(item.get(key, ""))
                for key in ("criterion", "description", "source")
            )
            for pattern in CALIBRATION_LEAK_PATTERNS:
                if pattern.search(checked_text):
                    raise ValueError(
                        f"adversarial rubric item {item['id']} leaks calibration-only "
                        f"wording matching {pattern.pattern!r}; final rubrics must "
                        "refer to future attempts and their submitted artifacts"
                    )

        normalized = normalize_criterion(item["criterion"])
        if not normalized:
            raise ValueError(f"rubric item {index} criterion normalizes to empty text")
        normalized_criteria.append(normalized)
        if mode == "adversarial" and normalized in existing_norms:
            raise ValueError(
                f"adversarial rubric item {index} duplicates an existing standard criterion"
            )

    duplicates = [
        criterion
        for criterion, count in Counter(normalized_criteria).items()
        if count > 1
    ]
    if duplicates:
        raise ValueError(f"{mode} rubric contains duplicate criteria: {duplicates[:3]}")

    if category_counts != expected_counts:
        raise ValueError(
            f"{mode} rubric category counts must be {dict(expected_counts)}, "
            f"got {dict(category_counts)}"
        )

    if mode == "final":
        first_half = Counter(item["category"] for item in rubrics[:10])
        second_half = Counter(item["category"] for item in rubrics[10:])
        half_expected = Counter({category: 2 for category in CATEGORIES})
        if first_half != half_expected:
            raise ValueError(
                f"final rubric ids 1-10 must contain 2 per category, got {dict(first_half)}"
            )
        if second_half != half_expected:
            raise ValueError(
                f"final rubric ids 11-20 must contain 2 per category, got {dict(second_half)}"
            )

    return {"rubrics": rubrics}


def load_existing_standard_rubrics(path: Path) -> dict[str, Any]:
    require_file(path, "existing tests/rubric.json")
    data = parse_json_output(read_text(path), "existing tests/rubric.json")
    rubrics = data.get("rubrics")
    if not isinstance(rubrics, list) or len(rubrics) not in {10, 20}:
        raise ValueError(
            "existing tests/rubric.json must contain either 10 standard items "
            "or 20 final items for --adversarial-only"
        )
    standard = {"rubrics": rubrics[:10]}
    return validate_rubric_set(standard, "standard")


def compact_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def base_generation_instructions(
    task: TaskPaths,
    mode: str,
    context_root: Path,
    eval_model: str,
) -> list[str]:
    if mode == "standard":
        visible = (
            "You are in a read-only context that includes instruction.md, data/, "
            "tests/, golden_solution.md, and any available reference solution files."
        )
        warning = "The eval/ folder is intentionally not available in this phase."
    else:
        visible = (
            "You are in a read-only context that includes instruction.md, data/, "
            "tests/, existing_standard_rubric.json, eval run trajectory, and eval results."
        )
        warning = (
            "golden_solution.md and solution/ are intentionally not available in "
            "this adversarial phase."
        )
    inspect_instruction = (
        "You must inspect the available folders when they are relevant. Always "
        "inspect data/."
    )
    if mode == "adversarial":
        inspect_instruction += (
            f" Inspect eval/{eval_model}/run/trajectory.json and "
            f"eval/{eval_model}/results/ before writing failure-targeted rubrics."
        )

    return [
        "# Task",
        f"Generate SciCode rubric JSON for task `{task.name}`.",
        visible,
        f"Read-only context root: {context_root}",
        warning,
        inspect_instruction,
        "",
    ]


def build_standard_prompt(task: TaskPaths, context_root: Path) -> str:
    assert task.golden_solution is not None
    parts = base_generation_instructions(task, "standard", context_root, DEFAULT_EVAL_MODEL)
    parts.extend(
        [
            "# SciCode Rubric Guidance",
            xml_block(
                "sci_rubric_guidance",
                read_text(SCI_RUBRIC_GUIDANCE),
                path=str(SCI_RUBRIC_GUIDANCE),
            ),
            "",
            "# Standard Addendum",
            xml_block(
                "standard_addendum",
                read_text(STANDARD_ADDENDUM),
                path=str(STANDARD_ADDENDUM),
            ),
            "",
            "# instruction.md",
            xml_block("instruction_md", read_text(task.instruction), path="instruction.md"),
            "",
            "# golden_solution.md",
            xml_block(
                "golden_solution_md",
                read_text(task.golden_solution),
                path="golden_solution.md",
            ),
            "",
            "# Output Contract",
            "Return only one raw JSON object. Do not wrap it in a code fence.",
            "The JSON object must have exactly this top-level shape: {\"rubrics\": [...]}.",
            "Generate exactly 10 rubrics, ids 1 through 10.",
            "Use exactly 2 rubrics per SciCode category.",
        ]
    )
    return "\n".join(parts).rstrip() + "\n"


def build_standard_review_prompt(
    task: TaskPaths,
    context_root: Path,
    current_rubrics: dict[str, Any],
) -> str:
    assert task.golden_solution is not None
    parts = base_generation_instructions(task, "standard", context_root, DEFAULT_EVAL_MODEL)
    parts.extend(
        [
            "# Review Task",
            (
                "Re-check whether the current 10 standard rubrics are fully valid "
                "under the SciCode guidance and standard addendum."
            ),
            (
                f"If no improvements are needed, answer exactly: {NO_IMPROVEMENTS}"
            ),
            (
                "If any improvement can be made, return a complete replacement "
                "JSON object with exactly the same top-level shape and exactly "
                "10 rubrics, ids 1 through 10."
            ),
            "",
            "# SciCode Rubric Guidance",
            xml_block(
                "sci_rubric_guidance",
                read_text(SCI_RUBRIC_GUIDANCE),
                path=str(SCI_RUBRIC_GUIDANCE),
            ),
            "",
            "# Standard Addendum",
            xml_block(
                "standard_addendum",
                read_text(STANDARD_ADDENDUM),
                path=str(STANDARD_ADDENDUM),
            ),
            "",
            "# instruction.md",
            xml_block("instruction_md", read_text(task.instruction), path="instruction.md"),
            "",
            "# golden_solution.md",
            xml_block(
                "golden_solution_md",
                read_text(task.golden_solution),
                path="golden_solution.md",
            ),
            "",
            "# Current Rubrics",
            xml_block("current_rubrics", compact_json(current_rubrics)),
        ]
    )
    return "\n".join(parts).rstrip() + "\n"


def build_adversarial_prompt(
    task: TaskPaths,
    context_root: Path,
    eval_model: str,
    standard_rubrics: dict[str, Any],
) -> str:
    parts = base_generation_instructions(task, "adversarial", context_root, eval_model)
    parts.extend(
        [
            "# SciCode Rubric Guidance",
            xml_block(
                "sci_rubric_guidance",
                read_text(SCI_RUBRIC_GUIDANCE),
                path=str(SCI_RUBRIC_GUIDANCE),
            ),
            "",
            "# Adversarial Addendum",
            xml_block(
                "adversarial_addendum",
                read_text(ADVERSARIAL_ADDENDUM),
                path=str(ADVERSARIAL_ADDENDUM),
            ),
            "",
            "# instruction.md",
            xml_block("instruction_md", read_text(task.instruction), path="instruction.md"),
            "",
            "# Existing Standard Rubrics",
            xml_block("existing_standard_rubrics", compact_json(standard_rubrics)),
            "",
            "# Required Eval Inputs",
            f"Inspect eval/{eval_model}/run/trajectory.json.",
            f"Inspect eval/{eval_model}/results/.",
            "",
            "# Output Contract",
            "Return only one raw JSON object. Do not wrap it in a code fence.",
            "The JSON object must have exactly this top-level shape: {\"rubrics\": [...]}.",
            "Generate exactly 10 additional adversarial rubrics, ids 11 through 20.",
            "Use exactly 2 rubrics per SciCode category across these 10 additions.",
        ]
    )
    return "\n".join(parts).rstrip() + "\n"


def build_final_review_prompt(
    task: TaskPaths,
    context_root: Path,
    eval_model: str,
    current_rubrics: dict[str, Any],
) -> str:
    parts = base_generation_instructions(task, "adversarial", context_root, eval_model)
    parts.extend(
        [
            "# Final Review Task",
            (
                "Re-check whether the current 20 rubrics are fully valid, "
                "non-overlapping, and category-balanced."
            ),
            (
                "The first 10 are standard rubrics. The last 10 must target "
                "distinct GPT-5 failure modes visible in the supplied trajectory "
                "or results and should be expected to fail that GPT-5 run."
            ),
            (
                f"If no improvements are needed, answer exactly: {NO_IMPROVEMENTS}"
            ),
            (
                "If any improvement can be made, return a complete replacement "
                "JSON object with exactly 20 rubrics, ids 1 through 20."
            ),
            "",
            "# SciCode Rubric Guidance",
            xml_block(
                "sci_rubric_guidance",
                read_text(SCI_RUBRIC_GUIDANCE),
                path=str(SCI_RUBRIC_GUIDANCE),
            ),
            "",
            "# Adversarial Addendum",
            xml_block(
                "adversarial_addendum",
                read_text(ADVERSARIAL_ADDENDUM),
                path=str(ADVERSARIAL_ADDENDUM),
            ),
            "",
            "# instruction.md",
            xml_block("instruction_md", read_text(task.instruction), path="instruction.md"),
            "",
            "# Required Eval Inputs",
            f"Inspect eval/{eval_model}/run/trajectory.json.",
            f"Inspect eval/{eval_model}/results/.",
            "",
            "# Current 20 Rubrics",
            xml_block("current_rubrics", compact_json(current_rubrics)),
        ]
    )
    return "\n".join(parts).rstrip() + "\n"


def find_codex() -> str:
    codex = shutil.which("codex")
    if not codex:
        raise FileNotFoundError("Could not find 'codex' on PATH")
    return codex


def is_codex_logged_in(codex: str) -> bool:
    result = subprocess.run(
        [codex, "login", "status"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    status_text = result.stdout + result.stderr
    return result.returncode == 0 and "Logged in" in status_text


def load_env_api_key() -> str | None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return None

    for raw_line in read_text(env_path).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue

        normalized = key.strip().lower().replace("-", "_")
        if normalized in {"openai_key", "openai_api_key"}:
            value = value.strip().strip('"').strip("'")
            return value or None
    return None


def login_with_temp_api_key(
    codex: str, api_key: str
) -> tuple[dict[str, str], tempfile.TemporaryDirectory[str]]:
    temp_home = tempfile.TemporaryDirectory(prefix=".codex-rubrics-auth-", dir=ROOT)
    env = os.environ.copy()
    env["CODEX_HOME"] = temp_home.name

    result = subprocess.run(
        [codex, "login", "--with-api-key"],
        cwd=ROOT,
        env=env,
        input=api_key + "\n",
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        temp_home.cleanup()
        raise RuntimeError(
            "Codex API-key login failed. stdout:\n"
            f"{result.stdout}\n\nstderr:\n{result.stderr}"
        )
    return env, temp_home


def codex_env(
    codex: str,
    force_api_key: bool = False,
) -> tuple[dict[str, str], tempfile.TemporaryDirectory[str] | None, str]:
    if not force_api_key and is_codex_logged_in(codex):
        return os.environ.copy(), None, "existing Codex login"

    api_key = load_env_api_key()
    if not api_key:
        raise RuntimeError(
            "No openai-key/openai-api-key entry was found in .env"
            + ("; --key requires .env API-key authentication" if force_api_key else "")
        )

    env, temp_home = login_with_temp_api_key(codex, api_key)
    return env, temp_home, ".env API key via temporary Codex login"


def run_codex(
    prompt: str,
    context_root: Path,
    output_path: Path,
    args: argparse.Namespace,
) -> str:
    codex = find_codex()
    env, temp_home, auth_mode = codex_env(codex, force_api_key=args.key)
    print(f"Using {auth_mode}.", file=sys.stderr)
    print(
        "Running Codex CLI with "
        f"model={args.model}, service_tier={args.service_tier}, "
        f"model_reasoning_effort={args.reasoning_effort}.",
        file=sys.stderr,
    )

    cmd = [
        codex,
        "-a",
        "never",
        "exec",
        "--skip-git-repo-check",
        "-C",
        str(context_root),
        "-m",
        args.model,
        "-c",
        f'model_reasoning_effort="{args.reasoning_effort}"',
        "-c",
        f'service_tier="{args.service_tier}"',
        "-s",
        "read-only",
        "-o",
        str(output_path),
        "-",
    ]

    try:
        result = subprocess.run(
            cmd,
            cwd=context_root,
            env=env,
            input=prompt,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    finally:
        if temp_home is not None:
            temp_home.cleanup()

    if result.returncode != 0:
        raise RuntimeError(
            "Codex rubric generation failed. stdout:\n"
            f"{result.stdout}\n\nstderr:\n{result.stderr}"
        )

    if output_path.is_file():
        return read_text(output_path).strip()
    return result.stdout.strip()


def run_prompt(
    prompt: str,
    context_root: Path,
    phase_dir: Path,
    stem: str,
    args: argparse.Namespace,
) -> str:
    prompt_path = phase_dir / f"{stem}-prompt.md"
    raw_path = phase_dir / f"{stem}-raw.txt"
    write_text(prompt_path, prompt)
    raw = run_codex(prompt, context_root, raw_path, args)
    if not raw_path.exists():
        write_text(raw_path, raw + "\n")
    return raw.strip()


def preserve_invalid(phase_dir: Path, stem: str, raw: str, exc: Exception) -> None:
    write_text(phase_dir / f"{stem}-invalid.txt", raw + "\n")
    write_text(phase_dir / f"{stem}-error.txt", f"{type(exc).__name__}: {exc}\n")


def create_context_dir(run_dir: Path, mode: str) -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix=f"context-{mode}-", dir=run_dir)


def generate_standard(
    task: TaskPaths,
    run_dir: Path,
    args: argparse.Namespace,
) -> dict[str, Any]:
    phase_dir = run_dir / "standard"
    phase_dir.mkdir(parents=True, exist_ok=True)

    with create_context_dir(run_dir, "standard") as context_name:
        context_root = Path(context_name)
        build_context(task, "standard", context_root, phase_dir, args.eval_model)

        raw = run_prompt(
            build_standard_prompt(task, context_root),
            context_root,
            phase_dir,
            "generation-0",
            args,
        )
        try:
            current = validate_rubric_set(parse_json_output(raw, "standard generation"), "standard")
        except Exception as exc:
            preserve_invalid(phase_dir, "generation-0", raw, exc)
            raise
        write_json(phase_dir / "rubric-0.json", current)

        for iteration in range(1, args.max_review_loops + 1):
            raw = run_prompt(
                build_standard_review_prompt(task, context_root, current),
                context_root,
                phase_dir,
                f"review-{iteration}",
                args,
            )
            if raw.strip() == NO_IMPROVEMENTS:
                write_text(phase_dir / f"review-{iteration}-accepted.txt", raw + "\n")
                break
            try:
                current = validate_rubric_set(
                    parse_json_output(raw, f"standard review {iteration}"),
                    "standard",
                )
            except Exception as exc:
                preserve_invalid(phase_dir, f"review-{iteration}", raw, exc)
                raise
            write_json(phase_dir / f"rubric-{iteration}.json", current)

    return current


def combine_rubrics(
    standard: dict[str, Any],
    additions: dict[str, Any],
) -> dict[str, Any]:
    return {"rubrics": [*standard["rubrics"], *additions["rubrics"]]}


def generate_adversarial(
    task: TaskPaths,
    run_dir: Path,
    standard_rubrics: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, Any]:
    phase_dir = run_dir / "adversarial"
    phase_dir.mkdir(parents=True, exist_ok=True)

    with create_context_dir(run_dir, "adversarial") as context_name:
        context_root = Path(context_name)
        build_context(
            task,
            "adversarial",
            context_root,
            phase_dir,
            args.eval_model,
            standard_rubrics=standard_rubrics,
        )

        raw = run_prompt(
            build_adversarial_prompt(task, context_root, args.eval_model, standard_rubrics),
            context_root,
            phase_dir,
            "generation-0",
            args,
        )
        try:
            additions = validate_rubric_set(
                parse_json_output(raw, "adversarial generation"),
                "adversarial",
                existing_standard=standard_rubrics,
            )
            current = validate_rubric_set(
                combine_rubrics(standard_rubrics, additions),
                "final",
            )
        except Exception as exc:
            preserve_invalid(phase_dir, "generation-0", raw, exc)
            raise
        write_json(phase_dir / "additions-0.json", additions)
        write_json(phase_dir / "combined-0.json", current)

        for iteration in range(1, args.max_review_loops + 1):
            raw = run_prompt(
                build_final_review_prompt(task, context_root, args.eval_model, current),
                context_root,
                phase_dir,
                f"final-review-{iteration}",
                args,
            )
            if raw.strip() == NO_IMPROVEMENTS:
                write_text(phase_dir / f"final-review-{iteration}-accepted.txt", raw + "\n")
                break
            try:
                current = validate_rubric_set(
                    parse_json_output(raw, f"final review {iteration}"),
                    "final",
                )
            except Exception as exc:
                preserve_invalid(phase_dir, f"final-review-{iteration}", raw, exc)
                raise
            write_json(phase_dir / f"combined-{iteration}.json", current)

    return current


def backup_existing_rubric(task: TaskPaths, run_timestamp: str, no_backup: bool) -> Path | None:
    if no_backup or not task.rubric_json.exists():
        return None

    backup_path = task.rubric_json.with_name(f"rubric.json.bak-{run_timestamp}")
    counter = 2
    while backup_path.exists():
        backup_path = task.rubric_json.with_name(
            f"rubric.json.bak-{run_timestamp}-{counter}"
        )
        counter += 1
    shutil.copy2(task.rubric_json, backup_path)
    return backup_path


def write_task_rubric(task: TaskPaths, data: dict[str, Any]) -> None:
    tmp_path = task.rubric_json.with_name(".rubric.json.tmp")
    write_json(tmp_path, data)
    os.replace(tmp_path, task.rubric_json)


def main() -> int:
    args = parse_args()
    run_standard_phase = not args.adversarial_only
    run_adversarial_phase = not args.standard_only
    timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")

    try:
        for prompt_file in (SCI_RUBRIC_GUIDANCE, STANDARD_ADDENDUM, ADVERSARIAL_ADDENDUM):
            require_file(prompt_file, str(prompt_file))

        task = discover_task(
            args.task_dir,
            args.eval_model,
            require_standard_inputs=run_standard_phase,
            require_adversarial_inputs=run_adversarial_phase,
        )
        args.eval_model = task.eval_model

        run_dir = RUN_DIR / f"{safe_slug(task.name)}-{timestamp}"
        run_dir.mkdir(parents=True, exist_ok=False)
        print(f"Run artifacts: {run_dir}", file=sys.stderr)

        backup_path = backup_existing_rubric(task, timestamp, args.no_backup)
        if backup_path is not None:
            print(f"Backed up existing rubric to {backup_path}", file=sys.stderr)

        if run_standard_phase:
            print("Generating standard SciCode rubrics.", file=sys.stderr)
            standard_rubrics = generate_standard(task, run_dir, args)
            write_task_rubric(task, standard_rubrics)
            print(f"Wrote standard rubric set to {task.rubric_json}", file=sys.stderr)
        else:
            print("Loading existing standard rubrics.", file=sys.stderr)
            standard_rubrics = load_existing_standard_rubrics(task.rubric_json)

        if run_adversarial_phase:
            print("Generating adversarial SciCode rubrics.", file=sys.stderr)
            final_rubrics = generate_adversarial(task, run_dir, standard_rubrics, args)
            write_task_rubric(task, final_rubrics)
            write_json(run_dir / "final-rubric.json", final_rubrics)
            print(f"Wrote final 20-item rubric set to {task.rubric_json}", file=sys.stderr)
        else:
            write_json(run_dir / "final-rubric.json", standard_rubrics)

        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
