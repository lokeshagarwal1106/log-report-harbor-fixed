#!/usr/bin/env python3
"""Pre-flight validation for Agentic SciCode tasks.

Task layout (spec/ is eliminated; instruction.md and task.toml are authored):

    tasks/<name>/
    +-- instruction.md   standard preamble + science + Deliverables section
    +-- task.toml        top-level artifacts, [task] name/description,
    |                    [metadata] domain/task_type/tags, [input_data],
    |                    [expected_output.schema], [eval_config],
    |                    [verifier.env], [reference_solution].
    |                    NOT [environment]/[agent]/[solution]/[[steps]]: harbor
    |                    reads those, and they silently override how the task is
    |                    built, run and scored (see _FORBIDDEN_HARBOR_TABLES).
    +-- README.md        task record (reviewer-facing)
    +-- tests/           check_programmatic.py (absent for literature_synthesis,
    |                    which is judge-only), llm_judge.py, judge_config.json,
    |                    rubric.json, test.sh
    +-- solution/        solve.py, report.md (+design.md for
    |                    hypothesis_validation, *.png rules per type)
    +-- environment/     Dockerfile (+data/ rules per type)

Checks: required files per task type, every authored Python file compiles and
every authored JSON file parses (environment/data/ is task input and may be
broken by design — an error_diagnosis broken_project, a parser-bug fixture — so
those two sweeps skip it), rubric.json schema rules, task.toml (the approved rich schema:
[metadata] domain/task_type/tags with one tag per COG/TOOL/DATA/INT/TSK
taxonomy; [task]/[input_data]/[expected_output.schema]/[eval_config]/
[reference_solution] sections; eval weights matching the task type), non-empty
HIDDEN_CASES in tests/check_programmatic.py for code_generation and
error_diagnosis, Dockerfile data COPY wiring, instruction.md preamble and
Deliverables heading, leftover template placeholders, tests/test.sh content
(the configured checker/judge run, reward.txt is always written, graders are guarded against a
crash), solution/solve.sh content (self-locating solve.py invocation,
results-dir arg, and .pyc / numba cache guards), environment/data PDFs valid
(non-empty, %PDF magic bytes), and HIDDEN_CASES values actually held out of
instruction.md.

Usage:
    python3 validate_task.py <task_dir> [--type <task_type>] [--json]

If --type is omitted the task type is read from task.toml [metadata].
Placeholder scanning covers instruction.md, README.md, task.toml, tests/ and
solution/, matching only the placeholder vocabulary harvested from templates/**
(so brace escapes in real code — f-strings, str.format, llm_judge.py's prompt —
are never flagged). environment/data/ contents are task inputs and are not
scanned.

Exit code 0 if no FAIL, 1 otherwise.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import shlex
import subprocess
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

# A rubric `source` names a location in the SHIPPED corpus, never a link: the agent
# reads the mounted PDF, and a URL/DOI can drift from it or die. Matching a URI scheme
# at the start of the string is exact, so this stays static rather than going to a judge.
_URL_SOURCE_RE = re.compile(r"^\s*(?:https?|ftp)://|^\s*doi:|^\s*10\.\d{4,9}/", re.I)


# Unfilled template placeholders are matched against the templates' OWN vocabulary,
# harvested from templates/** at runtime (template_placeholder_tokens below), never
# against the {{CAPS}} shape: shipped code legitimately brace-escapes capitals in
# f-strings/str.format (f"$\\mathrm{{CO2}}$", \hat{{K}}), and a shape match FAILed
# those. This regex parses the placeholder format the templates define — it never
# runs against task prose to decide a verdict.
_PLACEHOLDER_TOKEN_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")

# Keep authored JSON within the same deterministic nesting limit enforced by the
# runtime artifact preflight. The manual scan also avoids depending on the host
# Python recursion limit for classification.
MAX_JSON_NESTING = 256

# A negative criterion prohibits a behavior (an anti-gaming / anti-hardcoding
# gate). Every rubric should carry at least one (see reference/rubric-writing.md),
# in any natural negative phrasing — the old mandated "Must not" marker was
# compliance ritual, not substance. A rubric with none is a review flag (WARN),
# not a structural error.
NEGATIVE_RE = re.compile(
    r"must\s+not|must\s+never|no\s+credit|fails?\s+if|penali[sz]e",
    re.IGNORECASE,
)

BINARY_SUFFIXES: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".pyc", ".npz", ".npy",
    ".zip", ".tar", ".gz", ".parquet", ".h5", ".hdf5", ".pkl", ".so",
})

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

# Harbor task-config tables a SciCode task.toml must NOT carry. Each is a real table harbor
# reads (harbor.models.task.config.TaskConfig), which is exactly why it is dangerous: harbor
# HONOURS it, so a stray table silently rewires how the task is built and run — for every
# model — and nothing in the diff looks alarming. The run conditions belong to the harness
# and must be identical across tasks, or rewards are not comparable between tasks and the
# difficulty calibration is meaningless.
_FORBIDDEN_HARBOR_TABLES: dict[str, str] = {
    "environment": (
        "The environment is defined by environment/Dockerfile, and harbor DOES read this "
        "table. [environment].docker_image makes environment/Dockerfile OPTIONAL: the "
        "COPY data/ never runs (the agent gets no inputs at all) and the pip installs never "
        "run, so llm_judge.py has no `anthropic` and the 0.70-weight judge silently scores "
        "0. allow_internet flips the offline-grading assumption; mcp_servers injects MCP "
        "servers, which the Tool Orchestration spec forbids because its tools must be "
        "installed locally in the task image; env/cpus/memory_mb/gpus change the run "
        "conditions. Put dependencies in environment/Dockerfile. The only env table the "
        "approved schema allows is [verifier.env], which keys the verifier container."
    ),
    "agent": (
        "The agent's run conditions are the harness's, not the task's, and harbor DOES read "
        "this table. [agent].timeout_sec overrides the fleet-wide agent budget, so the task "
        "grants itself more (or less) time than every other task — its reward stops being "
        "comparable and the difficulty calibration is corrupted (more time reads as 'too "
        "easy'). network_mode/allowed_hosts alter network access during the AGENT phase, "
        "silently changing the fleet-wide run conditions and what the task tests. user runs the "
        "agent as a different UID, which breaks the /home/agent layout the harness expects. "
        "Set none of it: the budget and network policy come from the eval harness."
    ),
    "solution": (
        "[solution].env injects environment variables into the ORACLE run only — the agent "
        "never sees them. The golden can then pass on a variable (an API key, a path, a "
        "flag) that no agent following the same instruction can have, so the oracle gate "
        "goes green on a task nobody else can solve, and every checker constant is baked "
        "from a run the agent cannot reproduce. Whatever solve.py needs must be in "
        "environment/Dockerfile, where the agent gets it too."
    ),
    "steps": (
        "[[steps]] makes this a MULTI-STEP harbor task: each step gets its own agent phase, "
        "its own verifier and its own min_reward, and the trial reward is derived across "
        "them (multi_step_reward_strategy). A SciCode task is single-step by contract — one "
        "agent rollout, one test.sh, one reward.txt scored 0.30*programmatic + 0.70*judge. "
        "Adding steps replaces that grading model wholesale. Remove them."
    ),
}

# Harbor keys that are off-schema but harmless. They still FAIL (task.toml carries exactly
# the template's key set and nothing else), but they get a specific note, because their real
# significance is as a TELL: they mean the task.toml was copied from a harbor example, so the
# run-config tables above probably came with it.
_OFF_SCHEMA_NOTES: dict[str, str] = {
    "source": "free-form harbor provenance; the task record belongs in README.md",
    "multi_step_reward_strategy": (
        "only applies to multi-step tasks (harbor: 'leave unset for single-step tasks'), so "
        "it does nothing here"
    ),
    "schema_version": "harbor's own config versioning; the harness supplies it",
}

# Each entry of input_data.files is an inline table with exactly these keys.
_FILE_ENTRY_KEYS: frozenset[str] = frozenset({"name", "size_mb", "format", "description"})


def _flatten_keys(table: dict[str, Any], prefix: str = "") -> set[str]:
    """Every key in a TOML table as a dotted path ("eval_config.rubric_file").

    Nested tables are walked; list ELEMENTS are not (input_data.files holds N entries whose
    count is task-specific — their shape is checked separately against _FILE_ENTRY_KEYS)."""
    out: set[str] = set()
    for key, value in table.items():
        path = f"{prefix}{key}"
        out.add(path)
        if isinstance(value, dict):
            out |= _flatten_keys(value, path + ".")
    return out


def approved_task_toml_keys() -> set[str]:
    """The approved key set, read from the scaffolding template that every task is built
    from, so the schema has ONE definition and the validator cannot drift from it. If the
    template is not alongside the script (the validator was copied out on its own), fall
    back to the frozen set below."""
    tpl = Path(__file__).resolve().parent.parent / "templates" / "_common" / "task.toml"
    if tomllib is not None:
        try:
            with tpl.open("rb") as fh:
                keys = _flatten_keys(tomllib.load(fh))
            if keys:
                return keys
        except (OSError, ValueError):
            pass
    return {
        "artifacts",
        "metadata", "metadata.task_id", "metadata.domain", "metadata.domain_name",
        "metadata.tags", "metadata.task_type",
        "task", "task.name", "task.description",
        "input_data", "input_data.description", "input_data.data_path", "input_data.files",
        "expected_output", "expected_output.description", "expected_output.schema",
        "expected_output.schema.answer_json_keys", "expected_output.schema.code_files",
        "expected_output.schema.figures", "expected_output.schema.artifact_files",
        "eval_config", "eval_config.programmatic_weight", "eval_config.llm_judge_weight",
        "eval_config.judge_model", "eval_config.rubric_file",
        "verifier", "verifier.env", "verifier.env.ANTHROPIC_API_KEY",
        "reference_solution", "reference_solution.script",
        "reference_solution.golden_answer_json", "reference_solution.figures",
    }


# Frozen fallback for template_placeholder_tokens(), verified identical to the tokens
# harvested from templates/** (same single-definition pattern as approved_task_toml_keys:
# the live templates are THE definition; this list only covers a validator copied out on
# its own).
_FALLBACK_PLACEHOLDER_TOKENS: frozenset[str] = frozenset({
    "{{AFFECTED_FUNCTION}}", "{{ANSWER_JSON_SCHEMA}}", "{{APPLICABILITY}}", "{{ASSUMPTION}}", "{{BUG_FILE}}",
    "{{BUG_LOCATION}}", "{{CHANGED_FILE}}", "{{CI_OR_VARIABILITY_STATEMENT}}", "{{CLAIM}}",
    "{{COMPARISON_1}}", "{{COMPARISON_2}}", "{{CONCLUSION}}", "{{CONCRETE_NEXT_CHECK}}",
    "{{CONDITIONS_THE_RESULTS_DO_NOT_COVER}}", "{{CONFOUNDER_OR_ALTERNATIVE}}", "{{DATE}}",
    "{{DOMAIN_CODE_COMPACT}}", "{{DOMAIN_CODE}}", "{{DOMAIN_NAME}}", "{{EFFECT_NAME}}",
    "{{EVIDENCE_TIED_LIMITATION}}", "{{FIGURE_FILES}}", "{{FIGURE_LABEL}}", "{{FIGURE}}", "{{FILE_1}}",
    "{{FILE_2}}", "{{FILE_DESCRIPTION}}", "{{FILE_NAME}}", "{{FILE}}", "{{FORMAT}}",
    "{{FUNCTION_NAME}}", "{{GAP}}", "{{HIDDEN_GENERALIZATION_CLAIM}}",
    "{{HYPOTHESIS_STATEMENT}}", "{{INVARIANT_NAME}}", "{{MODULE_NAME}}", "{{NATURE}}",
    "{{NEXT_VALIDATION}}", "{{ONE_SENTENCE_CONCLUSION}}",
    "{{ONE_SENTENCE_INPUT_DESCRIPTION}}", "{{ONE_SENTENCE_OUTPUT_DESCRIPTION}}",
    "{{ONE_SENTENCE_TASK_DESCRIPTION}}", "{{PAPER_1_FILE}}", "{{PAPER_1_TITLE}}",
    "{{PAPER_2_FILE}}", "{{PAPER_2_TITLE}}", "{{PAPER_3_FILE}}", "{{PAPER_3_TITLE}}",
    "{{PATCH_SUMMARY}}", "{{PRE_FIX_SYMPTOM}}", "{{PRIMARY_METRIC}}", "{{QUESTION_1}}", "{{QUESTION_2}}",
    "{{REPORT_SECTIONS}}", "{{REPRODUCTION_COMMAND}}", "{{REQUIRED_CODE_BASENAME}}", "{{REQUIRED_CODE_FILE}}",
    "{{REQUIRED_FIGURE_FILE}}", "{{RESOLUTION}}", "{{RISK}}",
    "{{ROBUSTNESS_CHECK_RESULT}}", "{{ROOT_CAUSE_SUMMARY}}", "{{SCIENTIFIC_IMPACT}}",
    "{{SEED_OR_NULL}}", "{{SOURCE_AUTHORS}}", "{{SOURCE_DATE}}", "{{SOURCE_LICENSE}}",
    "{{SOURCE_LOCATION}}", "{{SOURCE_NECESSITY}}", "{{SOURCE_ROLE}}",
    "{{SOURCE_TITLE}}", "{{SOURCE_UNIQUE_INSIGHT}}", "{{SOURCE_URL}}", "{{STATISTIC_1}}", "{{STATISTIC_2}}",
    "{{STATISTIC_AND_VALUE}}", "{{STRESS_TEST_OR_BASELINE_OR_SENSITIVITY_REQUIREMENT}}",
    "{{TASK_DIR_NAME}}", "{{TASK_NAME}}", "{{TASK_NUM}}", "{{TASK_TITLE}}", "{{TASK_TOPIC}}",
    "{{TASK_TYPE_SNAKE}}", "{{TASK_TYPE}}", "{{TOPIC}}", "{{TYPE_CODE}}", "{{UNITS}}",
    "{{VALIDATION}}", "{{VISIBLE_EXPECTED_OUTPUT}}", "{{VISIBLE_FIXTURE}}",
    "{{WHAT_THE_EFFECT_MEANS_IN_PRACTICE}}",
    "{{WHY_THIS_SUPPORTS_THE_VERDICT}}",
})


def template_placeholder_tokens() -> frozenset[str]:
    """The placeholder vocabulary, harvested from the scaffolding templates every task is
    built from, so the vocabulary has ONE definition and the validator cannot drift from
    it. A {{CAPS}} string a template never emits (an f-string escape like
    f"$\\mathrm{{CO2}}$" in shipped code) is therefore never flagged. If the templates are
    not alongside the script, fall back to the frozen set above."""
    tpl_dir = Path(__file__).resolve().parent.parent / "templates"
    tokens: set[str] = set()
    if tpl_dir.is_dir():
        for p in sorted(tpl_dir.rglob("*")):
            if not p.is_file() or p.suffix in BINARY_SUFFIXES:
                continue
            try:
                tokens.update(_PLACEHOLDER_TOKEN_RE.findall(p.read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError):
                continue
    return frozenset(tokens) if tokens else _FALLBACK_PLACEHOLDER_TOKENS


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
    "tests/llm_judge.py",
    "tests/judge_config.json",
    "tests/test.sh",
    "solution/solve.py",
    "solution/solve.sh",
    "solution/report.md",
    "solution/answer.json",
    "environment/Dockerfile",
)

# `tests/` is a closed verifier interface, not a general-purpose source directory.
# Allowlisting it prevents retired or ad-hoc graders from being silently mounted and
# accidentally consumed by QC.  Code Generation / Error Diagnosis held-out cases are
# deliberately inlined in check_programmatic.py, so no helper or fixture file is needed.
COMMON_TEST_FILES: frozenset[str] = frozenset({
    "rubric.json",
    "llm_judge.py",
    "judge_config.json",
    "test.sh",
})
IGNORED_TEST_FILES: frozenset[str] = frozenset()
IGNORED_TEST_DIRS: frozenset[str] = frozenset()
# qceval can attach a programmatic checker using a 128,000-character text target.
# A byte cap at the same value guarantees the blocking verifier sees every character
# of a valid UTF-8 checker and never approves code hidden behind a truncation boundary.
MAX_PROGRAMMATIC_CHECKER_BYTES = 128_000
IGNORED_MANAGED_FILES: frozenset[str] = frozenset({".DS_Store"})
EMPTY_PLACEHOLDER_FILES: frozenset[str] = frozenset({".gitkeep", ".keep"})


def _is_generated_pycache_dir(path: Path) -> bool:
    """Recognize only local, untracked import caches backed by sibling sources.

    Cache-shaped committed content is authored repository state and must remain visible
    to the closed-directory checks.  Outside a Git worktree there is no trustworthy
    generated-vs-authored signal, so fail closed and do not ignore it.
    """
    if not path.is_dir() or path.is_symlink() or path.name != "__pycache__":
        return False
    children = list(path.iterdir())
    if not children:
        return False
    for child in children:
        if not child.is_file() or child.is_symlink() or child.suffix != ".pyc":
            return False
        try:
            source = Path(importlib.util.source_from_cache(str(child)))
        except (ValueError, NotImplementedError):
            # pytest assertion rewriting appends ``-pytest-<version>`` to the
            # interpreter cache tag, for example
            # ``test_model.cpython-314-pytest-9.1.1.pyc``.  That is a standard
            # generated cache, but importlib.source_from_cache rejects the
            # extra dotted version suffix.  Recover only this narrow form;
            # the sibling-source and Git-untracked checks below still fail
            # closed for authored or cache-shaped content.
            match = re.fullmatch(
                r"(?P<stem>.+)\.[^.]+-pytest-[0-9][0-9A-Za-z.-]*\.pyc",
                child.name,
            )
            if match is None:
                return False
            source = path.parent / f"{match.group('stem')}.py"
        if (source.parent != path.parent or source.suffix != ".py"
                or not source.is_file() or source.is_symlink()):
            return False
        if not _git_confirms_untracked(child):
            return False
    return True


def _git_confirms_untracked(path: Path) -> bool:
    """True only when Git owns the surrounding worktree and does not track *path*."""
    probe = path if path.is_dir() else path.parent
    try:
        root_result = subprocess.run(
            ["git", "-C", str(probe), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5,
        )
        if root_result.returncode != 0 or not root_result.stdout.strip():
            return False
        repo = Path(root_result.stdout.strip()).resolve()
        rel = path.resolve().relative_to(repo).as_posix()
        tracked = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "--error-unmatch", "--", rel],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        return tracked.returncode != 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _is_ignored_managed_path(path: Path, root: Path) -> bool:
    """Ignore cache directories and placeholder files, never names alone.

    Cache directories are deliberately not ignored: committed content beneath one
    would otherwise disappear from the allowlist. A placeholder is ignorable only
    when it is a regular empty file; a nonempty .gitkeep/.keep is authored content.
    """
    try:
        path.relative_to(root)
    except ValueError:
        return False
    for candidate in (path, *path.parents):
        if candidate == root.parent:
            break
        if _is_generated_pycache_dir(candidate):
            return True
    if not path.is_file() or path.is_symlink():
        return False
    if path.name in IGNORED_MANAGED_FILES:
        return _git_confirms_untracked(path)
    return path.name in EMPTY_PLACEHOLDER_FILES and path.stat().st_size == 0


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
        report.fail("task.toml", f"task.toml failed to parse: {exc}; fix the TOML syntax so it loads")
        return None
    report.passed("task.toml", "task.toml parses")
    return data


def check_task_toml(toml_data: dict[str, Any], report: Report) -> Optional[str]:
    """Validate [metadata] domain and task_type; return the normalized type."""
    metadata = toml_data.get("metadata")
    if not isinstance(metadata, dict):
        report.fail("task.toml", "task.toml has no [metadata] table; add a [metadata] "
                    "table with domain, task_type, and tags")
        return None

    domain = metadata.get("domain")
    if isinstance(domain, str) and DOMAIN_RE.match(domain):
        report.passed("task.toml", f"[metadata] domain {domain!r} matches SCI-NN")
    else:
        report.fail("task.toml", f"[metadata] domain {domain!r} must match ^SCI-\\d{{2}}$ "
                    "(e.g. SCI-08)")

    raw = metadata.get("task_type")
    if not isinstance(raw, str):
        report.fail("task.toml", "[metadata] task_type is missing or not a string; set it to "
                    "one of: " + ", ".join(sorted(set(TYPE_SPECS))))
        return None
    normalized = normalize_type(raw)
    if normalized is None:
        report.fail("task.toml", f"[metadata] task_type {raw!r} is not a known type; use one of: "
                    + ", ".join(sorted(set(TYPE_SPECS))))
    else:
        report.passed("task.toml", f"[metadata] task_type {raw!r} is a known type")
    return normalized


def check_task_toml_schema(toml_data: dict[str, Any], task_type: Optional[str], report: Report,
                           task_dir: Optional[Path] = None) -> None:
    """Validate the approved rich task.toml schema beyond [metadata].

    task_dir is only used to quote line numbers in schema-deviation messages; without
    it the messages still name the exact table and key.
    """
    raw_toml_lines: list[str] = []
    if task_dir is not None:
        try:
            raw_toml_lines = (task_dir / "task.toml").read_text(encoding="utf-8").splitlines()
        except OSError:
            pass
    for section in ("task", "input_data", "expected_output", "eval_config", "reference_solution"):
        if isinstance(toml_data.get(section), dict):
            report.passed("task.toml", f"[{section}] present")
        else:
            report.fail("task.toml", f"[{section}] table is missing; add a [{section}] "
                        "table to task.toml (see reference/task-types/<type>.md)")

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
        report.fail("task.toml", 'top-level artifacts must be a list including "/home/agent/results" '
                    '(add artifacts = ["/home/agent/results"] so harbor captures the deliverables)')

    # Harbor task-config tables that must never appear in a SciCode task.toml. Each is a REAL
    # table harbor reads (harbor.models.task.config.TaskConfig), and that is precisely the
    # danger: harbor HONOURS it, so a stray table silently rewires how the task is built and
    # run, every model is affected, and the consequence is invisible in a diff review. The
    # run conditions are owned by the harness and must be identical across tasks, or rewards
    # are not comparable and the difficulty calibration is meaningless.
    # task.toml carries EXACTLY the template's key set — no additions, no omissions. The
    # template itself says so ("Keep this section set; do not add others"). Three distinct
    # dangers, reported distinctly below: a harbor run-config table silently rewires the run
    # (_FORBIDDEN_HARBOR_TABLES, worst); a known off-schema harbor key signals a copied
    # example (_OFF_SCHEMA_NOTES); anything else is drift or a typo, which the allowlist
    # turns into a loud failure instead of inert decoration a grader never reads.
    approved = approved_task_toml_keys()
    present = _flatten_keys(toml_data)

    def _top(dev: set[str], key: str) -> bool:
        """Report a deviation only if no ancestor of it is also a deviation, so a stray
        [agent] is one finding, not one per key inside it."""
        parts = key.split(".")
        return not any(".".join(parts[:i]) in dev for i in range(1, len(parts)))

    def _locate(key: str) -> str:
        """'[eval_config] programmatic_tolerance (task.toml line 34)' — where to delete."""
        parts = key.split(".")
        label = f"[{'.'.join(parts[:-1])}] {parts[-1]}" if len(parts) > 1 else parts[-1]
        val = toml_data
        for p in parts:
            val = val.get(p) if isinstance(val, dict) else None
        if isinstance(val, dict):
            label = f"[{key}] (the whole table)"
            pat = re.compile(r"^\s*\[+\s*" + re.escape(key) + r"\s*[\].]")
        else:
            pat = re.compile(r"^\s*(['\"]?)" + re.escape(parts[-1]) + r"\1\s*=")
        if raw_toml_lines:
            for n, line in enumerate(raw_toml_lines, 1):
                if pat.match(line):
                    return f"{label} (task.toml line {n})"
        return label

    def _relocation_hint(key: str) -> str:
        last = key.split(".")[-1]
        if "tolerance" in last:
            return (" Numeric tolerances live as named constants in tests/check_programmatic.py, "
                    "matching the instruction's tolerance language — not in task.toml.")
        if last in ("level", "difficulty"):
            return (" Difficulty is not declared in task.toml; it is measured by the "
                    "calibration runs.")
        return (" If the value matters, it belongs in tests/, README.md or the instruction — "
                "nothing reads it here.")

    extra = present - approved
    reported = sorted(k for k in extra if _top(extra, k))
    for key in reported:
        if key in _FORBIDDEN_HARBOR_TABLES:
            report.fail("task.toml", f"{_locate(key)}: delete it. {_FORBIDDEN_HARBOR_TABLES[key]}")
        elif key in _OFF_SCHEMA_NOTES:
            report.fail(
                "task.toml",
                f"{_locate(key)}: not in the schema ({_OFF_SCHEMA_NOTES[key]}); delete it. Its "
                "presence usually means this task.toml was copied from a harbor example — check "
                "that no run-config table ([agent], [environment], [solution], [[steps]]) came "
                "with it.",
            )
        else:
            report.fail(
                "task.toml",
                f"{_locate(key)}: not a key in the schema — delete that line. task.toml carries "
                "exactly the key set of templates/_common/task.toml, so a stray or misspelled key "
                f"fails loudly instead of being silently ignored.{_relocation_hint(key)}",
            )

    missing = sorted(approved - present)
    if missing:
        report.fail(
            "task.toml",
            "keys missing from the approved schema: " + ", ".join(missing) + ". Every task.toml "
            "carries the same key set (templates/_common/task.toml); add them, using [] or the "
            "template's default where a value does not apply.",
        )

    if not extra and not missing:
        report.passed("task.toml", f"key set matches the approved schema exactly ({len(approved)} keys)")

    # input_data.files entries are inline tables with a fixed shape.
    files = (toml_data.get("input_data") or {}).get("files")
    if isinstance(files, list):
        for i, entry in enumerate(files):
            if not isinstance(entry, dict):
                report.fail("task.toml", f"[input_data] files[{i}] must be an inline table "
                            "{ name, size_mb, format, description }")
                continue
            bad = set(entry) ^ _FILE_ENTRY_KEYS
            if bad:
                report.fail("task.toml", f"[input_data] files[{i}] keys {sorted(entry)} must be "
                            f"exactly {sorted(_FILE_ENTRY_KEYS)}")

    schema = toml_data.get("expected_output", {})
    schema = schema.get("schema") if isinstance(schema, dict) else None
    if not isinstance(schema, dict):
        report.fail("task.toml", "[expected_output.schema] table is missing; add it with "
                    "answer_json_keys/code_files/figures/artifact_files lists")
    else:
        for key in ("answer_json_keys", "code_files", "figures", "artifact_files"):
            value = schema.get(key)
            if not isinstance(value, list):
                report.fail("task.toml", f"[expected_output.schema] {key} must be a list "
                            f"(set {key} = [] if none apply)")
            elif any(not isinstance(entry, str) or not entry.strip() for entry in value):
                report.fail(
                    "task.toml",
                    f"[expected_output.schema] {key} entries must be non-empty strings",
                )
            elif len(value) != len(set(value)):
                report.fail("task.toml", f"[expected_output.schema] {key} must not contain duplicates")
        answer_keys = schema.get("answer_json_keys")
        if isinstance(answer_keys, list) and not answer_keys:
            report.fail(
                "task.toml",
                "[expected_output.schema] answer_json_keys must be non-empty because "
                "answer.json is a universal required deliverable",
            )

    # The reference figure list is a second pointer to the same golden interface,
    # not an independent grab bag of paths. Keep it exactly synchronized with the
    # simple figure names declared in expected_output.schema.
    ref = toml_data.get("reference_solution")
    ref_figures = ref.get("figures") if isinstance(ref, dict) else None
    if not isinstance(ref_figures, list):
        report.fail("task.toml", "[reference_solution] figures must be a list")
    elif any(not isinstance(value, str) or not value.strip() for value in ref_figures):
        report.fail(
            "task.toml", "[reference_solution] figures entries must be non-empty strings"
        )
    elif len(ref_figures) != len(set(ref_figures)):
        report.fail("task.toml", "[reference_solution] figures must not contain duplicates")
    elif isinstance(schema, dict) and isinstance(schema.get("figures"), list) \
            and all(isinstance(value, str) and value for value in schema["figures"]):
        expected_ref_figures = {
            "solution/figures/" + value.removeprefix("./")
            for value in schema["figures"]
        }
        actual_ref_figures = set(ref_figures)
        if actual_ref_figures != expected_ref_figures:
            missing = sorted(expected_ref_figures - actual_ref_figures)
            extra = sorted(actual_ref_figures - expected_ref_figures)
            report.fail(
                "task.toml",
                "[reference_solution] figures must exactly mirror "
                "[expected_output.schema].figures under solution/figures/; "
                f"missing={missing or 'none'}, extra={extra or 'none'}",
            )

    ev = toml_data.get("eval_config")
    if isinstance(ev, dict):
        pw, jw = ev.get("programmatic_weight"), ev.get("llm_judge_weight")
        want = (0.0, 1.0) if task_type == "literature_synthesis" else (0.30, 0.70)
        if (pw, jw) == want:
            report.passed("task.toml", f"[eval_config] weights {pw}/{jw} match {task_type}")
        else:
            report.fail(
                "task.toml",
                f"[eval_config] programmatic_weight/llm_judge_weight are {pw}/{jw} but should be "
                f"{want[0]}/{want[1]} for {task_type}; set them to match the task type",
            )
        if ev.get("rubric_file") != "tests/rubric.json":
            report.fail("task.toml", "[eval_config] rubric_file must be 'tests/rubric.json'; "
                        "point rubric_file at tests/rubric.json")

    ref = toml_data.get("reference_solution")
    if isinstance(ref, dict):
        canonical = {
            "script": "solution/solve.py",
            "golden_answer_json": "solution/answer.json",
        }
        for key, expected in canonical.items():
            if ref.get(key) != expected:
                report.fail(
                    "task.toml",
                    f"[reference_solution] {key} must be {expected!r}; got {ref.get(key)!r}",
                )

    # Harbor injects env into the VERIFIER container only via [verifier.env]
    # (values are ${VAR} templates resolved from the host at verify time, so no
    # secret is ever committed). Without this, llm_judge.py runs keyless in
    # harbor evals and silently zeroes the 0.7-weight judge component.
    want_key = "${ANTHROPIC_API_KEY}"
    ver_env = (toml_data.get("verifier") or {}).get("env") or {}
    if ver_env.get("ANTHROPIC_API_KEY") == want_key:
        report.passed("task.toml", "[verifier.env] passes ANTHROPIC_API_KEY to the harbor verifier")
    else:
        report.fail(
            "task.toml",
            "[verifier.env] must contain ANTHROPIC_API_KEY = \"${ANTHROPIC_API_KEY}\" "
            "(a template harbor resolves from the host at verify time). Without it the "
            "rubric judge (llm_judge.py) has no key in harbor's verifier container and "
            "silently scores 0.",
        )


def is_nonempty_dir(path: Path) -> bool:
    """Whether *path* contains at least one substantive file.

    Finder/cache entries and empty directory shells are not task inputs.  Counting
    either as content lets a required data/ or broken_project/ contract pass even
    though the agent receives nothing usable.
    """
    return path.is_dir() and any(
        candidate.is_file() and not candidate.is_symlink()
        and not _is_ignored_managed_path(candidate, path)
        for candidate in path.rglob("*")
    )


def _empty_authored_dirs(root: Path) -> list[Path]:
    """Non-cache nested directories with no substantive descendant files."""
    if not root.is_dir():
        return []
    return [
        directory for directory in sorted(root.rglob("*"))
        if directory.is_dir() and not directory.is_symlink()
        and not _is_ignored_managed_path(directory, root)
        and not is_nonempty_dir(directory)
    ]


def _task_symlinks(task_dir: Path) -> list[Path]:
    """Return every nested symlink without following it outside the task tree."""
    return sorted(path for path in task_dir.rglob("*") if path.is_symlink())


def _hidden_cases_binding(text: str) -> tuple[bool, Optional[bool]]:
    """(binds, nonempty) for HIDDEN_CASES, decided from the AST, never from the source
    text: the old check was `"HIDDEN_CASES" in text`, which a comment satisfied — and
    CI's AST twin (qceval tasktype._binds_name) then disagreed with the pre-flight.

    binds: the module really BINDS the name (assignment, annotated assignment, loop
    target, with-as, import-as; Store-context Name or import alias).
    nonempty: True if some binding is a non-empty list literal; False only when every
    binding is an empty list literal AND the name is never read afterwards (so no
    .extend/.append can have filled it — `HIDDEN_CASES: list = []` later .extend()ed
    was a false FAIL under the old regex); None when the value is not a literal (a
    call, a name) — not statically decidable, so the runtime gate owns it."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return True, None  # the compile check reports this; don't double-report
    binds = False
    read = False
    values: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "HIDDEN_CASES":
            if isinstance(node.ctx, ast.Store):
                binds = True
            else:
                read = True
        elif isinstance(node, ast.alias) and \
                (node.asname or node.name.split(".")[0]) == "HIDDEN_CASES":
            binds = True
            read = True  # imported: the value lives elsewhere, not decidable here
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "HIDDEN_CASES" for t in node.targets):
            values.append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == "HIDDEN_CASES" and node.value is not None:
            values.append(node.value)
    if not binds:
        return False, None
    if any(isinstance(v, ast.List) and v.elts for v in values):
        return True, True
    if values and not read and all(isinstance(v, ast.List) and not v.elts for v in values):
        return True, False
    return True, None


