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
    +-- tests/           check_programmatic.py, check_structural.py,
    |                    llm_judge.py, judge_config.json, rubric.json, test.sh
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
(all three graders run, reward.txt always written, graders guarded against a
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
import fnmatch
import hashlib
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
        "servers, which the Tool Orchestration spec forbids outright (agents must reach "
        "tools through ordinary web APIs); env/cpus/memory_mb/gpus change the run "
        "conditions. Put dependencies in environment/Dockerfile. The only env table the "
        "approved schema allows is [verifier.env], which keys the verifier container."
    ),
    "agent": (
        "The agent's run conditions are the harness's, not the task's, and harbor DOES read "
        "this table. [agent].timeout_sec overrides the fleet-wide agent budget, so the task "
        "grants itself more (or less) time than every other task — its reward stops being "
        "comparable and the difficulty calibration is corrupted (more time reads as 'too "
        "easy'). network_mode/allowed_hosts flip network access during the AGENT phase, so "
        "an offline task can silently gain internet (and stops testing what it claims), or "
        "a tool_orchestration task loses the API access it was built around. user runs the "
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
    try:
        with tpl.open("rb") as fh:
            keys = _flatten_keys(tomllib.load(fh))
        if keys:
            return keys
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return {
        "artifacts",
        "metadata", "metadata.task_id", "metadata.domain", "metadata.domain_name",
        "metadata.tags", "metadata.task_type",
        "task", "task.name", "task.description",
        "input_data", "input_data.description", "input_data.data_path", "input_data.files",
        "expected_output", "expected_output.description", "expected_output.schema",
        "expected_output.schema.answer_json_keys", "expected_output.schema.code_files",
        "expected_output.schema.figures", "expected_output.schema.report_sections",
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
    "{{AFFECTED_FUNCTION}}", "{{APPLICABILITY}}", "{{ASSUMPTION}}", "{{BUG_FILE}}",
    "{{BUG_LOCATION}}", "{{CHANGED_FILE}}", "{{CI_OR_VARIABILITY_STATEMENT}}", "{{CLAIM}}",
    "{{COMPARISON_1}}", "{{COMPARISON_2}}", "{{CONCLUSION}}", "{{CONCRETE_NEXT_CHECK}}",
    "{{CONDITIONS_THE_RESULTS_DO_NOT_COVER}}", "{{CONFOUNDER_OR_ALTERNATIVE}}", "{{DATE}}",
    "{{DOMAIN_CODE_COMPACT}}", "{{DOMAIN_CODE}}", "{{DOMAIN_NAME}}", "{{EFFECT_NAME}}",
    "{{EVIDENCE_TIED_LIMITATION}}", "{{FIGURE_FILES}}", "{{FIGURE}}", "{{FILE_1}}",
    "{{FILE_2}}", "{{FILE_DESCRIPTION}}", "{{FILE_NAME}}", "{{FILE}}", "{{FORMAT}}",
    "{{FUNCTION_NAME}}", "{{GAP}}", "{{HIDDEN_GENERALIZATION_CLAIM}}",
    "{{HYPOTHESIS_STATEMENT}}", "{{INVARIANT_NAME}}", "{{MODULE_NAME}}", "{{NATURE}}",
    "{{NEXT_VALIDATION}}", "{{ONE_SENTENCE_CONCLUSION}}",
    "{{ONE_SENTENCE_INPUT_DESCRIPTION}}", "{{ONE_SENTENCE_OUTPUT_DESCRIPTION}}",
    "{{ONE_SENTENCE_TASK_DESCRIPTION}}", "{{PAPER_1_FILE}}", "{{PAPER_1_TITLE}}",
    "{{PAPER_2_FILE}}", "{{PAPER_2_TITLE}}", "{{PAPER_3_FILE}}", "{{PAPER_3_TITLE}}",
    "{{PATCH_SUMMARY}}", "{{PRIMARY_METRIC}}", "{{QUESTION_1}}", "{{QUESTION_2}}",
    "{{REPORT_SECTIONS}}", "{{REPRODUCTION_COMMAND}}", "{{RESOLUTION}}", "{{RISK}}",
    "{{ROBUSTNESS_CHECK_RESULT}}", "{{ROOT_CAUSE_SUMMARY}}", "{{SCIENTIFIC_IMPACT}}",
    "{{SEED_OR_NULL}}", "{{SOURCE_AUTHORS}}", "{{SOURCE_DATE}}", "{{SOURCE_LICENSE}}",
    "{{SOURCE_TITLE}}", "{{SOURCE_URL}}", "{{STATISTIC_1}}", "{{STATISTIC_2}}",
    "{{STATISTIC_AND_VALUE}}", "{{STRESS_TEST_OR_BASELINE_OR_SENSITIVITY_REQUIREMENT}}",
    "{{TASK_DIR_NAME}}", "{{TASK_NAME}}", "{{TASK_NUM}}", "{{TASK_TITLE}}",
    "{{TASK_TYPE_SNAKE}}", "{{TASK_TYPE}}", "{{TOPIC}}", "{{TYPE_CODE}}", "{{UNITS}}",
    "{{VALIDATION}}", "{{WHAT_THE_EFFECT_MEANS_IN_PRACTICE}}",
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
                    "answer_json_keys/code_files/figures/report_sections lists")
    else:
        for key in ("answer_json_keys", "code_files", "figures", "report_sections"):
            if not isinstance(schema.get(key), list):
                report.fail("task.toml", f"[expected_output.schema] {key} must be a list "
                            f"(set {key} = [] if none apply)")

    ev = toml_data.get("eval_config")
    if isinstance(ev, dict):
        pw, jw = ev.get("programmatic_weight"), ev.get("llm_judge_weight")
        want = (0.15, 0.85) if task_type == "literature_synthesis" else (0.30, 0.70)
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
    return path.is_dir() and any(path.iterdir())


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
    # literature_synthesis ships no check_programmatic.py — its structural grader is the
    # only programmatic-side check, worth an all-or-nothing 0.15. So it is not required,
    # and shipping one is a FAIL (see below).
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
                "literature_synthesis must not ship a check_programmatic.py; the 0.15 is "
                "structural-only. Remove tests/check_programmatic.py.",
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
    pngs = sorted(sol.glob("*.png")) + sorted(sol.glob("figures/*.png")) if sol.is_dir() else []
    if spec.png_min > 0 and len(pngs) < spec.png_min:
        report.fail(
            "files",
            f"solution figures (*.png or figures/*.png): found {len(pngs)}, "
            f"{task_type} requires at least {spec.png_min}; add the missing golden figure(s)",
        )
    elif spec.png_max is not None and len(pngs) > spec.png_max:
        report.warn(
            "files",
            f"solution figures: found {len(pngs)}, {task_type} figure budget is at most {spec.png_max}",
        )
    elif spec.png_min > 0:
        report.passed("files", f"solution figures: found {len(pngs)} figure(s)")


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
    skip = {"__pycache__", ".git", "eval"}
    out: list[Path] = []
    for p in sorted(task_dir.rglob("*")):
        if not p.is_file() or skip & set(p.parts):
            continue
        if skip_environment_data and p.relative_to(task_dir).parts[:2] == ("environment", "data"):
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


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def check_json_parses(task_dir: Path, report: Report) -> dict[Path, Any]:
    parsed: dict[Path, Any] = {}
    for path in iter_task_files(task_dir, skip_environment_data=True):
        if path.suffix != ".json":
            continue
        rel = path.relative_to(task_dir)
        try:
            parsed[path] = load_json(path)
            report.passed("json", f"{rel} parses")
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            report.fail("json", f"{rel} does not parse: {exc}; fix the JSON syntax")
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
                    "criterion that prohibits a failure mode (e.g. 'Must not include fabricated "
                    "citations'), or ignore this if one exists in phrasing the detector misses; "
                    "see reference/rubric-writing.md")
    if todo_items:
        report.fail("rubric", "tests/rubric.json still has TODO: markers in criteria: "
                    + ", ".join(todo_items[:10]) + "; fill them in; see reference/rubric-writing.md")
    else:
        report.passed("rubric", "no TODO: markers in criteria")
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


