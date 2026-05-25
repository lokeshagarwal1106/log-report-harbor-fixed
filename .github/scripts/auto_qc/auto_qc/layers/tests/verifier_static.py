from __future__ import annotations

import ast
import re
from pathlib import Path

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer
from ...ast_utils import (
    parse_python,
    references_args_attribute,
    top_level_assignments,
    top_level_imports,
)

_REVERIFY_ALLOWLIST_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "reverify_imports.txt"
)

# Patterns that flag artificial score caps. Conservative: catches the
_SCORE_CAP_PATTERNS = (
    re.compile(r"min\s*\(\s*score\s*,\s*0?\.\d+\s*\)"),
    re.compile(r"min\s*\(\s*0?\.\d+\s*,\s*score\s*\)"),
    re.compile(r"score\s*\*=?\s*0?\.\d+"),
    re.compile(r"max_score\s*=\s*0?\.\d+"),
    re.compile(r"reward\s*\*=?\s*0?\.\d+"),
)

def _load_allowlist() -> set[str]:
    if not _REVERIFY_ALLOWLIST_PATH.is_file():
        return set()
    out: set[str] = set()
    for raw in _REVERIFY_ALLOWLIST_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out

class VerifierStatic(ProgrammaticLayer):
    layer_name = "verifier_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "check_uses_output_static",
        "no_score_caps",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        has_any_check = any(
            p.startswith("tests/check_") and p.endswith(".py")
            for p in inputs.tests_files
        )
        if not has_any_check:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="no tests/check_*.py present",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        check_files = {
            p: text for p, text in inputs.tests_files.items()
            if p.startswith("tests/check_") and p.endswith(".py")
        }
        return [
            self._uses_output(check_files),
            self._no_score_caps({**check_files, **{
                p: text for p, text in inputs.tests_files.items()
                if p == "tests/llm_judge.py"
            }}),
            self._no_module_load_argv(check_files),
            self._imports_in_allowlist({**check_files, **{
                p: text for p, text in inputs.tests_files.items()
                if p == "tests/llm_judge.py"
            }}),
        ]

    def _uses_output(self, files: dict[str, str]) -> CheckResult:
        problems: list[str] = []
        for path, text in files.items():
            uses_args_output = "args.output" in text
            has_hardcoded = "/home/agent/results" in text
            if has_hardcoded and not uses_args_output:
                problems.append(
                    f"{path}: hardcodes /home/agent/results without args.output"
                )
            if has_hardcoded and uses_args_output:
                # Both — could still be wrong; warn but don't fail.
                problems.append(
                    f"{path}: uses both args.output AND a literal /home/agent/results"
                )
        if problems:
            return CheckResult(
                name="check_uses_output_static",
                passed=False,
                detail=f"{len(problems)} check_*.py file(s) ignoring --output",
                expanded="\n".join(problems),
            )
        return CheckResult(
            name="check_uses_output_static",
            passed=True,
            detail=f"{len(files)} check file(s) honor --output",
        )

    def _no_score_caps(self, files: dict[str, str]) -> CheckResult:
        hits: list[str] = []
        for path, text in files.items():
            for i, line in enumerate(text.splitlines(), start=1):
                for pat in _SCORE_CAP_PATTERNS:
                    if pat.search(line):
                        hits.append(f"{path}:{i}: {line.strip()}")
                        break
        if hits:
            return CheckResult(
                name="no_score_caps",
                passed=False,
                detail=f"{len(hits)} likely score-cap line(s)",
                expanded="\n".join(hits[:15]),
            )
        return CheckResult(name="no_score_caps", passed=True)

    def _no_module_load_argv(self, files: dict[str, str]) -> CheckResult:
        problems: list[str] = []
        for path, text in files.items():
            parsed = parse_python(text)
            if parsed.tree is None:
                problems.append(f"{path}: parse error: {parsed.parse_error}")
                continue
            for assign in top_level_assignments(parsed.tree):
                if references_args_attribute(assign.value):
                    problems.append(f"{path}:{assign.lineno}: top-level uses args.*")
        if problems:
            return CheckResult(
                name="no_module_load_argv",
                passed=False,
                detail=f"{len(problems)} module-load argv reference(s)",
                expanded="\n".join(problems[:10]),
            )
        return CheckResult(name="no_module_load_argv", passed=True)

    def _imports_in_allowlist(self, files: dict[str, str]) -> CheckResult:
        allow = _load_allowlist()
        if not allow:
            return CheckResult(
                name="check_imports_in_reverify_venv",
                passed=True,
                detail="reverify allow-list empty (vacuous)",
            )
        bad: list[str] = []
        for path, text in files.items():
            parsed = parse_python(text)
            if parsed.tree is None:
                continue
            imports = top_level_imports(parsed.tree)
            for imp in imports:
                if imp not in allow:
                    bad.append(f"{path}: imports `{imp}` (not in reverify allow-list)")
        if bad:
            return CheckResult(
                name="check_imports_in_reverify_venv",
                passed=False,
                detail=f"{len(bad)} disallowed top-level import(s)",
                expanded="\n".join(bad[:10]),
            )
        return CheckResult(name="check_imports_in_reverify_venv", passed=True)