def check_hidden_cases(task_dir: Path, task_type: str, report: Report) -> None:
    path = task_dir / "tests" / "check_programmatic.py"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("hidden_cases", f"tests/check_programmatic.py is not readable as UTF-8: {exc}; "
                    "re-save the file as UTF-8")
        return
    binds, nonempty = _hidden_cases_binding(text)
    if not binds:
        report.fail(
            "hidden_cases",
            f"tests/check_programmatic.py binds no HIDDEN_CASES list (required for {task_type}); "
            "add a non-empty HIDDEN_CASES list of held-out cases the agent cannot see",
        )
    elif nonempty is False:
        report.fail(
            "hidden_cases",
            f"tests/check_programmatic.py binds HIDDEN_CASES to an empty list and never touches it "
            f"again (required non-empty for {task_type}); populate it with held-out cases so the "
            "grader is not trivially passable",
        )
    elif nonempty:
        report.passed("hidden_cases", "tests/check_programmatic.py defines non-empty HIDDEN_CASES")
    else:
        report.passed(
            "hidden_cases",
            "tests/check_programmatic.py binds HIDDEN_CASES (value not a list literal, so "
            "non-emptiness is not statically decidable; the runtime gate owns it)",
        )


def check_required_files(task_dir: Path, spec: TypeSpec, task_type: str, report: Report) -> None:
    # There is one deterministic grader concept, check_programmatic.py:
    #   - every type but literature_synthesis ships it as the whole 0.30 programmatic score;
    #   - literature_synthesis ships NO deterministic grader (no numbers to recompute), so it
    #     is judge-only and shipping check_programmatic.py is a FAIL.
    # check_structural.py is retired for every type: the canonical judge's deterministic
    # preflight owns required-result presence, readability, and basic format validation.
    # check_tests_allowlist() rejects it (and every other undeclared verifier-side file)
    # rather than letting dead code influence a later QC layer.
    lit_synth = task_type == "literature_synthesis"
    required = [
        rel for rel in ALWAYS_REQUIRED
        if not (lit_synth and rel == "tests/check_programmatic.py")
    ]
    for rel in required:
        if (task_dir / rel).is_file():
            report.passed("files", f"{rel} exists")
        else:
            report.fail("files", f"{rel} is missing (required for all types); create {rel}")

    if lit_synth:
        cp = task_dir / "tests" / "check_programmatic.py"
        if cp.is_file():
            report.fail(
                "files",
                "literature_synthesis must not ship a check_programmatic.py; it is judge-only "
                "(no deterministic grader). Remove tests/check_programmatic.py.",
            )
        else:
            report.passed(
                "files", "tests/check_programmatic.py absent (correct for literature_synthesis)"
            )

    if spec.hidden_cases:
        check_hidden_cases(task_dir, task_type, report)

    if spec.design_md:
        if (task_dir / "solution" / "design.md").is_file():
            report.passed("files", "solution/design.md exists")
        else:
            report.fail("files", f"solution/design.md is missing (required for {task_type}); "
                        "add the hypothesis design write-up at solution/design.md")

    data_dir = task_dir / "environment" / "data"
    if spec.data_dir == "required":
        if is_nonempty_dir(data_dir):
            report.passed("files", "environment/data/ exists and is non-empty")
        else:
            report.fail("files", f"environment/data/ is missing or empty (required for {task_type}); "
                        "put the agent-visible inputs in environment/data/")

    if spec.broken_project:
        broken = data_dir / "broken_project"
        if is_nonempty_dir(broken):
            report.passed("files", "environment/data/broken_project/ exists and is non-empty")
        else:
            report.fail(
                "files",
                f"environment/data/broken_project/ is missing or empty (required for {task_type}); "
                "add the broken codebase the agent must diagnose under environment/data/broken_project/",
            )

    sol = task_dir / "solution"
    pngs = sorted(sol.glob("figures/*.png")) if sol.is_dir() else []
    if spec.png_min > 0 and len(pngs) < spec.png_min:
        report.fail(
            "files",
            f"solution figures (figures/*.png): found {len(pngs)}, "
            f"{task_type} requires at least {spec.png_min}; add the missing golden figure(s)",
        )
    elif spec.png_max is not None and len(pngs) > spec.png_max:
        report.warn(
            "files",
            f"solution figures: found {len(pngs)}, {task_type} figure budget is at most {spec.png_max}",
        )
    elif spec.png_min > 0:
        report.passed("files", f"solution figures: found {len(pngs)} figure(s)")