def _dockerfile_copies(text: str) -> list[tuple[list[str], str]]:
    """[(sources, dest)] from COPY/ADD lines, ported from qceval context.dockerfile_copies
    (glob-aware CI twin) and generalized to keep every source operand.

    `COPY --from=<stage>` lines are skipped: they reference an earlier build stage, not
    the build context, so resolving their sources under environment/ is meaningless.
    Both the shell and JSON-array forms parse."""
    out: list[tuple[list[str], str]] = []
    for line in text.splitlines():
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
            out.append((items[:-1], items[-1]))
    return out


def _copy_source_matches(root: Path, src: str) -> list[Path]:
    """Build-context paths a COPY source operand resolves to. Docker COPY sources may
    be Go filepath.Match globs (COPY data/*.csv ...), so resolve with glob first."""
    rel = src.lstrip("./").rstrip("/")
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

    copies = _dockerfile_copies(text)
    copy_srcs = [s for srcs, _dest in copies for s in srcs]
    copies_all = any(s in (".", "./") for s in copy_srcs)
    concrete = [s for s in copy_srcs
                if s not in (".", "./") and not s.startswith(("http://", "https://", "$"))]

    # Direction A: every COPY source must resolve in the build context (environment/),
    # glob-aware — `COPY data/*.csv /x` is Docker-legal and resolves via glob, and
    # --from= sources never reach here (skipped at parse time: not context paths).
    forward_ok = True
    for src in concrete:
        if _copy_source_matches(env, src):
            continue
        forward_ok = False
        rel = src.lstrip("./").rstrip("/")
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
            if entry.name in DOCKER_BUILD_FILES or entry.name in IGNORED_TOP_LEVEL:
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
# Local build/VCS junk plus VCS policy files that are not the author's concern.
# .gitattributes in particular is the FIX the line-endings check recommends
# (*.sh text eol=lf), so the layout check must not flag it as a stray entry.
IGNORED_TOP_LEVEL = {".DS_Store", ".git", ".gitignore", ".gitattributes",
                     "__pycache__", ".pytest_cache", ".ipynb_checkpoints"}


def check_top_level_layout(task_dir: Path, report: Report) -> None:
    """A task directory may contain only the standard entries. Anything else (a stray
    data/, notes, scratch files) is flagged so it is removed or relocated."""
    extras = [e for e in sorted(task_dir.iterdir())
              if e.name not in STD_TOP_LEVEL and e.name not in IGNORED_TOP_LEVEL]
    if not extras:
        report.passed("layout", "only standard top-level entries present")
        return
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
                if p.is_file() and "__pycache__" not in p.parts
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
    "d0388272b58adf6678156f89bd9ec3f163a69788e6f7ba440c146188b7130a29"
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
    "d9c64ba3178d671ff7fd20e548e513dba7cdb5fa0f2e340b033665e9087616b5"
)
EXPECTED_TESTSH_SHA256_DEFAULT = (
    "419b4f356d728e37bffc1ea30e987b15158eb84c77d8befb635ae3c7135f94dc"
)
EXPECTED_TESTSH_SHA256_LITSYNTH = (
    "eedfdbe95962e1d0637ebb66aa3044231ca7c70f29dc26c2ce9abb003ce9b09f"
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
            head = p.open("rb").read(4)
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
    for name in ("check_programmatic.py", "check_structural.py"):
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
    255-byte filesystem and archiver limits."""
    too_long = [str(p) for p in iter_task_files(task_dir) if len(str(p)) > 240]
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


def check_judge_config(task_dir: Path, parsed: dict[Path, Any], report: Report) -> None:
    """tests/judge_config.json shape: llm_judge.py indexes these fields directly, so a
    shape violation crashes the judge (and the 0.70-weight component silently scores 0).
    Shape only — the VALUES (paths, tags, prose) are the author's."""
    path = task_dir / "tests" / "judge_config.json"
    data = parsed.get(path)
    if data is None:
        return  # absence and parse failures are reported by the dedicated checks
    problems: list[str] = []
    if not isinstance(data, dict):
        problems.append("top level must be a JSON object")
    else:
        tc = data.get("task_context")
        if not (isinstance(tc, str) and tc.strip()):
            problems.append("task_context must be a non-empty string")
        td = data.get("text_deliverables")
        if not isinstance(td, list):
            problems.append("text_deliverables must be a list")
        else:
            for i, entry in enumerate(td):
                if not isinstance(entry, dict):
                    problems.append(f"text_deliverables[{i}] must be an object")
                    continue
                if not (isinstance(entry.get("tag"), str) and entry.get("tag")):
                    problems.append(f"text_deliverables[{i}] needs a non-empty 'tag' string")
                if not (isinstance(entry.get("path"), str) or isinstance(entry.get("code_dir"), str)):
                    problems.append(f"text_deliverables[{i}] needs a 'path' or 'code_dir' string")
        if "figure_files" in data and not isinstance(data["figure_files"], list):
            problems.append("figure_files must be a list when present")
    if problems:
        report.fail("judge_config", "tests/judge_config.json shape violation(s): "
                    + "; ".join(problems[:5]) + "; llm_judge.py indexes these fields directly "
                    "and crashes on the wrong shape")
    else:
        report.passed("judge_config", "tests/judge_config.json has the shape llm_judge.py expects")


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
            if not (task_dir / rel).is_file():
                problems.append(f"[reference_solution] declares {rel} but the file does not exist")
    data_dir = task_dir / "environment" / "data"
    files = (toml_data.get("input_data") or {}).get("files")
    if isinstance(files, list):
        basenames = ({p.name for p in data_dir.rglob("*") if p.is_file()}
                     if data_dir.is_dir() else set())
        for i, entry in enumerate(files):
            if not isinstance(entry, dict):
                continue  # shape is checked by check_task_toml_schema
            name = entry.get("name")
            if not (isinstance(name, str) and name):
                continue
            try:
                hits = list(data_dir.glob(name)) if data_dir.is_dir() else []
            except (ValueError, NotImplementedError):
                hits = []
            if hits or any(fnmatch.fnmatch(b, name) for b in basenames):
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
            check_task_toml_schema(toml_data, task_type, report, task_dir)
            check_task_id_consistency(task_dir, toml_data, report)
            check_schema_consistency(task_dir, toml_data, parsed, report)
            check_answer_reproducible(task_dir, toml_data, parsed, report)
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
        check_judge_config(task_dir, parsed, report)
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