def check_tests_allowlist(task_dir: Path, task_type: str, report: Report) -> None:
    """Require the exact verifier file set defined by the task-type contract.

    The task root already has an allowlist, but historically anything could be placed
    inside tests/.  That made a retired check_structural.py "valid" to the static
    validator while the LLM verifier still read it.  Keep local cache noise ignorable,
    but reject every authored file or directory outside the closed interface.
    """
    tests_dir = task_dir / "tests"
    if not tests_dir.is_dir():
        return  # required-file checks already report the missing directory contents
    allowed = set(COMMON_TEST_FILES)
    if task_type != "literature_synthesis":
        allowed.add("check_programmatic.py")
    entries = [
        entry for entry in tests_dir.iterdir()
        if not _is_ignored_managed_path(entry, tests_dir)
    ]
    known = allowed | IGNORED_TEST_FILES | IGNORED_TEST_DIRS
    extras = sorted(entry.name for entry in entries if entry.name not in known)
    wrong_kinds = sorted(
        entry.name for entry in entries
        if ((entry.name in allowed or entry.name in IGNORED_TEST_FILES)
            and (not entry.is_file() or entry.is_symlink()))
        or (entry.name in IGNORED_TEST_DIRS
            and (not entry.is_dir() or entry.is_symlink()))
    )
    checker = tests_dir / "check_programmatic.py"
    oversized_checker = (
        checker.is_file() and not checker.is_symlink()
        and checker.stat().st_size > MAX_PROGRAMMATIC_CHECKER_BYTES
    )
    if extras or wrong_kinds or oversized_checker:
        details: list[str] = []
        if extras:
            details.append("non-contract entries: " + ", ".join(extras))
        if wrong_kinds:
            details.append("contract filenames that are not regular files: "
                           + ", ".join(wrong_kinds))
        if oversized_checker:
            details.append(
                "check_programmatic.py is " + str(checker.stat().st_size)
                + " bytes; the full-review limit is "
                + str(MAX_PROGRAMMATIC_CHECKER_BYTES) + " bytes"
            )
        report.fail(
            "tests_layout",
            "tests/ contains " + "; ".join(details)
            + ". Allowed for " + task_type + ": " + ", ".join(sorted(allowed))
            + ". Remove helper/legacy graders; check_programmatic.py must be self-contained.",
        )
    else:
        report.passed(
            "tests_layout",
            f"tests/ contains only the {len(allowed)} files allowed for {task_type}",
        )


def _data_declaration_covers(rel: str, declaration: str, data_dir: Path) -> bool:
    """Whether one [input_data] name/glob owns an actual data file."""
    if not _safe_relative_declaration(declaration):
        return False
    # Remove one explicit relative-path prefix without stripping a meaningful
    # leading dot from dotfiles such as .bidsignore.
    name = declaration.strip().removeprefix("./")
    if not name:
        return False
    try:
        raw_matches = list(data_dir.glob(name))
        matches = {
            path.relative_to(data_dir).as_posix()
            for path in raw_matches
            if path.is_file()
        }
        matched_dirs = [
            path for path in raw_matches if path.is_dir() and not path.is_symlink()
        ]
    except (ValueError, NotImplementedError):
        matches = set()
        matched_dirs = []
    # Declarations use path semantics rooted at environment/data/. A bare filename
    # or glob owns root-level matches only; nested corpora must say **/P*.pdf,
    # papers/, or another explicit path.
    if rel in matches:
        return True
    # Every directory matched by a literal or glob declaration owns its descendants.
    # This supports corpora such as subjects/*/ while keeping ownership tied to the
    # actual expanded directories rather than an unsafe string-prefix approximation.
    actual = data_dir / rel
    for directory in matched_dirs:
        try:
            actual.relative_to(directory)
            return True
        except ValueError:
            pass
    # Retain the simple literal-directory path for pathlib variants that do not
    # return a trailing-slash directory glob in raw_matches.
    candidate = data_dir / name.rstrip("/")
    try:
        actual.relative_to(candidate)
        return candidate.is_dir() and not candidate.is_symlink()
    except ValueError:
        return False


def _solution_declaration_covers(rel: str, declaration: str, solution: Path) -> bool:
    """Match an expected-output path as an exact file, glob, or declared tree."""
    if not _safe_relative_declaration(declaration):
        return False
    name = declaration.strip().removeprefix("./").rstrip("/")
    if not name:
        return False
    try:
        raw_matches = list(solution.glob(name))
        matches = {
            path.relative_to(solution).as_posix()
            for path in raw_matches
            if path.is_file()
        }
        matched_dirs = [
            path for path in raw_matches if path.is_dir() and not path.is_symlink()
        ]
    except (ValueError, NotImplementedError):
        matches = set()
        matched_dirs = []
    if rel in matches or rel == name:
        return True
    actual = solution / rel
    for directory in matched_dirs:
        try:
            actual.relative_to(directory)
            return True
        except ValueError:
            pass
    candidate = solution / name
    try:
        actual.relative_to(candidate)
        return candidate.is_dir() and not candidate.is_symlink()
    except ValueError:
        return False


_DELIVERABLE_LINE_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|\|\s*)")
_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_REL_RESULT_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/*?\[\]/-]*$")
# Readable implementation source, scripts, and notebooks accepted under
# solution/code/.  Keep this deliberately language-oriented rather than treating every
# unknown text suffix as code: otherwise a report or arbitrary payload can satisfy the
# required implementation deliverable.  CUDA, SAS, HDL, and Nim are called out because
# scientific tasks use them often and they were historical holes in the source router.
_SOURCE_CODE_SUFFIXES = frozenset({
    ".py", ".pyw", ".pyx", ".pxd", ".pxi", ".ipynb",
    ".r", ".rmd", ".qmd", ".jl", ".m", ".wl", ".wls",
    ".f", ".f77", ".f90", ".f95", ".f03", ".f08", ".for",
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
    ".cu", ".cuh", ".hip", ".cl",
    ".java", ".kt", ".kts", ".scala", ".sc", ".groovy", ".gradle",
    ".go", ".rs", ".rb", ".pl", ".pm", ".php", ".lua", ".swift",
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".dart",
    ".sh", ".bash", ".zsh", ".fish", ".ksh", ".csh", ".ps1", ".bat", ".cmd",
    ".sql", ".stan", ".cs", ".fs", ".fsx", ".vb",
    ".sas", ".do", ".ado", ".sps", ".tcl", ".awk", ".mpl", ".zig",
    ".v", ".vh", ".sv", ".svh", ".vhd", ".vhdl",
    ".nim", ".nims", ".nimble",
    ".asm", ".s", ".adb", ".ads", ".pas",
    ".clj", ".cljs", ".cljc", ".ex", ".exs", ".erl", ".hrl",
    ".hs", ".lhs", ".ml", ".mli", ".proto",
})

_IMAGE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".svg",
    ".eps", ".ps", ".avif", ".heic", ".heif", ".ico", ".jxl", ".dng",
})

_PROSE_DOCUMENT_SUFFIXES = frozenset({
    ".md", ".markdown", ".rst", ".adoc", ".asciidoc", ".tex", ".html", ".htm",
    ".pdf", ".doc", ".docx", ".odt", ".rtf", ".pages", ".epub", ".mobi",
})

_COMPILED_ARTIFACT_SUFFIXES = frozenset({
    ".pyc", ".pyo", ".so", ".dylib", ".dll", ".exe", ".class", ".jar", ".war",
    ".o", ".obj", ".a", ".lib", ".wasm", ".msi", ".deb", ".rpm",
})

# Closed, intentionally broad allowlist for supplemental top-level generated data.
# This namespace is for results, not source, figures, prose reports, or executables.
_TOP_LEVEL_ARTIFACT_SUFFIXES = frozenset({
    # Tables, structured text, arrays, and serialized statistical objects.
    ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml", ".yaml", ".yml",
    ".npy", ".npz", ".mat", ".rds", ".sav", ".dta", ".pkl", ".pickle",
    ".joblib", ".parquet", ".feather", ".arrow", ".avro", ".orc",
    ".xls", ".xlsx", ".ods", ".sqlite", ".sqlite3", ".db",
    # General scientific containers and domain formats.
    ".h5", ".hdf", ".hdf5", ".nwb", ".nc", ".netcdf", ".cdf",
    ".fits", ".fit", ".fts", ".nii", ".mgh", ".mgz",
    ".grib", ".grb", ".grib2", ".gpkg", ".shp", ".shx", ".dbf",
    ".fasta", ".fa", ".fna", ".faa", ".fastq", ".fq", ".sam", ".bam",
    ".cram", ".vcf", ".bcf", ".bed", ".gff", ".gff3", ".gtf",
    ".pdb", ".cif", ".mmcif", ".mol", ".mol2", ".sdf", ".xyz",
    ".mtx", ".graphml", ".gml", ".geojson",
    ".wav", ".flac", ".edf", ".bdf", ".fif", ".set", ".vhdr",
    ".dat",
})

# Compression is accepted only for a known data payload, not as an opaque generic
# archive that could conceal source or compiled code.
_TOP_LEVEL_ARTIFACT_COMPOUND_SUFFIXES = frozenset({
    ".csv.gz", ".tsv.gz", ".jsonl.gz", ".ndjson.gz", ".nii.gz", ".vcf.gz",
    ".fastq.gz", ".fq.gz", ".fasta.gz", ".fa.gz",
})

# Textual supporting material may accompany real implementation source in code/.
# It never satisfies the implementation requirement by itself.
_CODE_AUXILIARY_SUFFIXES = frozenset({
    ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".properties", ".lock",
})
_CODE_AUXILIARY_FILENAMES = frozenset({
    "Makefile", "CMakeLists.txt", "Dockerfile", "Snakefile", "environment.yml",
    "requirements.txt", "pyproject.toml", "setup.cfg", "Cargo.toml", "Cargo.lock",
    "package.json", "package-lock.json", "tsconfig.json",
})

_ROUTED_RESULT_SUFFIXES = (
    _SOURCE_CODE_SUFFIXES
    | _IMAGE_SUFFIXES
    | _PROSE_DOCUMENT_SUFFIXES
    | _COMPILED_ARTIFACT_SUFFIXES
)


def _is_allowed_top_level_artifact(name: str) -> bool:
    lowered = name.lower()
    return (Path(lowered).suffix in _TOP_LEVEL_ARTIFACT_SUFFIXES
            or any(lowered.endswith(suffix)
                   for suffix in _TOP_LEVEL_ARTIFACT_COMPOUND_SUFFIXES))


def _readable_utf8(path: Path) -> bool:
    try:
        path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return True


def _safe_relative_declaration(raw: str) -> bool:
    """True for a task-root-relative path/glob that cannot escape its managed root."""
    value = raw.strip().replace("\\", "/")
    return bool(value) and not value.startswith(("/", "~")) \
        and re.match(r"^[A-Za-z]:/", value) is None \
        and ".." not in value.split("/")


def _deliverables_text(instruction: str) -> str:
    """Return only the explicit Deliverables section, if present.

    A filename mentioned in background prose can be an input or a stale copied
    example.  It must not silently extend the golden solution interface.
    """
    match = re.search(r"(?im)^##+\s+Deliverables\s*$", instruction)
    if match is None:
        return ""
    tail = instruction[match.end():]
    next_heading = re.search(r"(?m)^##+\s+", tail)
    return tail[:next_heading.start()] if next_heading else tail


def _declared_result_paths(instruction: str) -> set[str]:
    declared: set[str] = set()
    for line in _deliverables_text(instruction).splitlines():
        if not _DELIVERABLE_LINE_RE.match(line):
            continue
        for raw in _CODE_SPAN_RE.findall(line):
            rel = raw.strip().rstrip(".,;:")
            prefix = "/home/agent/results/"
            explicit = rel.startswith(prefix) or rel.startswith("results/")
            if rel.startswith(prefix):
                rel = rel[len(prefix):]
            elif rel.startswith("results/"):
                rel = rel[len("results/"):]
            # Relative table/list paths are accepted when they are unambiguously
            # path-shaped; this ignores code spans such as `pytest` in descriptions.
            path_shaped = bool(_REL_RESULT_PATH_RE.fullmatch(rel)) and (
                explicit or "/" in rel or "." in rel or any(ch in rel for ch in "*?[")
            )
            if (path_shaped and rel and not rel.startswith("/")
                    and ".." not in Path(rel).parts
                    and not any(ch in rel for ch in "{}")):
                declared.add(rel.removeprefix("./"))
    return declared


def _declared_top_level_result_files(instruction: str) -> set[str]:
    """Exact top-level files required under /home/agent/results/.

    Directories and globs belong to the closed code/figures/tests interfaces and
    cannot authorize arbitrary top-level files.
    """
    declared: set[str] = set()
    for rel in _declared_result_paths(instruction):
        if (not rel.endswith("/") and "/" not in rel
                and not any(ch in rel for ch in "*?[")):
            declared.add(rel)
    return declared


def check_managed_directory_layout(
    task_dir: Path,
    task_type: str,
    toml_data: dict[str, Any],
    report: Report,
) -> None:
    """Close every authored directory whose contents the task contract defines.

    eval/ is generated state and is deliberately excluded.  environment/data may
    contain a declared directory tree, and solution/ may contain extra top-level
    generated artifacts, so those two use declaration/prompt ownership rather than a
    hard-coded global filename list.
    """
    problems: list[str] = []

    for path in _task_symlinks(task_dir):
        rel = path.relative_to(task_dir).as_posix()
        if rel == "environment" or rel.startswith("environment/") \
                or rel == "solution" or rel.startswith("solution/"):
            problems.append(
                f"{rel} is a symlink; managed task inputs and golden outputs must be regular files/directories"
            )

    env = task_dir / "environment"
    if env.is_dir():
        expected_env_kinds = {
            "Dockerfile": "file", "data": "directory",
        }
        for entry in env.iterdir():
            if _is_ignored_managed_path(entry, env):
                continue
            expected_kind = expected_env_kinds.get(entry.name)
            if expected_kind is None:
                problems.append(
                    f"environment/{entry.name} is not part of the environment contract "
                    "(allowed: Dockerfile and data/ only; .dockerignore is forbidden "
                    "because it can silently remove declared inputs from the build context)"
                )
                continue
            kind_ok = ((expected_kind == "file" and entry.is_file())
                       or (expected_kind == "directory" and entry.is_dir()))
            if not kind_ok or entry.is_symlink():
                problems.append(
                    f"environment/{entry.name} must be a regular {expected_kind}"
                )

    data_dir = env / "data"
    declarations = []
    raw_files = (toml_data.get("input_data") or {}).get("files")
    if isinstance(raw_files, list):
        declarations = [
            str(entry.get("name"))
            for entry in raw_files
            if isinstance(entry, dict)
            and isinstance(entry.get("name"), str)
            and entry.get("name")
        ]
        for declaration in declarations:
            if not _safe_relative_declaration(declaration):
                problems.append(
                    f"[input_data] files[].name contains unsafe path/glob {declaration!r}"
                )
    if data_dir.is_dir():
        for directory in _empty_authored_dirs(data_dir):
            problems.append(
                f"environment/data/{directory.relative_to(data_dir).as_posix()}/ "
                "has no substantive files; remove the undeclared empty branch"
            )
        for path in data_dir.rglob("*"):
            if (not path.is_file() or path.is_symlink()
                    or _is_ignored_managed_path(path, data_dir)):
                continue
            rel = path.relative_to(data_dir).as_posix()
            if not any(_data_declaration_covers(rel, name, data_dir) for name in declarations):
                problems.append(
                    f"environment/data/{rel} is not covered by any [input_data] files[].name "
                    "declaration"
                )

    schema = (toml_data.get("expected_output") or {}).get("schema") or {}
    code_files: set[str] = set()
    if isinstance(schema, dict):
        for value in schema.get("code_files") or []:
            if not (isinstance(value, str) and value):
                continue
            if not _safe_relative_declaration(value):
                problems.append(
                    f"[expected_output.schema].code_files contains unsafe path/glob {value!r}"
                )
                continue
            rel = value.removeprefix("./")
            code_files.add(rel if rel.startswith("code/") else f"code/{rel}")
    figure_files: set[str] = set()
    if isinstance(schema, dict):
        for value in schema.get("figures") or []:
            if not (isinstance(value, str) and value):
                continue
            if not _safe_relative_declaration(value):
                problems.append(
                    f"[expected_output.schema].figures contains unsafe path {value!r}"
                )
                continue
            rel = value[2:] if value.startswith("./") else value
            if Path(rel).name != rel or any(ch in rel for ch in "*?["):
                problems.append(
                    f"[expected_output.schema].figures entry {value!r} must be a single "
                    "PNG filename relative to solution/figures/"
                )
                continue
            figure_files.add("figures/" + rel)
    artifact_files: set[str] = set()
    if isinstance(schema, dict):
        for value in schema.get("artifact_files") or []:
            if not (isinstance(value, str) and value):
                continue
            if not _safe_relative_declaration(value):
                problems.append(
                    f"[expected_output.schema].artifact_files contains unsafe path {value!r}"
                )
                continue
            rel = value.removeprefix("./")
            if Path(rel).name != rel or rel in {
                "solve.py", "solve.sh", "report.md", "answer.json", "design.md",
            }:
                problems.append(
                    f"[expected_output.schema].artifact_files entry {value!r} must be a "
                    "supplemental top-level filename"
                )
            elif Path(rel).suffix.lower() in _ROUTED_RESULT_SUFFIXES:
                problems.append(
                    f"[expected_output.schema].artifact_files entry {value!r} is "
                    "source/image/document/compiled content, not a supplemental generated-data "
                    "artifact; put source under code_files, PNG figures under figures, and prose "
                    "in report.md"
                )
            elif not _is_allowed_top_level_artifact(rel):
                problems.append(
                    f"[expected_output.schema].artifact_files entry {value!r} is not a "
                    "recognized generated scientific/data format; use a standard allowlisted "
                    "data suffix rather than an unknown or extensionless artifact"
                )
            else:
                # Exact dual declaration (task.toml plus the Deliverables section) and
                # the closed generated-data suffix set jointly own this namespace.
                artifact_files.add(rel)
    for rel in sorted(figure_files):
        if Path(rel).suffix.lower() != ".png":
            problems.append(
                f"[expected_output.schema].figures declares {rel}; golden figures must be PNG"
            )

    solution = task_dir / "solution"
    instruction = (task_dir / "instruction.md").read_text(
        encoding="utf-8", errors="ignore"
    ) if (task_dir / "instruction.md").is_file() else ""
    declared_top_level_files = _declared_top_level_result_files(instruction)
    declared_result_paths = _declared_result_paths(instruction)
    for required_output in ("report.md", "answer.json"):
        if required_output not in declared_result_paths:
            problems.append(
                f"Deliverables must explicitly require /home/agent/results/{required_output}"
            )
    if task_type == "hypothesis_validation" and "design.md" not in declared_result_paths:
        problems.append(
            "hypothesis_validation Deliverables must explicitly require "
            "/home/agent/results/design.md"
        )
    expected_solution_kinds = {
        "solve.py": "file", "solve.sh": "file", "report.md": "file",
        "answer.json": "file", "code": "directory", "figures": "directory",
    }
    if task_type == "code_generation":
        expected_solution_kinds["tests"] = "directory"
    if task_type == "hypothesis_validation":
        expected_solution_kinds["design.md"] = "file"
    if (task_type == "tool_orchestration"
            and any(path == "intermediate" or path.startswith("intermediate/")
                   for path in declared_result_paths)):
        expected_solution_kinds["intermediate"] = "directory"
    if (task_type == "error_diagnosis"
            and any(path == "validation" or path.startswith("validation/")
                   for path in declared_result_paths)):
        expected_solution_kinds["validation"] = "directory"
    if solution.is_dir():
        for entry in solution.iterdir():
            if _is_ignored_managed_path(entry, solution):
                continue
            expected_kind = expected_solution_kinds.get(entry.name)
            if expected_kind is not None:
                kind_ok = ((expected_kind == "file" and entry.is_file())
                           or (expected_kind == "directory" and entry.is_dir()))
                if not kind_ok or entry.is_symlink():
                    problems.append(
                        f"solution/{entry.name} must be a regular {expected_kind}"
                    )
                continue
            # Supplemental generated data artifacts need both independent declarations:
            # the exact task.toml artifact_files allowlist and the exact Deliverables path.
            # Code and images always use code/ and figures/, so an authored extension
            # cannot silently expand the top-level layout.
            if (entry.is_file() and not entry.is_symlink()
                    and entry.name in declared_top_level_files
                    and entry.name in artifact_files):
                continue
            problems.append(
                f"solution/{entry.name} is not a standard golden entry or an exact "
                "data artifact allowlisted by both task.toml and the Deliverables section"
            )

        # Every exact top-level generated-data deliverable is required, not merely
        # permission to keep a file if it happens to exist.
        for rel in sorted(declared_top_level_files):
            if rel in {"solve.py", "solve.sh"}:
                problems.append(
                    f"Deliverables declares {rel}, but solve scripts are golden-generation "
                    "internals and are not agent result artifacts"
                )
            elif rel == "design.md" and task_type != "hypothesis_validation":
                problems.append(
                    f"Deliverables declares design.md, but that result is owned only by "
                    "hypothesis_validation (task type is " + task_type + ")"
                )
            elif (rel not in {"report.md", "answer.json", "design.md"}
                    and Path(rel).suffix.lower() in _ROUTED_RESULT_SUFFIXES):
                problems.append(
                    f"Deliverables declares routed top-level artifact {rel}; put source under "
                    "code/ and images under figures/, then declare that nested path"
                )
            elif rel not in {"report.md", "answer.json", "design.md"}:
                if rel not in artifact_files:
                    problems.append(
                        f"Deliverables declares top-level artifact {rel}, but it is absent from "
                        "[expected_output.schema].artifact_files"
                    )
                elif not (solution / rel).is_file():
                    problems.append(
                        f"Deliverables declares /home/agent/results/{rel}, but solution/{rel} is missing"
                    )
        for rel in sorted(artifact_files):
            if rel not in declared_top_level_files:
                problems.append(
                    f"[expected_output.schema].artifact_files declares {rel}, but Deliverables omits it"
                )
            if not (solution / rel).is_file():
                problems.append(
                    f"[expected_output.schema].artifact_files declares {rel}, but solution/{rel} is missing"
                )

        code_dir = solution / "code"
        for directory in sorted(code_dir.rglob("*")) if code_dir.is_dir() else []:
            if (directory.is_dir() and not directory.is_symlink()
                    and directory.name in {"__pycache__", ".ipynb_checkpoints"}
                    and not _is_ignored_managed_path(directory, code_dir)):
                problems.append(
                    f"solution/{directory.relative_to(solution).as_posix()}/ is authored "
                    "cache/checkpoint content; remove it (only Git-confirmed untracked "
                    "generated __pycache__ directories are ignored)"
                )
        for directory in _empty_authored_dirs(code_dir):
            problems.append(
                f"solution/{directory.relative_to(solution).as_posix()}/ has no "
                "substantive files; remove the undeclared empty branch"
            )
        actual_code = {
            path.relative_to(solution).as_posix()
            for path in code_dir.rglob("*")
            if path.is_file() and not path.is_symlink()
            and not _is_ignored_managed_path(path, code_dir)
        } if code_dir.is_dir() else set()
        readable_sources: set[str] = set()
        for rel in sorted(actual_code):
            path = solution / rel
            suffix = path.suffix.lower()
            if suffix in _SOURCE_CODE_SUFFIXES:
                if _readable_utf8(path):
                    readable_sources.add(rel)
                else:
                    problems.append(
                        f"solution/{rel} has a source/script/notebook suffix but is not readable "
                        "UTF-8 source"
                    )
            elif suffix in (_IMAGE_SUFFIXES | _PROSE_DOCUMENT_SUFFIXES
                            | _COMPILED_ARTIFACT_SUFFIXES):
                problems.append(
                    f"solution/{rel} is image, prose/document, or compiled/binary content; "
                    "solution/code/ may contain readable implementation source plus textual "
                    "data/config auxiliaries only"
                )
            elif (suffix in _CODE_AUXILIARY_SUFFIXES
                    or path.name in _CODE_AUXILIARY_FILENAMES):
                if not _readable_utf8(path):
                    problems.append(
                        f"solution/{rel} is declared as auxiliary data/config but is not "
                        "readable UTF-8 text"
                    )
            else:
                problems.append(
                    f"solution/{rel} has an unrecognized code-tree file type; use a recognized "
                    "source/script/notebook suffix or a supported textual data/config auxiliary"
                )
        if not code_files:
            problems.append(
                "[expected_output.schema].code_files must declare the required code deliverable"
            )
        if not actual_code:
            problems.append("solution/code/ has no substantive implementation files")
        elif not readable_sources:
            problems.append(
                "solution/code/ must contain at least one recognized readable "
                "source/script/notebook; auxiliary data/config cannot satisfy the code deliverable"
            )
        for declaration in sorted(code_files):
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for rel in actual_code):
                problems.append(
                    f"[expected_output.schema] declares {declaration}, but it matches no "
                    "file under solution/code/"
                )
        for rel in sorted(actual_code):
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for declaration in code_files):
                problems.append(
                    f"solution/{rel} is not declared in [expected_output.schema].code_files"
                )
        deliverable_code = sorted(
            path for path in declared_result_paths
            if path == "code" or path.startswith("code/")
        )
        for declaration in deliverable_code:
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for rel in actual_code):
                problems.append(
                    f"Deliverables declares {declaration}, but it matches no file under solution/code/"
                )
        for rel in sorted(actual_code):
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for declaration in deliverable_code):
                problems.append(
                    f"solution/{rel} is declared in task.toml but omitted from Deliverables"
                )

        figures_dir = solution / "figures"
        for directory in _empty_authored_dirs(figures_dir):
            problems.append(
                f"solution/{directory.relative_to(solution).as_posix()}/ has no "
                "substantive files; remove the undeclared empty branch"
            )
        actual_figures = {
            path.relative_to(solution).as_posix()
            for path in figures_dir.rglob("*")
            if path.is_file() and not path.is_symlink()
            and not _is_ignored_managed_path(path, figures_dir)
        } if figures_dir.is_dir() else set()
        for rel in sorted(actual_figures):
            if Path(rel).suffix.lower() != ".png":
                problems.append(f"solution/{rel} is not a PNG golden figure")
        for rel in sorted(figure_files - actual_figures):
            problems.append(f"[expected_output.schema] declares {rel}, but solution/{rel} is missing")
        for rel in sorted(actual_figures - figure_files):
            problems.append(
                f"solution/{rel} is not declared in [expected_output.schema].figures"
            )
        deliverable_figures = sorted(
            path for path in declared_result_paths
            if path == "figures" or path.startswith("figures/")
        )
        for declaration in deliverable_figures:
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for rel in actual_figures):
                problems.append(
                    f"Deliverables declares {declaration}, but it matches no file under solution/figures/"
                )
        for rel in sorted(actual_figures):
            if not any(_solution_declaration_covers(rel, declaration, solution)
                       for declaration in deliverable_figures):
                problems.append(
                    f"solution/{rel} is declared in task.toml but omitted from Deliverables"
                )

        self_tests = solution / "tests"
        supplemental = {
            name: sorted(
                declaration for declaration in declared_result_paths
                if declaration == name or declaration.startswith(name + "/")
            )
            for name in ("tests", "intermediate", "validation")
        }
        if task_type == "code_generation" and not supplemental["tests"]:
            problems.append(
                "code_generation Deliverables must declare tests/ self-test output"
            )
        if task_type == "tool_orchestration" and not supplemental["intermediate"]:
            problems.append(
                "tool_orchestration Deliverables must declare intermediate/ handoff artifacts"
            )

        permitted_supplemental = {
            "tests": task_type == "code_generation",
            "intermediate": task_type == "tool_orchestration",
            "validation": task_type == "error_diagnosis",
        }

        for name, declarations_for_dir in supplemental.items():
            if not declarations_for_dir:
                continue
            if not permitted_supplemental[name]:
                problems.append(
                    f"Deliverables declares {name}/, but that output directory is not part of "
                    f"the {task_type} contract"
                )
                continue
            directory = solution / name
            for empty in _empty_authored_dirs(directory):
                problems.append(
                    f"solution/{empty.relative_to(solution).as_posix()}/ has no "
                    "substantive files; remove the undeclared empty branch"
                )
            actual = {
                path.relative_to(solution).as_posix()
                for path in directory.rglob("*")
                if path.is_file() and not path.is_symlink()
                and not _is_ignored_managed_path(path, directory)
            } if directory.is_dir() else set()
            if not actual:
                problems.append(
                    f"Deliverables declares {name}/ output, but solution/{name}/ has no substantive files"
                )
            for declaration in declarations_for_dir:
                if not any(_solution_declaration_covers(rel, declaration, solution)
                           for rel in actual):
                    problems.append(
                        f"Deliverables declares {declaration}, but it matches no file under solution/{name}/"
                    )
            for rel in sorted(actual):
                if not any(_solution_declaration_covers(rel, declaration, solution)
                           for declaration in declarations_for_dir):
                    problems.append(
                        f"solution/{rel} is not declared in the Deliverables section"
                    )
                if name == "tests" and Path(rel).suffix != ".py":
                    problems.append(f"solution/{rel} is not a Python self-test")

    if problems:
        report.fail(
            "managed_layout",
            "; ".join(problems[:8])
            + (f" (+{len(problems) - 8} more)" if len(problems) > 8 else ""),
        )
    else:
        report.passed(
            "managed_layout",
            "environment/data and golden code/figures/tests match their declared interfaces",
        )


def iter_task_files(task_dir: Path, *, skip_environment_data: bool = False) -> list[Path]:
    # eval/ holds committed baseline runs (agent output), not task-authored files.
    #
    # skip_environment_data is for the COMPILE and JSON sweeps only: environment/data/
    # is task INPUT, not authored code, and some task types ship it broken BY DESIGN —
    # an error_diagnosis task's broken_project has the syntax error the agent must fix,
    # a parser-bug task ships malformed JSON on purpose. Sweeping it fails the task
    # type's whole premise. Checks that legitimately look at data/ (PDF magic bytes,
    # declared-file existence) must keep seeing it, hence a scoped opt-out here rather
    # than an entry in the shared skip set.
    out: list[Path] = []
    for p in sorted(task_dir.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        relative_parts = p.relative_to(task_dir).parts
        # Only task-root eval/ is generated baseline state. Authored inputs or code
        # may legitimately contain a nested directory named eval and must remain
        # visible to path-length, syntax, leak, and content scans.
        if (relative_parts[:1] == ("eval",) or ".git" in relative_parts):
            continue
        if any(
            candidate.name == "__pycache__" and _is_generated_pycache_dir(candidate)
            for candidate in p.parents if candidate != task_dir.parent
        ):
            continue
        if skip_environment_data and relative_parts[:2] == ("environment", "data"):
            continue
        out.append(p)
    return out


def check_python_compiles(task_dir: Path, report: Report) -> None:
    py_files = [p for p in iter_task_files(task_dir, skip_environment_data=True)
                if p.suffix == ".py"]
    if not py_files:
        report.warn("python", "no .py files found under the task directory")
        return
    for path in py_files:
        rel = path.relative_to(task_dir)
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
            report.passed("python", f"{rel} compiles")
        except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
            report.fail("python", f"{rel} does not compile: {exc}; fix the syntax error")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def _strict_json_loads(raw: str) -> Any:
    """Parse RFC JSON with the same nesting bound used by runtime preflight."""
    depth = 0
    in_string = False
    escaped = False
    for char in raw:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_NESTING:
                raise RecursionError("JSON nesting limit exceeded")
        elif char in "]}":
            depth -= 1
    return json.loads(raw, parse_constant=_reject_json_constant)


def load_json(path: Path) -> Any:
    return _strict_json_loads(path.read_text(encoding="utf-8"))


def check_json_parses(task_dir: Path, report: Report) -> dict[Path, Any]:
    parsed: dict[Path, Any] = {}
    for path in iter_task_files(task_dir, skip_environment_data=True):
        if path.suffix != ".json":
            continue
        rel = path.relative_to(task_dir)
        try:
            parsed[path] = load_json(path)
            report.passed("json", f"{rel} parses")
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError, ValueError,
                OverflowError) as exc:
            report.fail("json", f"{rel} does not parse: {exc}; fix the JSON syntax")
    return parsed


def check_rubric(
    task_dir: Path, spec: TypeSpec, parsed: dict[Path, Any], report: Report,
    task_type: str = "",
) -> None:
    path = task_dir / "tests" / "rubric.json"
    data = parsed.get(path)
    if data is None:
        return
    rubrics = data.get("rubrics") if isinstance(data, dict) else None
    if not isinstance(rubrics, list):
        report.fail("rubric", "tests/rubric.json must have a top-level 'rubrics' array")
        return

    n = len(rubrics)
    if n < spec.rubric_min:
        report.fail("rubric", f"tests/rubric.json has {n} criteria, fewer than the required "
                    f"{spec.rubric_min}; add criteria to reach the floor; "
                    "see reference/rubric-writing.md")
    elif n > spec.rubric_max:
        # Advisory: the ceiling is a typical bound, not a structural one — a task
        # can legitimately need more criteria, it just needs a reason a reviewer sees.
        report.warn("rubric", f"tests/rubric.json has {n} criteria, above the typical ceiling of "
                    f"{spec.rubric_max}; more is allowed but needs a reason — check for stacked or "
                    "redundant criteria first; see reference/rubric-writing.md")
    else:
        report.passed("rubric", f"{n} criteria (floor {spec.rubric_min}, "
                      f"typical ceiling {spec.rubric_max})")

    ids = [item.get("id") for item in rubrics if isinstance(item, dict)]
    if ids == list(range(1, n + 1)):
        report.passed("rubric", "ids are sequential from 1")
    else:
        report.fail("rubric", "tests/rubric.json ids must be sequential integers starting at 1; "
                    "renumber the criteria 1..N in order; see reference/rubric-writing.md")

    missing_fields: list[str] = []
    bad_weights: list[str] = []
    bad_categories: list[str] = []
    categories: set[str] = set()
    negative_found = False
    todo_items: list[str] = []
    sg_total = 0
    sg_missing_source: list[str] = []
    sg_url_source: list[str] = []
    grader_inputs_present = 0
    grader_inputs_missing: list[str] = []
    grader_inputs_invalid: list[str] = []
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
        if category == "Source Grounding":
            sg_total += 1
            src = item.get("source")
            if not (isinstance(src, str) and src.strip()):
                sg_missing_source.append(f"item {i}")
            elif _URL_SOURCE_RE.match(src.strip()):
                # A scheme test, not a content search: "does this string start with a
                # URI scheme" is exactly decidable, so it belongs here rather than in a
                # judge. The rule it enforces is that `source` names a place in the
                # SHIPPED corpus -- the file the agent actually reads -- so the criterion
                # can be checked against it. A link points outside the task.
                sg_url_source.append(f"item {i} -> {src.strip()[:60]!r}")
        criterion = str(item.get("criterion", ""))
        description = str(item.get("description", ""))
        # criterion field ONLY: descriptions follow the "Award if ... Fail if ..."
        # house style, so searching them matched nearly every ordinary criterion and
        # the anti-gaming WARN could never fire
        if NEGATIVE_RE.search(criterion):
            negative_found = True
        if "TODO:" in criterion or "TODO:" in description:
            todo_items.append(f"item {i}")
        if "grader_inputs" not in item:
            grader_inputs_missing.append(f"item {i}")
        else:
            grader_inputs_present += 1
            inputs = item.get("grader_inputs")
            if (not isinstance(inputs, list) or not inputs
                    or not all(isinstance(value, str) and value.strip() for value in inputs)
                    or len(inputs) != len(set(inputs))):
                grader_inputs_invalid.append(f"item {i}")

    if missing_fields:
        report.fail("rubric", "tests/rubric.json items missing required fields (each needs "
                    "category, weight, criterion, description): " + "; ".join(missing_fields[:5])
                    + "; see reference/rubric-writing.md")
    else:
        report.passed("rubric", "every item has category, weight, criterion, description")
    if bad_weights:
        report.fail("rubric", "tests/rubric.json weights must be integers 1-5: "
                    + "; ".join(bad_weights[:5]) + "; set each weight to an integer 1-5; "
                    "see reference/rubric-writing.md")
    else:
        report.passed("rubric", "all weights are integers 1-5")
    valid_weights = [
        item["weight"] for item in rubrics
        if isinstance(item, dict) and isinstance(item.get("weight"), int)
        and not isinstance(item.get("weight"), bool)
    ]
    if valid_weights and len(set(valid_weights)) == 1:
        report.fail(
            "rubric",
            f"tests/rubric.json: all {len(valid_weights)} weights are identical "
            f"({valid_weights[0]}); vary weights and reserve 5 for the central criteria; "
            "see reference/rubric-writing.md",
        )
    elif valid_weights and max(valid_weights) < 4:
        report.fail(
            "rubric",
            f"tests/rubric.json: no criterion has weight >= 4 (max is {max(valid_weights)}); "
            "give the central criteria more weight than peripheral ones; "
            "see reference/rubric-writing.md",
        )
    else:
        report.passed("rubric", "weights vary with a high-weight central criterion")
    if bad_categories:
        report.fail("rubric", "tests/rubric.json unknown categories (allowed: "
                    + ", ".join(sorted(ALLOWED_CATEGORIES)) + "): " + "; ".join(bad_categories[:5])
                    + "; see reference/rubric-writing.md")
    else:
        report.passed("rubric", "all categories are from the allowed five")
    if len(categories) >= 3:
        report.passed("rubric", f"spans {len(categories)} categories (need at least 3)")
    else:
        report.fail("rubric", f"tests/rubric.json spans only {len(categories)} categories, "
                    "need at least 3; broaden the criteria across categories; "
                    "see reference/rubric-writing.md")
    if negative_found:
        report.passed("rubric", "contains at least one negative (anti-gaming) criterion")
    else:
        report.warn("rubric", "no negative (anti-gaming) criterion detected; add at least one "
                    "criterion that prohibits an observable failure mode (e.g. 'Must not cite "
                    "any source outside the embedded allowlist [P1, P2, P3]'), or ignore this "
                    "if one exists in phrasing the detector misses; "
                    "see reference/rubric-writing.md")
    if todo_items:
        report.fail("rubric", "tests/rubric.json still has TODO: markers in criteria: "
                    + ", ".join(todo_items[:10]) + "; fill them in; see reference/rubric-writing.md")
    else:
        report.passed("rubric", "no TODO: markers in criteria")
    if grader_inputs_present == 0:
        report.fail(
            "rubric",
            "tests/rubric.json has no grader_inputs declarations; add a non-empty "
            "artifact dependency list to every criterion so required-artifact preflight "
            "can localize failures without a nonlinear whole-rubric override; see "
            "reference/rubric-writing.md",
        )
    elif grader_inputs_missing:
        report.fail(
            "rubric",
            "tests/rubric.json mixes routed and unrouted criteria; every item must declare "
            "grader_inputs once any item does: " + ", ".join(grader_inputs_missing[:10])
            + "; see reference/rubric-writing.md",
        )
    elif grader_inputs_invalid:
        report.fail(
            "rubric",
            "tests/rubric.json grader_inputs must be duplicate-free non-empty lists of "
            "artifact-path strings: " + ", ".join(grader_inputs_invalid[:10])
            + "; see reference/rubric-writing.md",
        )
    else:
        report.passed("rubric", "every item declares a non-empty grader_inputs list")
    if sg_missing_source:
        report.fail("rubric", "Source Grounding criteria without a 'source' field: "
                    + ", ".join(sg_missing_source[:10]) + "; each must name where in the shipped "
                    "corpus its content comes from, so a reviewer (and the rubric_source_fidelity "
                    "QC layer) can confirm the criterion is what the paper actually says; "
                    "see reference/rubric-writing.md")
    elif sg_total:
        report.passed("rubric", f"all {sg_total} Source Grounding criteria carry a 'source'")
    if sg_url_source:
        report.fail("rubric", "Source Grounding 'source' fields that are links, not corpus "
                    "locations: " + ", ".join(sg_url_source[:10]) + ". `source` must point INTO "
                    "the shipped corpus (paper + section/table/equation, or `corpus`): that is the "
                    "text the agent actually reads and the only thing a reviewer can check the "
                    "criterion against. A URL or DOI points outside the task and can drift from "
                    "the mounted PDF; see reference/rubric-writing.md")
    elif sg_total:
        report.passed("rubric", f"all {sg_total} Source Grounding 'source' fields point into the corpus")


def check_tags(toml_data: Optional[dict[str, Any]], report: Report) -> None:
    if toml_data is None:
        return
    metadata = toml_data.get("metadata")
    if not isinstance(metadata, dict):
        return
    tags = metadata.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        report.fail("labels", "task.toml [metadata] tags must be a list of strings; add one tag "
                    "per COG/TOOL/DATA/INT/TSK taxonomy; see reference/labels.md")
        return
    missing = [
        t for t in TAXONOMIES
        if not any(tag.startswith(f"{t}-") for tag in tags)
    ]
    if missing:
        report.fail("labels", "task.toml [metadata] tags have no tag for taxonomies: "
                    + ", ".join(missing) + "; add one tag per COG/TOOL/DATA/INT/TSK; "
                    "see reference/labels.md")
    else:
        report.passed("labels", "at least one tag per taxonomy (COG/TOOL/DATA/INT/TSK)")


# environment/ entries that are build orchestration, not container payload.
DOCKER_BUILD_FILES = {"Dockerfile", ".dockerignore",
                      "docker-compose.yaml", "docker-compose.yml"}


def _dockerfile_instructions(text: str) -> list[tuple[str, str]]:
    """Parse logical Dockerfile instructions with continuation lines joined.

    This is intentionally a small static parser, not a Docker interpreter.  It is
    sufficient for the canonical single-stage template and, critically, does not let
    comments containing ``FROM`` or ``pip install anthropic`` satisfy the contract.
    """
    logical: list[str] = []
    pending = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        continuation = raw.rstrip().endswith("\\")
        fragment = raw.rstrip()
        if continuation:
            fragment = fragment[:-1]
        pending = (pending + " " + fragment.strip()).strip()
        if not continuation:
            logical.append(pending)
            pending = ""
    if pending:
        logical.append(pending)

    instructions: list[tuple[str, str]] = []
    for line in logical:
        match = re.match(r"^([A-Za-z]+)\s+(.*)$", line)
        if match:
            instructions.append((match.group(1).upper(), match.group(2).strip()))
    return instructions


def _copy_instructions(
    instructions: list[tuple[str, str]],
) -> list[tuple[list[str], str]]:
    """Extract context COPY/ADD sources and destinations from parsed instructions."""
    out: list[tuple[list[str], str]] = []
    for keyword, body in instructions:
        if keyword not in {"COPY", "ADD"}:
            continue
        if re.search(r"(?:^|\s)--from(?:=|\s)", body, re.IGNORECASE):
            continue
        if body.lstrip().startswith("["):
            try:
                items = json.loads(body)
            except json.JSONDecodeError:
                items = []
            if not (isinstance(items, list) and all(isinstance(item, str) for item in items)):
                items = []
        else:
            try:
                items = [part for part in shlex.split(body, comments=True)
                         if not part.startswith("--")]
            except ValueError:
                items = []
        if len(items) >= 2:
            out.append((items[:-1], items[-1]))
    return out


def _dockerfile_copies(text: str) -> list[tuple[list[str], str]]:
    """[(sources, dest)] from COPY/ADD lines, ported from qceval context.dockerfile_copies
    (glob-aware CI twin) and generalized to keep every source operand.

    `COPY --from=<stage>` lines are skipped: they reference an earlier build stage, not
    the build context, so resolving their sources under environment/ is meaningless.
    Both the shell and JSON-array forms parse."""
    return _copy_instructions(_dockerfile_instructions(text))


_ANTHROPIC_REQUIREMENT_RE = re.compile(
    r"^anthropic(?:\[[A-Za-z0-9_,.-]+\])?"
    r"(?:(?:===|==|~=|!=|<=|>=|<|>).+)?$",
    re.IGNORECASE,
)

_PIP_OPTIONS_WITH_VALUES = frozenset({
    "-c", "--constraint", "-e", "--editable", "-f", "--find-links",
    "-i", "--index-url", "--extra-index-url", "-r", "--requirement",
    "--trusted-host", "--proxy", "--src", "-t", "--target", "--platform",
    "--python-version", "--implementation", "--abi", "--root", "--prefix",
    "--report", "--config-settings", "--global-option", "--install-option",
    "--build-option", "--cache-dir", "--timeout", "--retries", "--cert",
    "--client-cert", "--log", "--progress-bar", "--root-user-action",
    "--keyring-provider", "--use-feature", "--use-deprecated", "--group",
    "--exists-action", "--no-binary", "--only-binary", "--hash", "--python",
    "--upgrade-strategy",
})

_UV_PIP_OPTIONS_WITH_VALUES = frozenset({
    "-c", "--constraint", "-r", "--requirement", "-f", "--find-links",
    "--index-url", "--extra-index-url", "--trusted-host", "--proxy",
    "--cache-dir", "--python", "--target", "--prefix", "--config-file",
    "--resolution", "--prerelease", "--keyring-provider",
    "--link-mode",
})

_PIP_FLAG_OPTIONS = frozenset({
    "-U", "--upgrade", "-I", "--ignore-installed", "--force-reinstall",
    "--no-deps", "--pre", "--prefer-binary", "--require-hashes",
    "--no-build-isolation", "--use-pep517", "--check-build-dependencies",
    "--compile", "--no-compile", "--no-warn-script-location",
    "--no-warn-conflicts", "--break-system-packages", "--no-clean",
    "--no-index", "--no-input", "--isolated", "--disable-pip-version-check",
    "--no-color", "--no-python-version-warning", "--no-cache-dir",
    "--require-virtualenv",
    "-q", "--quiet", "-v", "--verbose",
})

_UV_PIP_FLAG_OPTIONS = frozenset({
    "-U", "--upgrade", "--reinstall", "--system", "--offline", "--refresh",
    "--no-cache", "--no-index", "--no-sources", "--no-build-isolation",
    "--no-config", "--native-tls", "--preview", "--exact", "--strict",
    "--compile-bytecode", "--no-compile-bytecode", "--break-system-packages",
    "--no-progress", "-q", "--quiet", "-v", "--verbose",
    # Recognized so the shared non-runtime set below can reject them explicitly
    # instead of misreading a later token as a requirement.
    "--no-deps", "--dry-run",
})

_PIP_NON_RUNTIME_OPTIONS = frozenset({
    "-t", "--target", "--root", "--prefix", "--user", "--dry-run",
    "--python", "--platform", "--python-version", "--implementation", "--abi",
    "--no-deps",
})

_NON_RUNTIME_PACKAGE_ENV = frozenset({
    "PIP_TARGET", "PIP_PREFIX", "PIP_ROOT", "PIP_USER", "PIP_DRY_RUN",
    "PIP_NO_DEPS", "PIP_CONFIG_FILE", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON",
    "UV_NO_DEPS", "UV_CONFIG_FILE",
})


def _docker_assignment_keys(keyword: str, body: str) -> set[str]:
    """Environment/build-argument keys set by one ENV or ARG instruction."""
    try:
        tokens = shlex.split(body, comments=True, posix=True)
    except ValueError:
        return set()
    if not tokens:
        return set()
    if keyword == "ARG":
        return {tokens[0].split("=", 1)[0]}
    if keyword != "ENV":
        return set()
    # Decide syntax from the first operand. Modern ENV starts with KEY=value and may
    # carry more KEY=value operands. Legacy ``ENV KEY value`` always sets only its
    # first token as the key—even when a later value token contains ``=``.
    if "=" not in tokens[0]:
        return {tokens[0]}
    return {
        key for token in tokens if "=" in token
        for key in (token.split("=", 1)[0],) if key
    }


def _pip_option_sets(tool: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return the closed option grammar for pip or uv pip.

    Separate grammars keep uv-only flags such as ``--system`` from making an invalid
    pip command look like a successful runtime install.
    """
    if tool == "uv":
        return _UV_PIP_OPTIONS_WITH_VALUES, _UV_PIP_FLAG_OPTIONS
    return _PIP_OPTIONS_WITH_VALUES, _PIP_FLAG_OPTIONS


def _combined_short_pip_flags(token: str, *, tool: str) -> bool:
    """Accept only documented boolean short flags in combined form (for example -qU)."""
    allowed = "qvU" if tool == "uv" else "qvUI"
    return bool(re.fullmatch(rf"-(?=[{allowed}]+$)[{allowed}]+", token))


def _direct_pip_requirements(args: list[str], *, tool: str) -> list[str] | None:
    """Return direct positional requirements, or ``None`` for ambiguous options.

    Treating every non-dash token as a requirement is unsafe: for an unrecognized
    value-taking option, its value can be the word ``anthropic``.  This positive parser
    therefore accepts the ordinary pip/uv flags used by the canonical image, skips a
    closed set of known option values, and rejects an unknown option rather than
    guessing.  Relocating or dry-run options do not establish that the runtime Python
    can import the package and are rejected too.
    """
    value_options, flag_options = _pip_option_sets(tool)
    requirements: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--":
            requirements.extend(args[index + 1:])
            break
        option_name = token.split("=", 1)[0]
        if option_name in _PIP_NON_RUNTIME_OPTIONS:
            return None
        if token in value_options:
            if index + 1 >= len(args):
                return None
            index += 2
            continue
        if option_name in value_options and "=" in token:
            index += 1
            continue
        if token.startswith("-"):
            if (token in flag_options
                    or _combined_short_pip_flags(token, tool=tool)):
                index += 1
                continue
            return None
        requirements.append(token)
        index += 1
    return requirements


def _pip_install_arguments(args: list[str], *, tool: str) -> list[str] | None:
    """Consume pip/uv global options and return arguments after the install command.

    Searching for the word ``install`` is insufficient because it may itself be an
    option value (``pip --log install anthropic``).  The first positional token after
    recognized global options must be the actual subcommand.
    """
    index = 0
    value_options, flag_options = _pip_option_sets(tool)
    while index < len(args):
        token = args[index]
        if token == "--":
            return None
        if token == "install":
            return args[index + 1:]
        option_name = token.split("=", 1)[0]
        if option_name in _PIP_NON_RUNTIME_OPTIONS:
            return None
        if token in value_options:
            if index + 1 >= len(args):
                return None
            index += 2
            continue
        if option_name in value_options and "=" in token:
            index += 1
            continue
        if (token in flag_options
                or _combined_short_pip_flags(token, tool=tool)):
            index += 1
            continue
        # Unknown options are ambiguous, and any other positional token is a
        # different pip subcommand.  Neither proves that an install runs.
        return None
    return None


def _pip_uninstall_arguments(args: list[str], *, tool: str) -> list[str] | None:
    """Consume recognized global options and return arguments after uninstall."""
    index = 0
    value_options, flag_options = _pip_option_sets(tool)
    while index < len(args):
        token = args[index]
        if token == "--":
            return None
        if token == "uninstall":
            return args[index + 1:]
        option_name = token.split("=", 1)[0]
        if option_name in _PIP_NON_RUNTIME_OPTIONS:
            return None
        if token in value_options:
            if index + 1 >= len(args):
                return None
            index += 2
            continue
        if option_name in value_options and "=" in token:
            index += 1
            continue
        if (token in flag_options
                or _combined_short_pip_flags(token, tool=tool)):
            index += 1
            continue
        return None
    return None


def _direct_uninstall_requirements(args: list[str], *, tool: str) -> list[str] | None:
    """Return package names, or None when an uninstall target is ambiguous."""
    requirements: list[str] = []
    index = 0
    flags = {
        "-y", "--yes", "--break-system-packages", "--no-input", "--isolated",
        "--disable-pip-version-check", "--no-color", "--no-cache-dir",
        "-q", "--quiet", "-v", "--verbose",
    }
    value_options = {"--root-user-action", "--log"}
    if tool == "uv":
        flags.update({"--system", "--no-progress", "--offline"})
    while index < len(args):
        token = args[index]
        if token == "--":
            requirements.extend(args[index + 1:])
            break
        option_name = token.split("=", 1)[0]
        # A requirements file may remove Anthropic without naming it in this RUN.
        # Unknown options are equally undecidable: invalidate a prior install.
        if option_name in {"-r", "--requirement"}:
            return None
        if token in value_options:
            if index + 1 >= len(args):
                return None
            index += 2
            continue
        if option_name in value_options and "=" in token:
            index += 1
            continue
        if token in flags or re.fullmatch(r"-(?:q|v)+", token):
            index += 1
            continue
        if token.startswith("-"):
            return None
        requirements.append(token)
        index += 1
    return requirements


def _pip_command_anthropic_action(command: list[str]) -> str | None:
    """Return install, uninstall, or fail-closed unknown-uninstall package action."""
    if not command:
        return None
    # Do not unwrap command-scoped assignments, ``env``, or RUN mount options.
    # PIP_TARGET/PIP_DRY_RUN/UV_PROJECT_ENVIRONMENT can relocate or suppress an
    # install, and a mount can hide site-packages for only this build step.
    executable = command[0]
    # Linux executable names are case-sensitive, and an arbitrary copied binary named
    # /tmp/pip is not the canonical interpreter tool. Require the unqualified command
    # names provided by the Python/uv image PATH.
    if (not executable or executable != executable.lower()
            or Path(executable).name != executable):
        return None
    args: list[str] | None = None
    tool = "pip"
    if re.fullmatch(r"pip(?:\d+(?:\.\d+)?)?", executable):
        args = command[1:]
    elif re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", executable):
        if len(command) >= 3 and command[1:3] == ["-m", "pip"]:
            args = command[3:]
    elif executable == "uv" and command[1:2] == ["pip"]:
        args = command[2:]
        tool = "uv"
    if args is None:
        return None
    install_arguments = _pip_install_arguments(args, tool=tool)
    if install_arguments is not None:
        requirements = _direct_pip_requirements(install_arguments, tool=tool)
        if requirements is not None and any(
                _ANTHROPIC_REQUIREMENT_RE.fullmatch(token)
                for token in requirements):
            return "install"
    uninstall_arguments = _pip_uninstall_arguments(args, tool=tool)
    if uninstall_arguments is not None:
        requirements = _direct_uninstall_requirements(
            uninstall_arguments, tool=tool,
        )
        if requirements is None:
            return "uninstall_unknown"
        if any(
                _ANTHROPIC_REQUIREMENT_RE.fullmatch(token)
                for token in requirements):
            return "uninstall"
    return None


def _pip_command_installs_anthropic(command: list[str]) -> bool:
    """Compatibility predicate for callers that inspect one tokenized command."""
    return _pip_command_anthropic_action(command) == "install"


def _run_anthropic_actions(body: str) -> list[str]:
    """Ordered reachable install/uninstall actions in one RUN instruction.

    Only pip (including ``python -m pip``) and ``uv pip`` commands count.  An apt/npm
    package, an echo, another package's name, or a shell comment cannot spoof the check.
    """
    stripped = body.strip()
    if stripped.startswith("["):
        try:
            command = json.loads(stripped)
        except json.JSONDecodeError:
            return []
        if not (isinstance(command, list)
                and all(isinstance(token, str) for token in command)):
            return []
        action = _pip_command_anthropic_action(command)
        return [action] if action else []

    # Split only on raw, unquoted, unescaped &&. POSIX shlex removes quote/escape
    # provenance, so tokenizing first makes ``echo "&&" pip install anthropic`` look
    # exactly like a real command chain. Reject every other unquoted shell control;
    # those constructs can let a RUN succeed without the install.
    raw_commands: list[str] = []
    start = 0
    index = 0
    quote = ""
    comment_at: int | None = None
    while index < len(body):
        char = body[index]
        if quote:
            if quote == '"' and char == "\\":
                if index + 1 >= len(body):
                    return []
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if char == "\\":
            if index + 1 >= len(body):
                return []
            index += 2
            continue
        if char == "#" and (
            index == 0 or body[index - 1].isspace()
            or body[index - 1] in ";&|()<>"
        ):
            comment_at = index
            break
        if body.startswith("&&", index):
            raw_commands.append(body[start:index].strip())
            index += 2
            start = index
            continue
        if char in ";&|()<>`":
            return []
        index += 1
    if quote:
        return []
    end = comment_at if comment_at is not None else len(body)
    raw_commands.append(body[start:end].strip())
    if any(not command for command in raw_commands):
        return []

    try:
        commands = [
            shlex.split(command, comments=True, posix=True)
            for command in raw_commands
        ]
    except ValueError:
        return []
    if any(not command for command in commands):
        return []

    actions: list[str] = []
    for command in commands:
        # exec replaces the shell. Its target may itself be the package command, but
        # no later && segment can run after any exec target completes.
        if command[0] == "exec":
            action = _pip_command_anthropic_action(command[1:])
            if action:
                actions.append(action)
            return actions
        action = _pip_command_anthropic_action(command)
        if action:
            actions.append(action)
        # Commands after a literal failing/terminating shell command are provably
        # unreachable even though they appear after ``&&`` in the Dockerfile text.
        if command[0] in {"false", "/bin/false", "/usr/bin/false", "exit"}:
            return actions
    return actions


def _run_installs_anthropic(body: str) -> bool:
    """Whether the last reachable Anthropic package action in this RUN installs it."""
    actions = _run_anthropic_actions(body)
    return bool(actions) and actions[-1] == "install"


def _has_canonical_data_copy(
    instructions: list[tuple[str, str]],
) -> bool:
    """Whether the runtime stage copies the complete data tree to Harbor's path.

    Flags are deliberately forbidden: ``--exclude=*`` copies none of the declared
    inputs and ownership/mode flags can make them unreadable.  ADD, ``./data/``, and
    missing trailing slashes are likewise not the canonical whole-tree contract.
    The equivalent JSON-array COPY form is accepted because it preserves the exact
    source and destination without shell interpretation.
    """
    expected = ["data/", "/home/agent/data/"]
    for keyword, body in instructions:
        if keyword != "COPY":
            continue
        if body.lstrip().startswith("["):
            try:
                operands = json.loads(body)
            except json.JSONDecodeError:
                continue
            if operands == expected:
                return True
            continue
        try:
            operands = shlex.split(body, comments=True, posix=True)
        except ValueError:
            continue
        if operands == expected:
            return True
    return False


def _normalized_copy_source(src: str) -> str | None:
    """Return a safe build-context-relative COPY operand, or None if it escapes."""
    value = src.strip().replace("\\", "/")
    if (not value or value.startswith(("/", "~"))
            or re.match(r"^[A-Za-z]:/", value)
            or ".." in value.split("/")):
        return None
    return value.removeprefix("./").rstrip("/")


def _copy_source_matches(root: Path, src: str) -> list[Path]:
    """Build-context paths a COPY source operand resolves to. Docker COPY sources may
    be Go filepath.Match globs (COPY data/*.csv ...), so resolve with glob first."""
    rel = _normalized_copy_source(src)
    if rel is None:
        return []
    if not rel:
        return [root]
    try:
        hits = [p for p in root.glob(rel)]
    except (ValueError, NotImplementedError):
        hits = []  # absolute or otherwise non-relative pattern; fall through
    if not hits and (root / rel).exists():
        hits = [root / rel]
    return hits


def check_dockerfile(task_dir: Path, report: Report) -> None:
    env = task_dir / "environment"
    path = env / "Dockerfile"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("dockerfile", f"environment/Dockerfile is not readable as UTF-8: {exc}; "
                    "re-save the file as UTF-8")
        return

    instructions = _dockerfile_instructions(text)
    from_positions = [index for index, (keyword, _body) in enumerate(instructions)
                      if keyword == "FROM"]
    if len(from_positions) == 1:
        report.passed("dockerfile", "Dockerfile has exactly one build stage")
    elif not from_positions:
        report.fail(
            "dockerfile",
            "environment/Dockerfile must contain exactly one FROM instruction; keep the "
            "canonical single-stage task image",
        )
    else:
        report.fail(
            "dockerfile",
            f"environment/Dockerfile has {len(from_positions)} FROM instructions; multi-stage "
            "Dockerfiles are not allowed because task data and verifier dependencies must be "
            "installed directly in the one runtime stage",
        )

    final_stage = (instructions[from_positions[-1]:] if from_positions else instructions)
    shell_overrides = [body for keyword, body in final_stage if keyword == "SHELL"]
    if shell_overrides:
        report.fail(
            "dockerfile",
            "the runtime stage must not override Docker's canonical /bin/sh shell; a SHELL "
            "instruction can turn `RUN pip install anthropic` into non-executing text. "
            "Remove the SHELL instruction and use the canonical shell.",
        )
    relocation_env = sorted({
        key
        for keyword, body in final_stage
        for key in _docker_assignment_keys(keyword, body)
        if key in _NON_RUNTIME_PACKAGE_ENV
    })
    if relocation_env:
        report.fail(
            "dockerfile",
            "the runtime stage sets package relocation/dry-run environment "
            + ", ".join(relocation_env)
            + "; remove it so the canonical Python interpreter receives anthropic",
        )
    final_stage_runs = [body for keyword, body in final_stage if keyword == "RUN"]
    anthropic_installed = False
    for body in final_stage_runs:
        for action in _run_anthropic_actions(body):
            anthropic_installed = action == "install"
    if anthropic_installed:
        report.passed(
            "dockerfile", "runtime stage directly installs the anthropic Python package",
        )
    else:
        report.fail(
            "dockerfile",
            "the runtime stage must directly install the `anthropic` Python package with "
            "`pip install anthropic` (or `uv pip install anthropic`); comments, echoed text, "
            "apt/npm/other-package installs, unreachable commands, and an install later "
            "undone by pip uninstall do not provide tests/llm_judge.py's SDK",
        )

    copies = _copy_instructions(instructions)
    copy_srcs = [s for srcs, _dest in copies for s in srcs]
    copies_all = any(s in (".", "./") for s in copy_srcs)
    concrete = [s for s in copy_srcs
                if s not in (".", "./") and not s.startswith(("http://", "https://", "$"))]

    # Harbor's runtime contract exposes task inputs at this one exact path. Merely
    # copying data somewhere in the image made static validation green while the agent
    # saw an empty /home/agent/data. Require the standard whole-tree wiring whenever
    # the authored data tree is substantive; optional empty data may omit it.
    data_dir = env / "data"
    if is_nonempty_dir(data_dir):
        canonical_data_copy = _has_canonical_data_copy(final_stage)
        if canonical_data_copy:
            report.passed(
                "dockerfile", "environment/data/ is copied to exact runtime path /home/agent/data/"
            )
        else:
            report.fail(
                "dockerfile",
                "non-empty environment/data/ must use `COPY data/ /home/agent/data/`; "
                "Harbor exposes inputs at that exact path, so another destination leaves "
                "the agent without its declared data",
            )

    # Direction A: every COPY source must resolve in the build context (environment/),
    # glob-aware — `COPY data/*.csv /x` is Docker-legal and resolves via glob, and
    # --from= sources never reach here (skipped at parse time: not context paths).
    forward_ok = True
    for src in concrete:
        rel = _normalized_copy_source(src)
        if rel is None:
            forward_ok = False
            report.fail(
                "dockerfile",
                f"environment/Dockerfile COPY source {src!r} must stay inside the "
                "environment/ build context (no absolute path or '..' traversal)",
            )
            continue
        if _copy_source_matches(env, src):
            continue
        forward_ok = False
        if _copy_source_matches(task_dir, src):
            continue  # one level too high; check_top_level_layout reports the move fix
        report.fail(
            "dockerfile",
            f"environment/Dockerfile copies {src}, which matches nothing under environment/ "
            f"(expected at environment/{rel}); docker build will fail. Create it with the "
            "intended contents, or remove the COPY line if it is not needed.",
        )

    # Direction B, advisory: an environment/ entry no COPY reaches likely never gets into
    # the container. WARN, not FAIL: exactness is impossible in this direction — an entry
    # can reach the image through channels this static scan cannot see (a multi-stage
    # build's earlier stage, RUN --mount=type=bind, an ADD-extracted archive).
    if not copies_all:
        reached: set[Path] = set()
        for src in concrete:
            reached.update(_copy_source_matches(env, src))
        for entry in sorted(env.iterdir()):
            if (entry.name in DOCKER_BUILD_FILES
                    or (entry.name in IGNORED_TOP_LEVEL_FILES and entry.is_file())
                    or (entry.name in IGNORED_TOP_LEVEL_DIRS and entry.is_dir())):
                continue
            if any(entry == p or entry in p.parents or p in entry.parents for p in reached):
                continue
            slash = "/" if entry.is_dir() else ""
            kind = "directory" if entry.is_dir() else "file"
            report.warn(
                "dockerfile",
                f"environment/{entry.name}{slash} exists but no COPY line in environment/Dockerfile "
                f"reaches it, so this {kind} likely never gets into the container. Add "
                f"'COPY {entry.name}{slash} /home/agent/{entry.name}{slash}', or ignore this if it "
                "reaches the image another way (multi-stage COPY --from, RUN --mount).",
            )
    if concrete and forward_ok:
        report.passed("dockerfile", "every COPY source resolves under environment/")

    if INSTALL_RE.search(text):
        report.passed("dockerfile", "installs packages beyond the base image")
    else:
        report.warn("dockerfile", "no install commands found; base image only")


STD_TOP_LEVEL = {
    "instruction.md", "task.toml", "README.md",   # files
    "environment", "solution", "tests", "eval",   # directories
}
TOP_LEVEL_KINDS = {
    "instruction.md": "file", "task.toml": "file", "README.md": "file",
    "environment": "directory", "solution": "directory", "tests": "directory",
    "eval": "directory",
}
# Local build/VCS junk plus VCS policy files that are not the author's concern.
# .gitattributes in particular is the FIX the line-endings check recommends
# (*.sh text eol=lf), so the layout check must not flag it as a stray entry.
IGNORED_TOP_LEVEL_FILES = {".gitignore", ".gitattributes"}
IGNORED_TOP_LEVEL_DIRS = {".git"}


def check_top_level_layout(task_dir: Path, report: Report) -> None:
    """A task directory may contain only the standard entries. Anything else (a stray
    data/, notes, scratch files) is flagged so it is removed or relocated."""
    ignored_kinds = {
        **{name: "file" for name in IGNORED_TOP_LEVEL_FILES},
        **{name: "directory" for name in IGNORED_TOP_LEVEL_DIRS},
    }
    entries = [
        entry for entry in task_dir.iterdir()
        if not _is_ignored_managed_path(entry, task_dir)
    ]
    known = set(STD_TOP_LEVEL) | set(ignored_kinds)
    extras = [e for e in sorted(entries) if e.name not in known]
    wrong_kinds = []
    for entry in sorted(entries):
        expected_kind = TOP_LEVEL_KINDS.get(entry.name) or ignored_kinds.get(entry.name)
        if expected_kind is None:
            continue
        kind_ok = ((expected_kind == "file" and entry.is_file())
                   or (expected_kind == "directory" and entry.is_dir()))
        if not kind_ok or entry.is_symlink():
            wrong_kinds.append((entry, expected_kind))
    if not extras and not wrong_kinds:
        report.passed("layout", "only standard top-level entries present")
        return
    for entry, expected_kind in wrong_kinds:
        report.fail(
            "layout", f"{entry.name} must be a regular top-level {expected_kind}",
        )
    for entry in extras:
        if entry.name == "data" and entry.is_dir():
            report.fail(
                "layout",
                "data/ exists at the task root, but agent inputs must live in environment/data/. "
                "Move data/ into environment/ (so it becomes environment/data/). The harness mounts "
                "environment/data/ and Docker builds from environment/, so a task-root data/ is "
                "never seen by the agent.",
            )
        else:
            kind = "directory" if entry.is_dir() else "file"
            report.fail(
                "layout",
                f"{entry.name} is a non-standard top-level {kind}. A task may contain only "
                "instruction.md, task.toml, README.md, environment/, solution/, tests/ (and eval/ "
                f"once baselines are run). Remove {entry.name} or move it into environment/, "
                "solution/, or tests/.",
            )


def check_instruction_md(task_dir: Path, report: Report) -> None:
    path = task_dir / "instruction.md"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        report.fail("instruction", f"instruction.md is not readable as UTF-8: {exc}; "
                    "re-save the file as UTF-8")
        return
    if "**Execution mode:**" in text:
        report.passed("instruction", "instruction.md contains the standard preamble (Execution mode)")
    else:
        report.warn("instruction", "instruction.md has no '**Execution mode:**' standard preamble; "
                    "add the standard execution-mode preamble at the top")
    if re.search(r"^##\s+Deliverables\b", text, re.MULTILINE):
        report.passed("instruction", "instruction.md has a '## Deliverables' heading")
    else:
        report.fail("instruction", "instruction.md has no '## Deliverables' heading; add a "
                    "'## Deliverables' section listing the required outputs")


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
                if p.is_file() and not _is_ignored_managed_path(p, root)
            )
    return [p for p in paths if p.is_file() and p.suffix not in BINARY_SUFFIXES]


def check_placeholders(task_dir: Path, report: Report) -> None:
    vocab = template_placeholder_tokens()
    offenders: list[str] = []
    for path in authored_files(task_dir):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        # Exact-token match against the templates' own placeholder vocabulary, so
        # brace escapes in real code ({{, f"$\mathrm{{CO2}}$") are never flagged.
        found = sorted(tok for tok in vocab if tok in text)
        if found:
            offenders.append(f"{path.relative_to(task_dir)} ({', '.join(found[:4])})")
    if offenders:
        report.fail("placeholders", "files still contain unfilled template placeholders: "
                    + "; ".join(offenders) + "; replace each placeholder with the real value")
    else:
        report.passed("placeholders", "no '{{' template placeholders in authored files")

    instruction = task_dir / "instruction.md"
    if instruction.is_file():
        try:
            if "<!--" in instruction.read_text(encoding="utf-8"):
                report.warn("placeholders", "instruction.md still contains HTML comments (<!--); "
                            "remove leftover authoring comments before shipping")
            else:
                report.passed("placeholders", "instruction.md has no leftover HTML comments")
        except UnicodeDecodeError:
            report.fail("placeholders", "instruction.md is not readable as UTF-8; re-save it as UTF-8")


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
        report.warn("task_id", "task.toml [metadata] task_id is missing; cannot cross-check for "
                    "stale ids. Add task_id to enable the check")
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
        # WARN, not FAIL: TASK_ID_RE describes a shape, and unrelated identifiers share
        # it — a grant number like NSF-AST-2023-004 in the README prose matches. Whether
        # a match is a stale id or a legitimate identifier is not decidable from the text.
        report.warn("task_id", f"task.toml [metadata] task_id is {task_id!r} but other "
                    f"task-id-shaped string(s) appear in authored files: {detail}. If one is a "
                    f"stale id from migration, replace it with {task_id!r}; an unrelated "
                    "identifier (a grant number, an instrument code) is fine as is")
    else:
        report.passed("task_id", f"task_id {task_id!r} is consistent across authored files")


# Name-based heuristic, advisory only (WARN): these substrings usually mean a
# wall-clock value, but deterministic science legitimately uses every one of them
# (event_timestamp, epoch, runtime_complexity, elapsed_proper_time), so a name can
# never be a FAIL verdict. The runtime determinism gate owns the real property.
_NONREPRODUCIBLE_FIELD_RE = re.compile(
    r"(runtime|elapsed|wall[_-]?clock|walltime|perf[_-]?counter|cpu[_-]?time"
    r"|\blatency\b|timestamp|datetime|\bepoch\b)", re.IGNORECASE,
)


def _collect_keys(obj: Any, out: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            _collect_keys(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_keys(v, out)


def check_answer_reproducible(
    task_dir: Path, toml_data: Optional[dict[str, Any]], parsed: dict[Path, Any], report: Report
) -> None:
    """Advisory: field NAMES that usually mean wall-clock values (timings, timestamps).

    A name is not a verdict: `event_timestamp` is a deterministic seismic arrival,
    `epoch` a J2000 astronomy epoch, `runtime_complexity` an asymptotic bound,
    `elapsed_proper_time` a relativity observable — all reproducible science that
    this pattern matches. So this only WARNs. The real check is the runtime
    determinism gate, which runs solve.py twice and compares the answer.json
    outputs; an actual wall-clock field fails it with a true error."""
    keys: set[str] = set()
    if toml_data is not None:
        schema = (toml_data.get("expected_output") or {}).get("schema") or {}
        for k in schema.get("answer_json_keys") or []:
            keys.add(str(k))
    _collect_keys(parsed.get(task_dir / "solution" / "answer.json"), keys)
    bad = sorted(k for k in keys if _NONREPRODUCIBLE_FIELD_RE.search(k))
    if bad:
        report.warn(
            "reproducibility",
            "answer.json field name(s) suggest wall-clock values: " + ", ".join(bad) + ". If they "
            "are actual runtimes/timestamps they never reproduce across runs — every agent fails "
            "the comparison — so move them to solution/report.md. If they are deterministic "
            "science (an event arrival time, a reference epoch, a complexity bound), ignore this: "
            "the runtime determinism gate (solve.py run twice, answer.json compared) is the real "
            "check.",
        )
    else:
        report.passed("reproducibility", "answer.json has no wall-clock timing / timestamp fields")


def check_schema_consistency(
    task_dir: Path, toml_data: Optional[dict[str, Any]], parsed: dict[Path, Any], report: Report
) -> None:
    """FAIL when answer_json_keys do not match solution/answer.json's top-level keys.

    Off-template [expected_output.schema] keys are NOT re-checked here: the exact
    key-set check in check_task_toml_schema (present - approved) already reports every
    stray key under expected_output.schema, so a second branch was pure redundancy."""
    if toml_data is None:
        return
    eo = toml_data.get("expected_output")
    schema = eo.get("schema") if isinstance(eo, dict) else None
    if not isinstance(schema, dict):
        return
    keys = schema.get("answer_json_keys")
    ans_path = task_dir / "solution" / "answer.json"
    ans = parsed.get(ans_path)
    # Non-empty answer_json_keys promise a golden answer.json; without the file the
    # key-match below silently skipped and the missing golden went unreported.
    if isinstance(keys, list) and keys and not ans_path.is_file():
        report.fail(
            "schema",
            "[expected_output.schema] answer_json_keys is non-empty but solution/answer.json "
            "does not exist; ship the golden answer.json those keys describe",
        )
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
            report.fail("schema", "[expected_output.schema] answer_json_keys mismatch with "
                        "solution/answer.json — " + "; ".join(bits)
                        + "; align answer_json_keys with the answer.json top-level keys")
        else:
            report.passed("schema", "answer_json_keys match solution/answer.json top-level keys")


# tests/llm_judge.py is engine machinery, identical for every task, and must never be
# edited per-task. Pin the sha256 of the canonical copy so any modification is caught.
# When llm_judge.py legitimately changes, update the canonical template
# (templates/_common/tests/llm_judge.py), re-vendor it into every task, and refresh
# this hash to the new value.
EXPECTED_LLM_JUDGE_SHA256 = (
    "4a4fcaffece99eeb82358e37e2c507b0f2b4c9e7882acc3899771bc882f5f848"
)

# solution/solve.sh and tests/test.sh are canonical, hash-pinned artifacts (like
# llm_judge.py): authors must ship them byte-for-byte from the skill templates, never
# hand-edit them per task. The pin supersedes the old string-match weight heuristic.
# When a canonical file legitimately changes, update the skill template, re-vendor it
# into every task, and refresh the corresponding hash below.
#
#   solve.sh                       -> templates/_common/solution/solve.sh
#   test.sh (default)              -> templates/_common/tests/test.sh
#   test.sh (literature_synthesis) -> templates/literature-synthesis/tests/test.sh
EXPECTED_SOLVESH_SHA256 = (
    "ebdc26eb0bf92817589400c56fe5286c44cba27ff5b5ce009d8c54413b9b6230"
)
EXPECTED_TESTSH_SHA256_DEFAULT = (
    "cb72b2b483d13e978c33416e5fc50e6df55d4ae0fc1002c31636f9529a5d4a0a"
)
EXPECTED_TESTSH_SHA256_LITSYNTH = (
    "d7b5bc3849dc72b5fb2d353bc420354c8695f0fe3adffdf18707c0df64bea023"
)


def check_solvesh_unmodified(task_dir: Path, report: Report) -> None:
    """solution/solve.sh must be byte-for-byte the canonical skill-template version."""
    path = task_dir / "solution" / "solve.sh"
    if not path.is_file():
        return  # absence is handled by the required-files check
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest == EXPECTED_SOLVESH_SHA256:
        report.passed("solve.sh", "solution/solve.sh matches the canonical version")
    else:
        report.fail(
            "solve.sh",
            "solution/solve.sh does not match the canonical version; restore it from the "
            "skill template at templates/_common/solution/solve.sh.",
        )


def check_testsh_unmodified(task_dir: Path, task_type: Optional[str], report: Report) -> None:
    """tests/test.sh must be byte-for-byte the canonical version for its task type."""
    path = task_dir / "tests" / "test.sh"
    if not path.is_file():
        return  # absence is handled by the required-files check
    if task_type == "literature_synthesis":
        expected = EXPECTED_TESTSH_SHA256_LITSYNTH
        template = "templates/literature-synthesis/tests/test.sh"
    else:
        expected = EXPECTED_TESTSH_SHA256_DEFAULT
        template = "templates/_common/tests/test.sh"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest == expected:
        report.passed("test.sh", "tests/test.sh matches the canonical version")
    else:
        report.fail(
            "test.sh",
            "tests/test.sh does not match the canonical version; restore it from the "
            f"skill template at {template}.",
        )


def check_llm_judge_unmodified(task_dir: Path, report: Report) -> None:
    """tests/llm_judge.py must be byte-for-byte the canonical engine version."""
    path = task_dir / "tests" / "llm_judge.py"
    if not path.is_file():
        return  # absence is handled by the required-files check
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest == EXPECTED_LLM_JUDGE_SHA256:
        report.passed("llm_judge", "tests/llm_judge.py matches the canonical engine version")
    else:
        report.fail(
            "llm_judge",
            "tests/llm_judge.py does not match the canonical engine version and must not be "
            "modified per-task; replace it with the copy from the skill template at "
            "templates/_common/tests/llm_judge.py.",
        )


def check_pdf_validity(task_dir: Path, report: Report) -> None:
    """Every environment/data PDF must be non-empty and start with the %PDF magic
    bytes; anything else is a corrupt or truncated download the agent cannot read."""
    data_dir = task_dir / "environment" / "data"
    if not data_dir.is_dir():
        return
    pdfs = sorted(p for p in data_dir.rglob("*.pdf") if p.is_file())
    if not pdfs:
        return
    bad = 0
    for p in pdfs:
        rel = p.relative_to(task_dir)
        try:
            with p.open("rb") as handle:
                head = handle.read(4)
        except OSError as exc:
            report.fail("pdf", f"{rel} is unreadable ({exc}); re-download the paper")
            bad += 1
            continue
        if head != b"%PDF":
            bad += 1
            report.fail("pdf", f"{rel} is corrupted or truncated (no %PDF magic bytes); "
                        "re-download the paper")
    if not bad:
        report.passed("pdf", f"all {len(pdfs)} environment/data PDF(s) start with %PDF")


# A float literal specific enough to identify a hidden case: >= 6 significant
# characters (0.12345), or scientific notation with a 5+ digit mantissa
# (1.2345e-3). Deliberately NOT shorter: round values like 25.0 or 0.05
# legitimately recur in both the prompt and the hidden cases.
_HELD_OUT_FLOAT_RE = re.compile(r"-?\d+\.\d{4,}[eE][+-]?\d+|-?\d+\.\d{5,}")


def _hidden_cases_region(text: str) -> str:
    """Source region(s) of the HIDDEN_CASES assignment in check_programmatic.py."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return ""  # the compile check reports this
    parts: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == "HIDDEN_CASES" for t in targets):
            seg = ast.get_source_segment(text, node)
            if seg:
                parts.append(seg)
    return "\n".join(parts)

# A grader's exit code must report whether the CHECKER ran, not how well the submission
# scored: test.sh treats a nonzero exit as a harness failure and replaces the real score
# with a setup_error. Exiting nonzero on an imperfect score therefore discards every
# legitimate partial score (an honest 0.0 included).
#
# Detected with the AST plus a NAME heuristic, so it can only ever WARN: whether an
# identifier holds a score is guessed from its spelling, and the guess misfires on the
# explicitly-allowed defensive pattern `if total_cases == 0: sys.exit(2)` ("total"
# matches, but that exit means the CHECKER could not run, which is correct). The real
# property is proven at runtime by the grader_robustness layer, which runs both graders
# on empty input and requires exit 0.
_SCORE_NAME_RE = re.compile(r"score|reward|frac|ratio|pass(?:ed|_rate)?|total|points", re.I)


def _mentions_score(node: "ast.AST") -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and _SCORE_NAME_RE.search(sub.id):
            return True
        if isinstance(sub, ast.Attribute) and _SCORE_NAME_RE.search(sub.attr):
            return True
    return False


def _is_nonzero_exit(node: "ast.AST") -> bool:
    """sys.exit(N)/SystemExit(N)/exit(N) with a nonzero constant, or `return N`."""
    if isinstance(node, ast.Call):
        f = node.func
        name = getattr(f, "attr", None) or getattr(f, "id", None)
        if name in {"exit", "_exit"} or name == "SystemExit":
            args = node.args
            return bool(args) and isinstance(args[0], ast.Constant) and args[0].value not in (0, None)
    if isinstance(node, ast.Constant):
        return node.value not in (0, None)
    return False


def _score_conditional_exit(tree: "ast.AST") -> bool:
    for node in ast.walk(tree):
        # `return 0 if score >= X else 1` / `sys.exit(0 if ok else 1)`
        if isinstance(node, (ast.Return, ast.Expr)):
            val = node.value
            if isinstance(val, ast.IfExp) and _mentions_score(val.test):
                if _is_nonzero_exit(val.body) or _is_nonzero_exit(val.orelse):
                    return True
            if isinstance(val, ast.Call):
                for a in val.args:
                    if isinstance(a, ast.IfExp) and _mentions_score(a.test) and (
                            _is_nonzero_exit(a.body) or _is_nonzero_exit(a.orelse)):
                        return True
        # `if score < X: sys.exit(1)` / `if score < X: return 1`
        if isinstance(node, ast.If) and _mentions_score(node.test):
            for stmt in node.body:
                inner = stmt.value if isinstance(stmt, (ast.Return, ast.Expr)) else None
                if inner is not None and _is_nonzero_exit(inner):
                    return True
                if isinstance(stmt, ast.Raise) and isinstance(stmt.exc, ast.Call) and _is_nonzero_exit(stmt.exc):
                    return True
    return False


def check_graders_exit_zero(task_dir: Path, report: Report) -> None:
    """Graders must not exit nonzero because the SUBMISSION scored badly."""
    offenders = []
    for name in ("check_programmatic.py",):
        f = task_dir / "tests" / name
        if not f.is_file():
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, SyntaxError):
            continue  # other checks report unparseable/undecodable files
        if _score_conditional_exit(tree):
            offenders.append(name)
    if offenders:
        report.warn(
            "grader_exit_code",
            ", ".join(offenders)
            + " look(s) like exiting nonzero because the submission scored badly — test.sh reads a "
            "nonzero exit as a HARNESS failure and overwrites the real score with a setup_error, so "
            "every legitimate partial score (an honest 0.0 included) would be discarded. The score "
            "belongs in the result JSON; exit nonzero only if the checker itself could not run. If "
            "this exit IS such a defensive cannot-run path (e.g. `if total_cases == 0: sys.exit(2)`), "
            "it is correct and this warning is a name-heuristic misfire; the runtime "
            "grader_robustness gate proves the real property.",
        )
    else:
        report.passed("grader_exit_code", "graders do not exit nonzero on a low score")


def check_hidden_cases_held_out(task_dir: Path, report: Report) -> None:
    """Advisory: a high-precision float from the HIDDEN_CASES assignment appearing
    verbatim in instruction.md usually means a hidden input leaked into the prompt —
    but a shared physical constant is legitimate in both, so this never FAILs."""
    cp = task_dir / "tests" / "check_programmatic.py"
    instruction = task_dir / "instruction.md"
    if not cp.is_file() or not instruction.is_file():
        return
    try:
        text = cp.read_text(encoding="utf-8")
        instr = instruction.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return  # encoding failures are reported by the dedicated checks
    region = _hidden_cases_region(text)
    if not region:
        return  # presence/non-emptiness is check_hidden_cases' job (AST there too)
    literals = sorted(set(_HELD_OUT_FLOAT_RE.findall(region)))
    leaked = [v for v in literals if v in instr]
    if leaked:
        # WARN, not FAIL: a float shared by the instruction and a hidden case is not
        # necessarily a leaked held-out input — a physical constant (6.62607015e-34)
        # legitimately appears in both. Only the author can tell a constant from a case.
        report.warn(
            "hidden_cases",
            "hidden case value(s) " + ", ".join(leaked[:5])
            + (f" (+{len(leaked) - 5} more)" if len(leaked) > 5 else "")
            + " appear verbatim in instruction.md. If a value is a held-out INPUT, change it — "
            "hidden inputs must differ from every prompt example; if it is a shared physical "
            "constant, this is fine as is",
        )
    else:
        report.passed(
            "hidden_cases",
            f"no HIDDEN_CASES float literal appears verbatim in instruction.md "
            f"({len(literals)} literal(s) checked)",
        )


def _has_crlf(p: Path) -> bool:
    """Read in bounded chunks; stop at the first CR (don't slurp huge files).
    Ported from qceval static.line_endings, CI's blocking twin."""
    try:
        with p.open("rb") as fh:
            while chunk := fh.read(65536):
                if b"\r" in chunk:
                    return True
    except OSError:
        return False
    return False


def check_line_endings(task_dir: Path, report: Report) -> None:
    """No CRLF in shell scripts, Dockerfiles, or patch payloads: a \\r at the end of a
    shebang execs "sh\\r", a patch hunk with \\r fails to apply. Exact — a byte either
    is 0x0d or is not."""
    targets = [p for p in iter_task_files(task_dir)
               if p.suffix in (".sh", ".patch") or p.name == "Dockerfile"]
    bad = [str(p.relative_to(task_dir)) for p in targets if _has_crlf(p)]
    if bad:
        report.fail(
            "line_endings",
            "CRLF line endings in: " + ", ".join(bad[:5])
            + (f" (+{len(bad) - 5} more)" if len(bad) > 5 else "")
            + "; normalize to LF (dos2unix, or .gitattributes '*.sh text eol=lf') — a "
            "carriage return in a shebang or a patch hunk breaks it at run time",
        )
    elif targets:
        report.passed("line_endings", f"no CRLF in {len(targets)} .sh/.patch/Dockerfile file(s)")


# Paths the harness bind-mounts into the containers, so a COPY destination under any of
# them is silently shadowed at run time. Values from qceval's
# projects/scicode/manifest.toml mount_paths (results/tests/solution). The data mount
# (/home/agent/data) is deliberately absent: COPYing environment/data/ into it is the
# intended delivery path.
_HARNESS_MOUNTS = ("/home/agent/results", "/tests", "/home/agent/solution")


def check_mount_shadow(task_dir: Path, report: Report) -> None:
    """Ported from qceval static.environment_static's no_mount_shadow."""
    path = task_dir / "environment" / "Dockerfile"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return  # check_dockerfile reports the encoding failure
    shadowed = []
    for _srcs, dest in _dockerfile_copies(text):
        d = dest.rstrip("/")
        if any(d == m or d.startswith(m + "/") for m in _HARNESS_MOUNTS):
            shadowed.append(dest)
    if shadowed:
        report.fail(
            "mount_shadow",
            "environment/Dockerfile COPYs into harness-mounted path(s): " + ", ".join(shadowed)
            + ". The harness bind-mounts " + ", ".join(_HARNESS_MOUNTS) + " over the image at "
            "run time, so anything COPY'd there is invisible; deliver files elsewhere "
            "(agent inputs belong in /home/agent/data via COPY data/).",
        )
    else:
        report.passed("mount_shadow", "no COPY destination under a harness mount")


def check_path_lengths(task_dir: Path, report: Report) -> None:
    """Ported from qceval static.asset_integrity: 240 leaves headroom under common
    255-byte filesystem and archiver limits. The checkout/runner prefix is irrelevant;
    archives contain repository-relative paths. Standalone task dirs fall back to
    task-relative paths."""
    task_dir = task_dir.absolute()
    root = next(
        (
            p for p in (task_dir, *task_dir.parents)
            if (p / ".git").exists()
            or ((p / ".github").is_dir() and (p / ".agents").exists())
        ),
        task_dir,
    )
    # iter_task_files already preserves authored dist/build/vendor trees while
    # excluding only root eval/, .git, and proven-generated import caches. Add every
    # authored symlink explicitly: Path.is_file() intentionally omits directory and
    # broken symlinks even though their archive names still count toward the limit.
    archive_entries = list(iter_task_files(task_dir))
    archive_entries.extend(
        p for p in sorted(task_dir.rglob("*"))
        if p.is_symlink()
        and p.relative_to(task_dir).parts[:1] != ("eval",)
        and ".git" not in p.relative_to(task_dir).parts
    )
    relative_paths = [p.absolute().relative_to(root) for p in archive_entries]
    too_long = [str(p) for p in relative_paths if len(str(p)) > 240]
    if too_long:
        report.fail(
            "path_lengths",
            f"{len(too_long)} path(s) exceed 240 characters (first: {too_long[0]}); "
            "shorten the file or directory names",
        )
    else:
        report.passed("path_lengths", "all file paths are within 240 characters")


# Canonical vocabularies from the type specs (reference/task-types/*.md). These copies
# are THE definitions: qceval's (projects/scicode/layers/tasktype.py _BUG_TYPES /
# _VERDICT_VOCAB) are being retired in favour of these.
_BUG_TYPES = frozenset({
    "indexing", "orientation", "unit_conversion", "statistical_formula", "parser",
    "sparse_access", "numerical_stability", "data_alignment", "other"})
_VERDICT_VOCAB = frozenset({
    "supported", "not_supported", "inconclusive", "partially_supported"})


def check_answer_enums(
    task_dir: Path, task_type: str, parsed: dict[Path, Any], report: Report
) -> None:
    """Golden answer.json enum fields must use the controlled vocabulary of their task
    type. Exact: membership of a JSON value in a spec-defined enum."""
    ans = parsed.get(task_dir / "solution" / "answer.json")
    if not isinstance(ans, dict):
        return
    if task_type == "error_diagnosis" and "bug_type" in ans:
        bt = ans["bug_type"]
        if bt in _BUG_TYPES:
            report.passed("answer_enums", f"bug_type {bt!r} is in the canonical vocabulary")
        else:
            report.fail("answer_enums", f"solution/answer.json bug_type is {bt!r}; set it to one "
                        f"of {sorted(_BUG_TYPES)} (the canonical error_diagnosis vocabulary)")
    if task_type == "hypothesis_validation" and "hypothesis_verdict" in ans:
        v = ans["hypothesis_verdict"]
        if v in _VERDICT_VOCAB:
            report.passed("answer_enums", f"hypothesis_verdict {v!r} is in the canonical vocabulary")
        else:
            report.fail("answer_enums", f"solution/answer.json hypothesis_verdict is {v!r}; set it "
                        f"to one of {sorted(_VERDICT_VOCAB)} (the canonical vocabulary)")


# Spec basis: reference/task-types/literature-synthesis.md (3-10 source papers).
_MIN_SOURCE_PDFS = 3
_MAX_SOURCE_PDFS = 10


def check_source_pdf_count(task_dir: Path, task_type: str, report: Report) -> None:
    """literature_synthesis needs several papers for real cross-source pressure.
    Recursive: the spec fixes the COUNT of source papers, not the directory layout,
    so environment/data/papers/*.pdf is legitimate. The floor FAILs; the ceiling
    only WARNs — too many papers dilutes synthesis depth, but that is a review
    call, not a structural error."""
    if task_type != "literature_synthesis":
        return
    data_dir = task_dir / "environment" / "data"
    pdfs = sorted(p for p in data_dir.rglob("*.pdf") if p.is_file()) if data_dir.is_dir() else []
    if len(pdfs) < _MIN_SOURCE_PDFS:
        report.fail("source_pdfs", f"literature_synthesis ships {len(pdfs)} PDF(s) under "
                    f"environment/data/ but needs at least {_MIN_SOURCE_PDFS}; with fewer "
                    "papers the task reduces to retrieval, not synthesis")
    elif len(pdfs) > _MAX_SOURCE_PDFS:
        report.warn("source_pdfs", f"literature_synthesis ships {len(pdfs)} PDF(s) under "
                    f"environment/data/; the spec corpus is {_MIN_SOURCE_PDFS}-"
                    f"{_MAX_SOURCE_PDFS} papers — trim the corpus, or keep it only if every "
                    "paper carries synthesis weight")
    else:
        report.passed("source_pdfs", f"{len(pdfs)} source PDF(s) under environment/data/ "
                      f"(spec corpus {_MIN_SOURCE_PDFS}-{_MAX_SOURCE_PDFS})")


_JUDGE_TAG_RE = re.compile(r"^[A-Za-z0-9_]+$")
_JUDGE_CONFIG_KEYS = frozenset({
    "task_context", "text_deliverables", "figure_files", "figure_dir",
})
_JUDGE_DELIVERABLE_KEYS = frozenset({
    "label", "tag", "path", "code_dir", "required_files", "max_files", "globs",
    "note", "optional",
})
_EXTERNAL_TRAJECTORY = "/logs/agent/trajectory.json"
_JUDGE_DEFAULT_CODE_GLOBS = ("**/*.py", "**/*.ipynb")
_JUDGE_CODE_NOISE_PARTS = frozenset({"__pycache__", ".ipynb_checkpoints"})
_RUBRIC_CONTEXT_INPUTS = frozenset({"instruction", "trajectory"})


def _normalize_rubric_input(raw: str) -> str | None:
    """Normalize one exact result-relative artifact or directory declaration."""
    if not isinstance(raw, str):
        return None
    value = raw.strip().rstrip("/")
    if (not value or value == "." or value.startswith(("/", "~"))
            or re.match(r"^[A-Za-z]:", value) is not None
            or ".." in Path(value).parts or "\\" in value or "\x00" in value
            or any(char in value for char in "*?[")):
        return None
    return Path(value).as_posix()


def _rubric_input_overlaps(left: str, right: str) -> bool:
    """Directory evidence declarations cover their configured descendants."""
    a = _normalize_rubric_input(left)
    b = _normalize_rubric_input(right)
    if a is None or b is None:
        return False
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _unknown_non_comment_keys(values: set[str], allowed: frozenset[str] | set[str]) -> list[str]:
    """Canonical configs permit documentation-only keys prefixed `_comment`."""
    return sorted(
        key for key in values - set(allowed) if not key.startswith("_comment")
    )


def check_judge_config(
    task_dir: Path,
    task_type: str,
    toml_data: dict[str, Any],
    parsed: dict[Path, Any],
    report: Report,
) -> None:
    """Mirror the canonical judge loader and close every attachment path.

    A structurally valid config can still read outside /home/agent/results because
    pathlib discards the results root for absolute operands and resolves ``..``.
    Permit only authored result artifacts declared by the task, plus Harbor's one
    exact external trajectory path.
    """
    path = task_dir / "tests" / "judge_config.json"
    data = parsed.get(path)
    if data is None:
        return  # absence and parse failures are reported by the dedicated checks
    problems: list[str] = []
    if not isinstance(data, dict):
        problems.append("top level must be a JSON object")
    else:
        extra_top = _unknown_non_comment_keys(set(data), _JUDGE_CONFIG_KEYS)
        if extra_top:
            problems.append(f"unknown top-level keys: {extra_top}")
        tc = data.get("task_context")
        if not (isinstance(tc, str) and tc.strip()):
            problems.append("task_context must be a non-empty string")
        instruction = (task_dir / "instruction.md").read_text(
            encoding="utf-8", errors="ignore"
        ) if (task_dir / "instruction.md").is_file() else ""
        declared_results = _declared_result_paths(instruction)
        solution = task_dir / "solution"
        attachment_owners: dict[str, str] = {}
        attached_result_files: set[str] = set()

        def record_attachment(rel: str, owner: str) -> None:
            previous = attachment_owners.get(rel)
            if previous is not None:
                problems.append(
                    f"{owner} duplicates/overlaps attachment {rel!r} already owned by {previous}"
                )
                return
            attachment_owners[rel] = owner
            attached_result_files.add(rel)

        td = data.get("text_deliverables")
        if not isinstance(td, list) or not td:
            problems.append("text_deliverables must be a non-empty list")
        else:
            seen_tags: set[str] = set()
            for i, entry in enumerate(td):
                where = f"text_deliverables[{i}]"
                if not isinstance(entry, dict):
                    problems.append(f"{where} must be an object")
                    continue
                extra = _unknown_non_comment_keys(set(entry), _JUDGE_DELIVERABLE_KEYS)
                if extra:
                    problems.append(f"{where} has unknown keys {extra}")
                if not (isinstance(entry.get("label"), str) and entry["label"]):
                    problems.append(f"{where}.label must be a non-empty string")
                tag = entry.get("tag")
                if not (isinstance(tag, str) and _JUDGE_TAG_RE.fullmatch(tag)):
                    problems.append(f"{where}.tag must match [A-Za-z0-9_]+")
                elif tag in seen_tags:
                    problems.append(f"{where}.tag {tag!r} is duplicated")
                else:
                    seen_tags.add(tag)

                present = [
                    key for key in ("path", "code_dir")
                    if isinstance(entry.get(key), str) and bool(entry[key])
                ]
                malformed_sources = [
                    key for key in ("path", "code_dir")
                    if key in entry and not (
                        isinstance(entry[key], str) and bool(entry[key])
                    )
                ]
                if malformed_sources:
                    problems.append(
                        f"{where} source values must be non-empty strings: {malformed_sources}"
                    )
                if len(present) != 1:
                    problems.append(
                        f"{where} must have exactly one of path or code_dir"
                    )

                if "max_files" in entry and (
                    "code_dir" not in present
                    or type(entry["max_files"]) is not int
                    or entry["max_files"] < 1
                ):
                    problems.append(
                        f"{where}.max_files requires code_dir and a positive integer"
                    )
                if "globs" in entry:
                    globs = entry["globs"]
                    if ("code_dir" not in present or not isinstance(globs, list)
                            or not globs or not all(
                                isinstance(glob, str) and glob
                                and _safe_relative_declaration(glob)
                                and "\\" not in glob
                                and re.match(r"^[A-Za-z]:", glob) is None
                                and "\x00" not in glob
                                and all(
                                    "**" not in part or part == "**"
                                    for part in Path(glob).parts
                                )
                                for glob in globs
                            )):
                        problems.append(
                            f"{where}.globs requires code_dir and a non-empty list of "
                            "safe relative patterns"
                        )
                required_files = entry.get("required_files")
                if "code_dir" in present:
                    if (not isinstance(required_files, list)
                            or not all(
                                isinstance(name, str) and name
                                and _safe_relative_declaration(name)
                                and "\\" not in name
                                and "\x00" not in name
                                and re.match(r"^[A-Za-z]:", name) is None
                                and not any(char in name for char in "*?[")
                                for name in required_files
                            )
                            or len(required_files) != len(set(required_files))):
                        problems.append(
                            f"{where}.required_files must be a duplicate-free list of "
                            "exact safe paths relative to code_dir"
                        )
                        required_files = []
                    max_files = entry.get("max_files", 8)
                    if (type(max_files) is int
                            and len(required_files) > max_files):
                        problems.append(
                            f"{where}.max_files={max_files} is smaller than its "
                            f"{len(required_files)} required_files"
                        )
                elif "required_files" in entry:
                    problems.append(
                        f"{where}.required_files is valid only with code_dir"
                    )
                if "note" in entry and not isinstance(entry["note"], str):
                    problems.append(f"{where}.note must be a string")
                if "optional" in entry and not isinstance(entry["optional"], bool):
                    problems.append(f"{where}.optional must be a boolean")

                if len(present) == 1:
                    source_key = present[0]
                    raw_source = entry[source_key]
                    if source_key == "path" and raw_source == _EXTERNAL_TRAJECTORY:
                        if entry.get("optional") is not True:
                            problems.append(
                                f"{where} external trajectory must set optional=true"
                            )
                        record_attachment(_EXTERNAL_TRAJECTORY, where)
                        continue
                    if entry.get("optional") is True:
                        problems.append(
                            f"{where}.optional=true is allowed only for exact external "
                            f"trajectory {_EXTERNAL_TRAJECTORY}; shipped result artifacts are required"
                        )
                    if (not _safe_relative_declaration(raw_source)
                            or Path(raw_source) == Path(".")
                            or "\\" in raw_source
                            or "\x00" in raw_source
                            or re.match(r"^[A-Za-z]:", raw_source) is not None
                            or any(ch in raw_source for ch in "*?[")):
                        problems.append(
                            f"{where}.{source_key} must be a safe exact path relative to "
                            "/home/agent/results"
                        )
                        continue
                    source = raw_source.removeprefix("./").rstrip("/")
                    target = solution / source
                    if source_key == "path":
                        declared = target.is_file() and any(
                            _solution_declaration_covers(source, declaration, solution)
                            for declaration in declared_results
                        )
                        record_attachment(source, where)
                    else:
                        files = [
                            child for child in target.rglob("*")
                            if child.is_file() and not child.is_symlink()
                            and not _is_ignored_managed_path(child, target)
                        ] if target.is_dir() and not target.is_symlink() else []
                        declared = bool(files) and all(
                            any(_solution_declaration_covers(
                                child.relative_to(solution).as_posix(), declaration, solution
                            ) for declaration in declared_results)
                            for child in files
                        )
                    if not declared:
                        problems.append(
                            f"{where}.{source_key} {raw_source!r} is not a shipped artifact "
                            "inside the task's declared Deliverables interface"
                        )
                    if source_key == "code_dir" and target.is_dir():
                        globs = entry.get("globs", list(_JUDGE_DEFAULT_CODE_GLOBS))
                        if (isinstance(globs, list) and globs
                                and all(isinstance(glob, str) and glob
                                        and _safe_relative_declaration(glob)
                                        and "\\" not in glob
                                        and re.match(r"^[A-Za-z]:", glob) is None
                                        and "\x00" not in glob
                                        and not glob.endswith("/")
                                        and Path(glob).parts[-1] != "**"
                                        and all(
                                            "**" not in part or part == "**"
                                            for part in Path(glob).parts
                                        )
                                        for glob in globs)):
                            matched: set[Path] = set()
                            for glob in globs:
                                try:
                                    globbed = list(target.glob(glob))
                                except ValueError as exc:
                                    problems.append(
                                        f"{where}.globs pattern {glob!r} is invalid: {exc}"
                                    )
                                    continue
                                for candidate in globbed:
                                    if (not candidate.is_file() or candidate.is_symlink()
                                            or any(
                                                part in _JUDGE_CODE_NOISE_PARTS
                                                or part.startswith(".")
                                                for part in candidate.relative_to(target).parts
                                            )):
                                        continue
                                    matched.add(candidate)
                            max_files = entry.get("max_files", 8)
                            if not matched:
                                problems.append(
                                    f"{where}.code_dir {raw_source!r} has no files matching "
                                    f"the effective globs {globs}"
                                )

                            expected_required: set[str] = set()
                            schema = (toml_data.get("expected_output") or {}).get("schema") or {}
                            if source == "code" and isinstance(schema, dict):
                                declarations = schema.get("code_files", [])
                                if isinstance(declarations, list):
                                    for declaration in declarations:
                                        if (not isinstance(declaration, str)
                                                or not _safe_relative_declaration(declaration)
                                                or any(char in declaration for char in "*?[")
                                                or declaration.rstrip().endswith("/")):
                                            continue
                                        normalized = declaration.removeprefix("./")
                                        rel_required = (
                                            normalized[len("code/"):]
                                            if normalized.startswith("code/")
                                            else normalized
                                        )
                                        if (target / rel_required).is_file():
                                            expected_required.add(rel_required)
                            for declaration in declared_results:
                                normalized = declaration.removeprefix("./")
                                prefix = source + "/"
                                if (not normalized.startswith(prefix)
                                        or normalized.endswith("/")
                                        or any(char in normalized for char in "*?[")
                                        or not (solution / normalized).is_file()):
                                    continue
                                expected_required.add(normalized[len(prefix):])

                            actual_required = set(required_files or [])
                            if actual_required != expected_required:
                                problems.append(
                                    f"{where}.required_files must exactly match the authored "
                                    f"exact-file contract for {source!r}; expected="
                                    f"{sorted(expected_required)}, got={sorted(actual_required)}"
                                )

                            # Runtime prepends exact required files before adding glob matches,
                            # so a required file need not itself match a glob. Mirror that union
                            # both for max_files enforcement and attachment coverage.
                            required_candidates = {
                                target / name for name in actual_required
                                if (target / name).is_file()
                                and not (target / name).is_symlink()
                            }
                            exposed = matched | required_candidates
                            if type(max_files) is int and len(exposed) > max_files:
                                problems.append(
                                    f"{where} matches {len(exposed)} files but max_files="
                                    f"{max_files}; narrow globs or raise max_files so the judge "
                                    "sees every matched golden file"
                                )
                            for candidate in sorted(exposed):
                                record_attachment(
                                    candidate.relative_to(solution).as_posix(), where
                                )

            schema = (toml_data.get("expected_output") or {}).get("schema") or {}
            required_attachments = {"report.md", "answer.json"}
            if isinstance(schema, dict):
                required_attachments.update(
                    value.removeprefix("./")
                    for value in schema.get("artifact_files", [])
                    if isinstance(value, str) and value
                    and _safe_relative_declaration(value)
                )
            if task_type == "hypothesis_validation":
                required_attachments.add("design.md")

            required_dirs = ["code"]
            if task_type == "code_generation":
                required_dirs.append("tests")
            if task_type == "tool_orchestration":
                required_dirs.append("intermediate")
            if task_type == "error_diagnosis":
                required_dirs.append("validation")
            for dirname in required_dirs:
                directory = solution / dirname
                if not directory.is_dir() or directory.is_symlink():
                    continue  # the managed-layout check reports missing/wrong kinds
                required_attachments.update(
                    candidate.relative_to(solution).as_posix()
                    for candidate in directory.rglob("*")
                    if candidate.is_file() and not candidate.is_symlink()
                    and not _is_ignored_managed_path(candidate, directory)
                )
            missing_attachments = sorted(required_attachments - attached_result_files)
            if missing_attachments:
                problems.append(
                    "text_deliverables does not expose every required judge-owned result: "
                    + ", ".join(missing_attachments)
                )

        figs_raw = data.get("figure_files", [])
        figure_names: list[str] = []
        if not isinstance(figs_raw, list):
            problems.append("figure_files must be a list")
        else:
            for i, figure in enumerate(figs_raw):
                where = f"figure_files[{i}]"
                if isinstance(figure, str):
                    name = figure
                elif isinstance(figure, dict):
                    extra = _unknown_non_comment_keys(set(figure), {"name", "label"})
                    if extra:
                        problems.append(f"{where} has unknown keys {extra}")
                    name = figure.get("name")
                    if ("label" in figure and figure["label"] is not None
                            and not isinstance(figure["label"], str)):
                        problems.append(f"{where}.label must be a string")
                else:
                    problems.append(f"{where} must be a string or name/label object")
                    continue
                if not (isinstance(name, str) and name):
                    problems.append(f"{where}.name must be a non-empty string")
                    continue
                if (Path(name).name != name or not _safe_relative_declaration(name)
                        or "\\" in name or "\x00" in name
                        or re.match(r"^[A-Za-z]:", name) is not None
                        or any(ch in name for ch in "*?[")):
                    problems.append(f"{where}.name must be one safe figure filename")
                figure_names.append(name)
            if len(figure_names) != len(set(figure_names)):
                problems.append("figure_files must not contain duplicate names")

        figure_dir = data.get("figure_dir", "figures")
        if not isinstance(figure_dir, str) or not figure_dir:
            problems.append("figure_dir must be a non-empty string")
        elif figure_dir != "figures":
            problems.append("figure_dir must be exactly 'figures'")

        schema = (toml_data.get("expected_output") or {}).get("schema") or {}
        expected_figures = schema.get("figures", []) if isinstance(schema, dict) else []
        if (isinstance(expected_figures, list)
                and all(isinstance(name, str) for name in expected_figures)
                and set(figure_names) != set(expected_figures)):
            problems.append(
                "figure_files must exactly match [expected_output.schema].figures; "
                f"expected={sorted(expected_figures)}, got={sorted(figure_names)}"
            )

        evidence_surfaces = set(attached_result_files)
        evidence_surfaces.update(
            f"{figure_dir}/{name}" for name in figure_names
            if isinstance(figure_dir, str)
        )
        rubric_data = parsed.get(task_dir / "tests" / "rubric.json")
        rubric_items = (
            rubric_data.get("rubrics") if isinstance(rubric_data, dict) else None
        )
        if isinstance(rubric_items, list):
            for index, item in enumerate(rubric_items, start=1):
                if not isinstance(item, dict) or "grader_inputs" not in item:
                    continue
                raw_inputs = item.get("grader_inputs")
                if not isinstance(raw_inputs, list):
                    continue  # check_rubric reports the shape error
                normalized = [
                    _normalize_rubric_input(value)
                    for value in raw_inputs if isinstance(value, str)
                ]
                if (len(normalized) != len(raw_inputs)
                        or any(value is None for value in normalized)):
                    problems.append(
                        f"rubric item {index}.grader_inputs contains an unsafe or "
                        "non-path value"
                    )
                    continue
                inputs = [value for value in normalized if value is not None]
                if len(inputs) != len(set(inputs)):
                    problems.append(
                        f"rubric item {index}.grader_inputs contains duplicate paths "
                        "after normalization"
                    )
                if inputs and all(value in _RUBRIC_CONTEXT_INPUTS for value in inputs):
                    problems.append(
                        f"rubric item {index}.grader_inputs must include agent-authored "
                        "result evidence, not only instruction/trajectory context"
                    )
                for value in inputs:
                    if value == "instruction":
                        continue
                    if value == "trajectory":
                        if _EXTERNAL_TRAJECTORY not in evidence_surfaces:
                            problems.append(
                                f"rubric item {index}.grader_inputs names trajectory but "
                                "judge_config does not expose the optional trajectory"
                            )
                        continue
                    if not any(
                        _rubric_input_overlaps(value, surface)
                        for surface in evidence_surfaces
                    ):
                        problems.append(
                            f"rubric item {index}.grader_inputs path {value!r} is not "
                            "exposed by judge_config"
                        )
    if problems:
        report.fail("judge_config", "tests/judge_config.json shape violation(s): "
                    + "; ".join(problems[:8])
                    + (f" (+{len(problems) - 8} more)" if len(problems) > 8 else "")
                    + "; fix the runtime loader contract and attachment allowlist")
    else:
        report.passed(
            "judge_config",
            "tests/judge_config.json matches the runtime loader and declared attachment interface",
        )


def check_declared_files_exist(task_dir: Path, toml_data: dict[str, Any], report: Report) -> None:
    """Every file task.toml declares must exist: [reference_solution] paths (task-root
    relative) and [input_data] files[].name entries (under environment/data/; a name may
    be a glob like "P*.pdf" covering a paper corpus, so match glob-aware)."""
    problems: list[str] = []
    ref = toml_data.get("reference_solution")
    if isinstance(ref, dict):
        declared = [v for k in ("script", "golden_answer_json")
                    if isinstance(v := ref.get(k), str) and v]
        figs = ref.get("figures")
        if isinstance(figs, list):
            declared.extend(v for v in figs if isinstance(v, str) and v)
        for rel in declared:
            if not _safe_relative_declaration(rel):
                problems.append(
                    f"[reference_solution] declaration {rel!r} must be task-relative without '..'"
                )
            elif not (task_dir / rel).is_file():
                problems.append(f"[reference_solution] declares {rel} but the file does not exist")
    data_dir = task_dir / "environment" / "data"
    files = (toml_data.get("input_data") or {}).get("files")
    if isinstance(files, list):
        for i, entry in enumerate(files):
            if not isinstance(entry, dict):
                continue  # shape is checked by check_task_toml_schema
            name = entry.get("name")
            if not (isinstance(name, str) and name):
                continue
            if not _safe_relative_declaration(name):
                problems.append(
                    f"[input_data] files[{i}] name {name!r} must stay under environment/data/"
                )
                continue
            try:
                raw_hits = list(data_dir.glob(name)) if data_dir.is_dir() else []
            except (ValueError, NotImplementedError):
                raw_hits = []
            hits = [
                hit for hit in raw_hits
                if ((hit.is_file() and not hit.is_symlink()
                     and not _is_ignored_managed_path(hit, data_dir))
                    or (hit.is_dir() and is_nonempty_dir(hit)))
            ]
            if hits:
                continue
            problems.append(f"[input_data] files[{i}] names {name!r}, which matches nothing "
                            "under environment/data/")
    if problems:
        report.fail("declared_files", "; ".join(problems[:5])
                    + (f" (+{len(problems) - 5} more)" if len(problems) > 5 else "")
                    + "; every declared file must ship, or the declaration must go")
    else:
        report.passed("declared_files", "all [reference_solution] and [input_data] file "
                      "declarations resolve to shipped files")


_MARKER = {"PASS": "✓", "WARN": "!", "FAIL": "✗"}


def print_report(report: Report, task_dir: Path, task_type: str) -> None:
    print(f"Task: {task_dir}")
    print(f"Type: {task_type}")
    for status in ("PASS", "WARN", "FAIL"):
        rows = [r for r in report.results if r["status"] == status]
        if not rows:
            continue
        print(f"\n{status} ({len(rows)})")
        for r in rows:
            print(f"  {_MARKER[status]} [{r['check']}] {r['message']}")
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

    # Resolve only after checking the supplied leaf itself. Resolving first erases a
    # symlink task root and makes the target tree look legitimate to _task_symlinks().
    supplied_task_dir: Path = args.task_dir
    if supplied_task_dir.is_symlink():
        task_dir = supplied_task_dir.absolute()
        report = Report()
        report.fail(
            "symlinks",
            "the task directory itself is a symlink; validate a real task directory "
            "inside the repository instead",
        )
        early_type = normalize_type(args.task_type) if args.task_type is not None else None
        if args.json:
            print(json.dumps({
                "task_dir": str(task_dir),
                "task_type": early_type,
                "results": report.results,
                "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
                "exit_code": 1,
            }, indent=2))
        else:
            print_report(report, task_dir, early_type or "unknown")
        return 1

    task_dir: Path = supplied_task_dir.resolve()
    if not task_dir.is_dir():
        print(f"error: {task_dir} is not a directory", file=sys.stderr)
        return 1

    report = Report()
    symlinks = _task_symlinks(task_dir)
    if symlinks:
        rels = [path.relative_to(task_dir).as_posix() for path in symlinks]
        report.fail(
            "symlinks",
            "task trees must not contain symlinks (they can escape the declared layout): "
            + ", ".join(rels[:8])
            + (f" (+{len(rels) - 8} more)" if len(rels) > 8 else ""),
        )
        early_type = normalize_type(args.task_type) if args.task_type is not None else None
        if args.json:
            print(json.dumps({
                "task_dir": str(task_dir),
                "task_type": early_type,
                "results": report.results,
                "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
                "exit_code": 1,
            }, indent=2))
        else:
            print_report(report, task_dir, early_type or "unknown")
        return 1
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
        check_tests_allowlist(task_dir, task_type, report)
        check_python_compiles(task_dir, report)
        parsed = check_json_parses(task_dir, report)
        check_rubric(task_dir, spec, parsed, report, task_type)
        check_tags(toml_data, report)
        if toml_data is not None:
            check_task_toml_schema(toml_data, task_type, report, task_dir)
            check_task_id_consistency(task_dir, toml_data, report)
            check_schema_consistency(task_dir, toml_data, parsed, report)
            check_answer_reproducible(task_dir, toml_data, parsed, report)
            check_managed_directory_layout(task_dir, task_type, toml_data, report)
        check_solvesh_unmodified(task_dir, report)
        check_testsh_unmodified(task_dir, task_type, report)
        check_llm_judge_unmodified(task_dir, report)
        check_instruction_md(task_dir, report)
        check_dockerfile(task_dir, report)
        check_top_level_layout(task_dir, report)
        check_placeholders(task_dir, report)
        check_pdf_validity(task_dir, report)
        check_hidden_cases_held_out(task_dir, report)
        check_graders_exit_zero(task_dir, report)
        check_line_endings(task_dir, report)
        check_mount_shadow(task_dir, report)
        check_path_lengths(task_dir, report)
        check_answer_enums(task_dir, task_type, parsed, report)
        check_source_pdf_count(task_dir, task_type, report)
        if toml_data is not None:
            check_judge_config(task_dir, task_type, toml_data, parsed, report)
        if toml_data is not None:
            check_declared_files_exist(task_dir, toml_data, report)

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
