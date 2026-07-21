from __future__ import annotations

import copy
import io
import importlib.util
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def _init_git(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)


def _compile_local_cache(source: Path) -> Path:
    cache = source.parent / "__pycache__" / (
        source.stem + ".cpython-311.pyc"
    )
    cache.parent.mkdir(exist_ok=True)
    py_compile.compile(str(source), cfile=str(cache), doraise=True)
    return cache


def _compile_pytest_local_cache(source: Path) -> Path:
    cache = source.parent / "__pycache__" / (
        source.stem + ".cpython-314-pytest-9.1.1.pyc"
    )
    cache.parent.mkdir(exist_ok=True)
    py_compile.compile(str(source), cfile=str(cache), doraise=True)
    return cache


def _load_validator():
    path = (
        ROOT
        / ".agents/skills/sci-agent-task-writer/scripts/validate_task.py"
    )
    spec = importlib.util.spec_from_file_location("task_validator_contract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class JsonParsingContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.task = Path(self._tmp.name)

    def _check(self, raw: str) -> tuple[object, dict[Path, object], Path]:
        path = self.task / "artifact.json"
        path.write_text(raw, encoding="utf-8")
        report = self.validator.Report()
        parsed = self.validator.check_json_parses(self.task, report)
        return report, parsed, path

    def test_nonstandard_json_constants_are_rejected(self) -> None:
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                report, parsed, path = self._check(f'{{"value": {constant}}}')
                self.assertTrue(report.has_fail)
                self.assertNotIn(path, parsed)
                self.assertIn("does not parse", report.results[-1]["message"])

    def test_json_nesting_limit_matches_runtime_preflight(self) -> None:
        limit = self.validator.MAX_JSON_NESTING
        self.assertEqual(limit, 256)
        valid = "[" * limit + "0" + "]" * limit
        report, parsed, path = self._check(valid)
        self.assertFalse(report.has_fail)
        self.assertIn(path, parsed)

        too_deep = "[" * (limit + 1) + "0" + "]" * (limit + 1)
        report, parsed, path = self._check(too_deep)
        self.assertTrue(report.has_fail)
        self.assertNotIn(path, parsed)
        self.assertIn("nesting limit exceeded", report.results[-1]["message"])

    def test_huge_json_integer_is_reported_instead_of_crashing(self) -> None:
        raw = '{"value": ' + "9" * 5000 + "}"
        report, parsed, path = self._check(raw)

        self.assertTrue(report.has_fail)
        self.assertNotIn(path, parsed)
        self.assertIn("does not parse", report.results[-1]["message"])


class TemplatePlaceholderVocabularyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def test_frozen_fallback_matches_tokens_harvested_from_templates(self) -> None:
        templates = (
            Path(self.validator.__file__).resolve().parent.parent / "templates"
        )
        self.assertTrue(templates.is_dir())
        self.assertEqual(
            self.validator._FALLBACK_PLACEHOLDER_TOKENS,
            self.validator.template_placeholder_tokens(),
        )


class SolveRunnerContractTests(unittest.TestCase):
    def test_no_argument_runner_passes_results_mount_to_solve_py(self) -> None:
        runner = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/solution/solve.sh"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            capture = root / "argv.txt"

            (fake_bin / "mkdir").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (fake_bin / "python3").write_text(
                '#!/bin/sh\nprintf "%s\\n" "$@" > "$SOLVE_ARGV_CAPTURE"\n',
                encoding="utf-8",
            )
            (fake_bin / "mkdir").chmod(0o755)
            (fake_bin / "python3").chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:{env['PATH']}"
            env["SOLVE_ARGV_CAPTURE"] = str(capture)
            subprocess.run(["bash", str(runner)], check=True, env=env)

            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                [
                    str(runner.parent / "solve.py"),
                    "/home/agent/results",
                ],
            )


class TestsDirectoryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def _task_with_tests(self, names: set[str]) -> Path:
        root = Path(self._tmp.name)
        tests = root / "tests"
        tests.mkdir()
        for name in names:
            (tests / name).write_text("", encoding="utf-8")
        return root

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_tests_directory_is_exactly_allowlisted(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertFalse(report.has_fail)

    def test_retired_structural_grader_is_rejected(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {
            "check_programmatic.py", "check_structural.py",
        }
        task = self._task_with_tests(names)
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertTrue(report.has_fail)
        self.assertIn("check_structural.py", report.results[-1]["message"])

    def test_literature_tests_directory_includes_programmatic_checker(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "literature_synthesis", report)
        self.assertFalse(report.has_fail)

    def test_ignored_test_names_require_their_declared_kind(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        (task / "tests/.DS_Store").mkdir()
        (task / "tests/.DS_Store/hidden.py").write_text("", encoding="utf-8")
        (task / "tests/__pycache__").mkdir()
        (task / "tests/__pycache__/helper.py").write_text("", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertTrue(report.has_fail)
        self.assertIn(".DS_Store", report.results[-1]["message"])
        self.assertIn("__pycache__", report.results[-1]["message"])

    def test_checker_larger_than_full_judge_context_is_rejected(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        (task / "tests/check_programmatic.py").write_bytes(
            b"x" * (self.validator.MAX_PROGRAMMATIC_CHECKER_BYTES + 1)
        )
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertTrue(report.has_fail)
        self.assertIn("full-review limit", report.results[-1]["message"])

    def test_checker_at_full_judge_context_limit_is_accepted(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        (task / "tests/check_programmatic.py").write_bytes(
            b"x" * self.validator.MAX_PROGRAMMATIC_CHECKER_BYTES
        )
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertFalse(report.has_fail)

    def test_generated_pycache_for_allowlisted_source_is_idempotent(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        checker = task / "tests/check_programmatic.py"
        checker.write_text("x = 1\n", encoding="utf-8")
        _init_git(task)
        _compile_local_cache(checker)
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertFalse(report.has_fail)

    def test_tracked_cache_is_not_ignored(self) -> None:
        names = set(self.validator.COMMON_TEST_FILES) | {"check_programmatic.py"}
        task = self._task_with_tests(names)
        checker = task / "tests/check_programmatic.py"
        checker.write_text("x = 1\n", encoding="utf-8")
        _init_git(task)
        _compile_local_cache(checker)
        subprocess.run(["git", "-C", str(task), "add", "-A"], check=True)
        report = self.validator.Report()
        self.validator.check_tests_allowlist(task, "code_generation", report)
        self.assertTrue(report.has_fail)
        self.assertIn("__pycache__", report.results[-1]["message"])


class RelativePathLengthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_checkout_prefix_does_not_count_toward_limit(self) -> None:
        root = Path(self._tmp.name)
        for i in range(4):
            root = root / (f"runner-prefix-{i}-" + "x" * 45)
        repo = root / "repo"
        repo.mkdir(parents=True)
        (repo / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        task = repo / "tasks/task"
        task.mkdir(parents=True)
        (task / "short.txt").write_text("ok", encoding="utf-8")
        self.assertGreater(len(str(task / "short.txt")), 240)
        self.assertLess(len(str((task / "short.txt").relative_to(repo))), 240)

        report = self.validator.Report()
        self.validator.check_path_lengths(task, report)
        self.assertFalse(report.has_fail)

    def test_repo_relative_path_over_limit_is_rejected(self) -> None:
        repo = Path(self._tmp.name) / "repo"
        repo.mkdir()
        (repo / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        task = repo / "tasks/task-with-a-material-prefix"
        long_dir = task
        for i in range(4):
            long_dir = long_dir / (f"artifact-{i}-" + "x" * 55)
        long_dir.mkdir(parents=True)
        (long_dir / "result.json").write_text("{}", encoding="utf-8")
        self.assertGreater(len(str((long_dir / "result.json").relative_to(repo))), 240)

        report = self.validator.Report()
        self.validator.check_path_lengths(task, report)
        self.assertTrue(report.has_fail)
        self.assertNotIn(str(task), report.results[-1]["message"])

    def test_nested_eval_directory_remains_in_authored_file_scans(self) -> None:
        task = Path(self._tmp.name) / "task"
        nested = task / "solution/code/eval/model.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("x = 1\n", encoding="utf-8")
        generated = task / "eval/model/meta.json"
        generated.parent.mkdir(parents=True)
        generated.write_text("{}", encoding="utf-8")

        files = self.validator.iter_task_files(task)
        self.assertIn(nested, files)
        self.assertNotIn(generated, files)


class ManagedDirectoryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.task = Path(self._tmp.name)
        (self.task / "environment/data").mkdir(parents=True)
        (self.task / "environment/Dockerfile").write_text("FROM python:3.11\n")
        (self.task / "solution/code").mkdir(parents=True)
        (self.task / "solution/figures").mkdir()
        (self.task / "solution/tests").mkdir()
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        self.toml = {
            "input_data": {"files": [{"name": "P*.pdf"}]},
            "expected_output": {"schema": {
                "code_files": ["code/model.py"],
                "figures": ["plot.png"],
                "artifact_files": ["table.csv"],
            }},
        }
        (self.task / "environment/data/P01.pdf").write_bytes(b"%PDF")
        (self.task / "solution/code/model.py").write_text("", encoding="utf-8")
        (self.task / "solution/figures/plot.png").write_bytes(b"png")
        (self.task / "solution/tests/test_model.py").write_text("", encoding="utf-8")
        (self.task / "solution/table.csv").write_text("x\n", encoding="utf-8")

    def _report(self):
        report = self.validator.Report()
        self.validator.check_managed_directory_layout(
            self.task, "code_generation", self.toml, report
        )
        return report

    def test_declared_nested_layout_is_accepted(self) -> None:
        self.assertFalse(self._report().has_fail)

    def test_undeclared_data_file_is_rejected(self) -> None:
        (self.task / "environment/data/notes.txt").write_text("stray", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("environment/data/notes.txt", report.results[-1]["message"])

    def test_dotfile_input_declaration_keeps_its_leading_dot(self) -> None:
        (self.task / "environment/data/.bidsignore").write_text(
            "*.json\n", encoding="utf-8"
        )
        self.toml["input_data"]["files"].append({"name": ".bidsignore"})
        self.assertFalse(self._report().has_fail)

        declared = self.validator.Report()
        self.validator.check_declared_files_exist(self.task, self.toml, declared)
        self.assertFalse(declared.has_fail)

    def test_directory_glob_declaration_owns_matched_descendants(self) -> None:
        nested = self.task / "environment/data/subjects/S01/data.csv"
        nested.parent.mkdir(parents=True)
        nested.write_text("x\n1\n", encoding="utf-8")
        self.toml["input_data"]["files"].append({"name": "subjects/*/"})
        self.assertFalse(self._report().has_fail)

        declared = self.validator.Report()
        self.validator.check_declared_files_exist(self.task, self.toml, declared)
        self.assertFalse(declared.has_fail)

    def test_root_basename_declaration_does_not_own_nested_duplicate(self) -> None:
        nested = self.task / "environment/data/archive/P02.pdf"
        nested.parent.mkdir()
        nested.write_bytes(b"%PDF")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("environment/data/archive/P02.pdf", report.results[-1]["message"])

        (self.task / "environment/data/P01.pdf").unlink()
        declared = self.validator.Report()
        self.validator.check_declared_files_exist(self.task, self.toml, declared)
        self.assertTrue(declared.has_fail)
        self.assertIn("matches nothing", declared.results[-1]["message"])

    def test_placeholder_named_directories_do_not_hide_authored_files(self) -> None:
        hidden_data = self.task / "environment/data/.gitkeep/answer.csv"
        hidden_data.parent.mkdir()
        hidden_data.write_text("x\n1\n", encoding="utf-8")
        hidden_code = self.task / "solution/code/.keep/legacy.py"
        hidden_code.parent.mkdir()
        hidden_code.write_text("x = 1\n", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("environment/data/.gitkeep/answer.csv", message)
        self.assertIn("solution/code/.keep/legacy.py", message)

    def test_placeholder_only_nested_branches_are_rejected(self) -> None:
        branches = (
            "environment/data/undeclared_empty",
            "solution/code/undeclared_empty",
            "solution/figures/undeclared_empty",
            "solution/tests/undeclared_empty",
        )
        for branch in branches:
            directory = self.task / branch
            directory.mkdir()
            (directory / ".gitkeep").write_text("", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        for branch in branches:
            self.assertIn(branch, message)

    def test_cache_directories_cannot_hide_authored_content(self) -> None:
        hidden = (
            ("environment/data/__pycache__", "secret.csv", "x\n1\n"),
            ("solution/code/__pycache__", "legacy.py", "x = 1\n"),
            ("solution/figures/.pytest_cache", "legacy.png", "png"),
            ("solution/tests/.ipynb_checkpoints", "legacy.py", "x = 1\n"),
        )
        for branch, name, content in hidden:
            directory = self.task / branch
            directory.mkdir()
            (directory / name).write_text(content, encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        for branch, _, _ in hidden:
            self.assertIn(branch, message)

    def test_nonempty_placeholder_named_files_are_authored_content(self) -> None:
        (self.task / "environment/data/.gitkeep").write_text(
            "hidden data", encoding="utf-8"
        )
        (self.task / "solution/code/.keep").write_text(
            "hidden code", encoding="utf-8"
        )
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("environment/data/.gitkeep", message)
        self.assertIn("solution/code/.keep", message)

    def test_generated_code_pycache_does_not_break_repeat_validation(self) -> None:
        _init_git(self.task)
        _compile_local_cache(self.task / "solution/code/model.py")
        self.assertFalse(self._report().has_fail)

    def test_generated_pytest_cache_does_not_become_a_required_deliverable(self) -> None:
        _init_git(self.task)
        _compile_pytest_local_cache(self.task / "solution/tests/test_model.py")
        report = self._report()
        self.assertFalse(report.has_fail, report.results)

    def test_tracked_code_pycache_cannot_hide_under_broad_schema(self) -> None:
        self.toml["expected_output"]["schema"]["code_files"] = ["code/"]
        _init_git(self.task)
        _compile_local_cache(self.task / "solution/code/model.py")
        subprocess.run(["git", "-C", str(self.task), "add", "-A"], check=True)
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("authored cache/checkpoint content", report.results[-1]["message"])

    def test_undeclared_golden_code_and_figure_are_rejected(self) -> None:
        (self.task / "solution/code/legacy.py").write_text("", encoding="utf-8")
        (self.task / "solution/figures/legacy.png").write_bytes(b"png")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/code/legacy.py", report.results[-1]["message"])
        self.assertIn("solution/figures/legacy.png", report.results[-1]["message"])

    def test_unknown_environment_entry_is_rejected(self) -> None:
        (self.task / "environment/notes.md").write_text("stray", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("environment/notes.md", report.results[-1]["message"])

    def test_declared_code_tree_covers_nested_project(self) -> None:
        nested = self.task / "solution/code/package/submodule.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("", encoding="utf-8")
        self.toml["expected_output"]["schema"]["code_files"] = ["code/"]
        self.assertFalse(self._report().has_fail)

    def test_declared_code_directory_glob_covers_matched_descendants(self) -> None:
        (self.task / "solution/code/model.py").unlink()
        nested = self.task / "solution/code/packages/pkg_a/model.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("x = 1\n", encoding="utf-8")
        self.toml["expected_output"]["schema"]["code_files"] = [
            "code/packages/*/"
        ]
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/packages/*/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        self.assertFalse(self._report().has_fail)

    def test_recursive_code_glob_covers_root_and_nested_files(self) -> None:
        nested = self.task / "solution/code/package/submodule.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("", encoding="utf-8")
        self.toml["expected_output"]["schema"]["code_files"] = ["code/**/*.py"]
        self.assertFalse(self._report().has_fail)

    def test_cuda_source_is_valid_when_declared_under_code(self) -> None:
        (self.task / "solution/code/model.py").unlink()
        (self.task / "solution/code/kernel.cu").write_text(
            "extern \"C\" __global__ void kernel() {}\n", encoding="utf-8"
        )
        self.toml["expected_output"]["schema"]["code_files"] = ["code/kernel.cu"]
        instruction = self.task / "instruction.md"
        instruction.write_text(
            instruction.read_text(encoding="utf-8").replace(
                "`/home/agent/results/code/`",
                "`/home/agent/results/code/kernel.cu`",
            ),
            encoding="utf-8",
        )
        self.assertFalse(self._report().has_fail)

    def test_code_tree_requires_real_source_not_only_other_payloads(self) -> None:
        model = self.task / "solution/code/model.py"
        cases = {
            "compiled": ("only.so", b"\x7fELF"),
            "report": ("only.md", b"report prose"),
            "image": ("only.png", b"png"),
            "data": ("only.csv", b"x\n1\n"),
        }
        for label, (name, payload) in cases.items():
            with self.subTest(label=label):
                if model.exists():
                    model.unlink()
                for existing in (self.task / "solution/code").iterdir():
                    existing.unlink()
                candidate = self.task / "solution/code" / name
                candidate.write_bytes(payload)
                self.toml["expected_output"]["schema"]["code_files"] = [f"code/{name}"]
                report = self._report()
                self.assertTrue(report.has_fail)
                self.assertIn(
                    "must contain at least one recognized readable source/script/notebook",
                    report.results[-1]["message"],
                )

    def test_compiled_payload_is_rejected_even_alongside_real_source(self) -> None:
        compiled = self.task / "solution/code/kernel.so"
        compiled.write_bytes(b"\x7fELF")
        self.toml["expected_output"]["schema"]["code_files"] = ["code/"]
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("compiled/binary content", report.results[-1]["message"])

    def test_type_specific_output_directories_are_allowed(self) -> None:
        (self.task / "solution/tests/test_model.py").unlink()
        (self.task / "solution/tests").rmdir()
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/intermediate/`\n",
            encoding="utf-8",
        )
        (self.task / "solution/intermediate").mkdir()
        (self.task / "solution/intermediate/handoff.json").write_text("{}", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_managed_directory_layout(
            self.task, "tool_orchestration", self.toml, report
        )
        self.assertFalse(report.has_fail)

        (self.task / "solution/intermediate/handoff.json").unlink()
        (self.task / "solution/intermediate").rmdir()
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/validation/`\n",
            encoding="utf-8",
        )
        (self.task / "solution/validation").mkdir()
        (self.task / "solution/validation/fixed.log").write_text("ok", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_managed_directory_layout(
            self.task, "error_diagnosis", self.toml, report
        )
        self.assertFalse(report.has_fail)

    def test_non_python_self_test_is_rejected(self) -> None:
        (self.task / "solution/tests/run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/tests/run.sh", report.results[-1]["message"])

    def test_verifier_contract_filenames_must_be_regular_files(self) -> None:
        tests_dir = self.task / "tests"
        tests_dir.mkdir()
        (tests_dir / "rubric.json").mkdir()
        report = self.validator.Report()
        self.validator.check_tests_allowlist(self.task, "literature_synthesis", report)
        self.assertTrue(report.has_fail)
        self.assertIn(
            "contract filenames that are not regular files: rubric.json",
            report.results[-1]["message"],
        )

    def test_stale_self_tests_are_rejected_for_non_code_task(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n",
            encoding="utf-8",
        )
        report = self.validator.Report()
        self.validator.check_managed_directory_layout(
            self.task, "literature_synthesis", self.toml, report
        )
        self.assertTrue(report.has_fail)
        self.assertIn("solution/tests", report.results[-1]["message"])

    def test_non_code_task_cannot_opt_into_self_tests(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        report = self.validator.Report()
        self.validator.check_managed_directory_layout(
            self.task, "error_diagnosis", self.toml, report
        )
        self.assertTrue(report.has_fail)
        self.assertIn(
            "tests/, but that output directory is not part of the error_diagnosis contract",
            report.results[-1]["message"],
        )

    def test_fixed_layout_names_must_have_the_expected_kind(self) -> None:
        (self.task / "solution/figures/plot.png").unlink()
        (self.task / "solution/figures").rmdir()
        (self.task / "solution/figures").write_text("not a directory", encoding="utf-8")
        (self.task / "environment/data/P01.pdf").unlink()
        (self.task / "environment/data").rmdir()
        (self.task / "environment/data").write_text("not a directory", encoding="utf-8")
        (self.task / "environment/.dockerignore").mkdir()
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("solution/figures must be a regular directory", message)
        self.assertIn("environment/data must be a regular directory", message)
        self.assertIn(".dockerignore is forbidden", message)

    def test_figure_schema_does_not_flatten_nested_paths(self) -> None:
        self.toml["expected_output"]["schema"]["figures"] = ["nested/plot.png"]
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn(
            "must be a single PNG filename relative to solution/figures/",
            report.results[-1]["message"],
        )

    def test_nested_symlink_cannot_satisfy_a_managed_declaration(self) -> None:
        outside = self.task.parent / "outside.py"
        outside.write_text("print('outside')\n", encoding="utf-8")
        link = self.task / "solution/code/model.py"
        link.unlink()
        link.symlink_to(outside)
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn(
            "solution/code/model.py is a symlink",
            report.results[-1]["message"],
        )

    def test_missing_declared_top_level_artifact_is_rejected(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/missing.csv`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        self.toml["expected_output"]["schema"]["artifact_files"].append("missing.csv")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/missing.csv is missing", report.results[-1]["message"])

    def test_numbered_deliverable_path_is_recognized(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n1. `/home/agent/results/table.csv`\n"
            "1. `/home/agent/results/report.md`\n"
            "1. `/home/agent/results/answer.json`\n"
            "1. `/home/agent/results/code/`\n"
            "1. `/home/agent/results/figures/plot.png`\n"
            "2) `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        self.assertFalse(self._report().has_fail)

    def test_prefixed_line_and_multiple_paths_are_recognized(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n"
            "- Save `/home/agent/results/report.md` and `/home/agent/results/answer.json`.\n"
            "- Save `/home/agent/results/table.csv`.\n"
            "- Save `/home/agent/results/code/` and `/home/agent/results/figures/plot.png`.\n"
            "- Run `pytest`; save `/home/agent/results/tests/*.py`.\n",
            encoding="utf-8",
        )
        self.assertFalse(self._report().has_fail)

    def test_exact_scientific_artifact_extension_is_allowed(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/spectrum.fits`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        (self.task / "solution/spectrum.fits").write_bytes(b"SIMPLE")
        self.toml["expected_output"]["schema"]["artifact_files"].append("spectrum.fits")
        self.assertFalse(self._report().has_fail)

    def test_exact_nwb_scientific_artifact_extension_is_allowed(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/recording.nwb`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        (self.task / "solution/recording.nwb").write_bytes(b"NWB")
        self.toml["expected_output"]["schema"]["artifact_files"].append(
            "recording.nwb"
        )
        self.assertFalse(self._report().has_fail)

    def test_top_level_documents_compiled_images_source_and_unknown_suffixes_fail(self) -> None:
        instruction_path = self.task / "instruction.md"
        base_instruction = instruction_path.read_text(encoding="utf-8")
        cases = {
            "paper.pdf": "source/image/document/compiled content",
            "cache.pyc": "source/image/document/compiled content",
            "figure.eps": "source/image/document/compiled content",
            "kernel.cu": "source/image/document/compiled content",
            "payload.unknown": "not a recognized generated scientific/data format",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                candidate = self.task / "solution" / name
                candidate.write_bytes(b"payload")
                instruction_path.write_text(
                    base_instruction + f"- `/home/agent/results/{name}`\n",
                    encoding="utf-8",
                )
                self.toml["expected_output"]["schema"]["artifact_files"] = [
                    "table.csv", name,
                ]
                report = self._report()
                self.assertTrue(report.has_fail)
                self.assertIn(expected, report.results[-1]["message"])
                candidate.unlink()
        instruction_path.write_text(base_instruction, encoding="utf-8")
        self.toml["expected_output"]["schema"]["artifact_files"] = ["table.csv"]

    def test_declared_self_tests_must_exist_and_match(self) -> None:
        (self.task / "solution/tests/test_model.py").unlink()
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/tests/ has no substantive files", report.results[-1]["message"])

    def test_undeclared_nested_self_test_is_rejected(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/tests/test_model.py`\n",
            encoding="utf-8",
        )
        (self.task / "solution/tests/old.py").write_text("", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/tests/old.py is not declared", report.results[-1]["message"])

    def test_task_toml_code_and_figures_must_appear_in_deliverables(self) -> None:
        (self.task / "solution/code/secret.py").write_text("", encoding="utf-8")
        (self.task / "solution/figures/secret.png").write_bytes(b"png")
        self.toml["expected_output"]["schema"]["code_files"] = [
            "code/model.py", "code/secret.py",
        ]
        self.toml["expected_output"]["schema"]["figures"] = ["plot.png", "secret.png"]
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/table.csv`\n"
            "- `/home/agent/results/code/model.py`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n",
            encoding="utf-8",
        )
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("solution/code/secret.py", message)
        self.assertIn("solution/figures/secret.png", message)

    def test_schema_declarations_cannot_escape_managed_roots(self) -> None:
        self.toml["expected_output"]["schema"].update({
            "code_files": ["../outside.py"],
            "figures": ["/tmp/outside.png"],
            "artifact_files": ["../outside.csv"],
        })
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("unsafe path/glob '../outside.py'", message)
        self.assertIn("unsafe path '/tmp/outside.png'", message)
        self.assertIn("unsafe path '../outside.csv'", message)

    def test_background_filename_mention_does_not_extend_solution_layout(self) -> None:
        (self.task / "instruction.md").write_text(
            "Use the supplied system_spec.md as context.\n\n## Deliverables\n"
            "- `/home/agent/results/report.md`\n",
            encoding="utf-8",
        )
        (self.task / "solution/system_spec.md").write_text("stale input", encoding="utf-8")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("solution/system_spec.md", report.results[-1]["message"])

    def test_only_allowlisted_top_level_data_types_are_accepted(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n"
            "- `/home/agent/results/legacy.py`\n"
            "- `/home/agent/results/legacy.f90`\n"
            "- `/home/agent/results/legacy.png`\n"
            "- `/home/agent/results/table.csv`\n",
            encoding="utf-8",
        )
        (self.task / "solution/legacy.py").write_text("", encoding="utf-8")
        (self.task / "solution/legacy.f90").write_text("", encoding="utf-8")
        (self.task / "solution/legacy.png").write_bytes(b"png")
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("solution/legacy.py", message)
        self.assertIn("solution/legacy.f90", message)
        self.assertIn("solution/legacy.png", message)
        self.assertNotIn("solution/table.csv", message)

    def test_known_source_language_cannot_be_allowlisted_as_top_level_data(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n"
            "- `/home/agent/results/model.stan`\n",
            encoding="utf-8",
        )
        (self.task / "solution/model.stan").write_text("parameters {}\n", encoding="utf-8")
        self.toml["expected_output"]["schema"]["artifact_files"].append("model.stan")
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn(
            "model.stan' is source/image/document/compiled content",
            report.results[-1]["message"],
        )

    def test_missing_routed_top_level_deliverable_is_rejected(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n"
            "- `/home/agent/results/legacy.f90`\n"
            "- `/home/agent/results/plot.png`\n",
            encoding="utf-8",
        )
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("routed top-level artifact legacy.f90", message)
        self.assertIn("routed top-level artifact plot.png", message)

    def test_prose_source_file_cannot_be_allowlisted_as_top_level_data(self) -> None:
        appendix = self.task / "solution/appendix.md"
        appendix.write_text("prose", encoding="utf-8")
        self.toml["expected_output"]["schema"]["artifact_files"].append("appendix.md")
        instruction = self.task / "instruction.md"
        instruction.write_text(
            instruction.read_text(encoding="utf-8")
            + "- `/home/agent/results/appendix.md`\n",
            encoding="utf-8",
        )
        report = self._report()
        self.assertTrue(report.has_fail)
        self.assertIn("source/image/document/compiled content", report.results[-1]["message"])

    def test_internal_or_type_inapplicable_top_level_deliverables_are_rejected(self) -> None:
        (self.task / "instruction.md").write_text(
            "## Deliverables\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/figures/plot.png`\n"
            "- `/home/agent/results/tests/*.py`\n"
            "- `/home/agent/results/design.md`\n"
            "- `/home/agent/results/solve.py`\n"
            "- `/home/agent/results/solve.sh`\n",
            encoding="utf-8",
        )
        report = self._report()
        self.assertTrue(report.has_fail)
        message = report.results[-1]["message"]
        self.assertIn("design.md", message)
        self.assertIn("golden-generation internals", message)


class RequiredContentContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_ignored_noise_does_not_make_required_directory_nonempty(self) -> None:
        data = Path(self._tmp.name) / "data"
        data.mkdir()
        (data / ".gitkeep").write_text("", encoding="utf-8")
        (data / ".keep").write_text("", encoding="utf-8")
        _init_git(Path(self._tmp.name))
        # Finder noise is created after the tracked task skeleton, so Git proves it
        # is local/untracked rather than committed repository content.
        (data / ".DS_Store").write_text("noise", encoding="utf-8")
        self.assertFalse(self.validator.is_nonempty_dir(data))

    def test_nested_substantive_file_makes_directory_nonempty(self) -> None:
        data = Path(self._tmp.name) / "data/nested"
        data.mkdir(parents=True)
        (data / "input.csv").write_text("x\n1\n", encoding="utf-8")
        self.assertTrue(self.validator.is_nonempty_dir(data.parent))

    def test_noise_does_not_satisfy_input_data_declaration(self) -> None:
        task = Path(self._tmp.name)
        data = task / "environment/data"
        data.mkdir(parents=True)
        (data / ".gitkeep").write_text("", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_declared_files_exist(
            task,
            {"input_data": {"files": [{"name": "*"}]}},
            report,
        )
        self.assertTrue(report.has_fail)
        self.assertIn("matches nothing", report.results[-1]["message"])

    def test_root_level_png_does_not_satisfy_figure_minimum(self) -> None:
        task = Path(self._tmp.name)
        (task / "solution").mkdir()
        (task / "solution/root.png").write_bytes(b"png")
        spec = self.validator.TypeSpec(
            data_dir="optional", programmatic_weight=0.50, llm_judge_weight=0.50,
            png_min=1,
        )
        report = self.validator.Report()
        self.validator.check_required_files(task, spec, "hypothesis_validation", report)
        figure_results = [r for r in report.results if "solution figures" in r["message"]]
        self.assertEqual(1, len(figure_results))
        self.assertEqual("FAIL", figure_results[0]["status"])

    def test_task_specific_figure_ranges(self) -> None:
        def figure_status(task_type: str, count: int) -> list[str]:
            task = Path(self._tmp.name) / f"{task_type}_{count}"
            figures = task / "solution/figures"
            figures.mkdir(parents=True)
            for i in range(count):
                (figures / f"evidence_{i}.png").write_bytes(b"png")
            report = self.validator.Report()
            self.validator.check_required_files(
                task, self.validator.TYPE_SPECS[task_type], task_type, report
            )
            return [
                result["status"] for result in report.results
                if "solution figures" in result["message"]
            ]

        cases = (
            ("code_generation", 4, []),
            ("error_diagnosis", 4, []),
            ("end_to_end", 3, ["WARN"]),
            ("hypothesis_validation", 0, ["FAIL"]),
            ("hypothesis_validation", 3, ["PASS"]),
            ("hypothesis_validation", 4, ["WARN"]),
            ("literature_synthesis", 0, ["FAIL"]),
            ("literature_synthesis", 4, ["WARN"]),
            ("result_interpretation", 4, ["WARN"]),
            ("tool_orchestration", 4, ["WARN"]),
        )
        for task_type, count, expected in cases:
            with self.subTest(task_type=task_type, count=count):
                self.assertEqual(expected, figure_status(task_type, count))

    def test_schema_lists_require_nonempty_string_entries_and_core_shape(self) -> None:
        report = self.validator.Report()
        toml_data = {
            "expected_output": {"schema": {
                "answer_json_keys": [1],
                "code_files": ["code/main.py"],
                "figures": [],
                "artifact_files": [],
            }},
            "eval_config": {
                "programmatic_weight": 0.70,
                "llm_judge_weight": 0.30,
                "rubric_file": "tests/rubric.json",
            },
            "reference_solution": {
                "script": "solution/solve.py",
                "golden_answer_json": "solution/answer.json",
            },
            "verifier": {"env": {
                "ANTHROPIC_API_KEY": "${ANTHROPIC_API_KEY}",
                "SCICODE_TASK_TYPE": "code_generation",
            }},
        }
        self.validator.check_task_toml_schema(toml_data, "code_generation", report)
        messages = "\n".join(result["message"] for result in report.results)
        self.assertIn("answer_json_keys entries must be non-empty strings", messages)

    def test_fixed_scoring_split_by_task_type(self) -> None:
        expected = {
            "code_generation": (0.70, 0.30),
            "error_diagnosis": (0.65, 0.35),
            "tool_orchestration": (0.55, 0.45),
            "end_to_end": (0.50, 0.50),
            "hypothesis_validation": (0.50, 0.50),
            "result_interpretation": (0.45, 0.55),
            "literature_synthesis": (0.20, 0.80),
        }
        actual = {
            task_type: (spec.programmatic_weight, spec.llm_judge_weight)
            for task_type, spec in self.validator.TYPE_SPECS.items()
        }
        self.assertEqual(expected, actual)
        test_sh = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        ).read_text(encoding="utf-8")
        for task_type, (programmatic, judge) in expected.items():
            with self.subTest(template_task_type=task_type):
                self.assertIn(
                    f"'{task_type}': ({programmatic:.2f}, {judge:.2f})", test_sh
                )
        self.assertIn("'end_to_end_analysis': (0.50, 0.50)", test_sh)
        self.assertFalse(
            (
                ROOT
                / ".agents/skills/sci-agent-task-writer/templates/"
                "literature-synthesis/tests/test.sh"
            ).exists()
        )

    def test_answer_json_is_universally_required(self) -> None:
        self.assertIn("solution/answer.json", self.validator.ALWAYS_REQUIRED)

    def test_standard_top_level_names_must_have_the_expected_kind(self) -> None:
        task = Path(self._tmp.name)
        (task / "instruction.md").mkdir()
        (task / "eval").write_text("not a directory", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_top_level_layout(task, report)
        self.assertTrue(report.has_fail)
        messages = "\n".join(result["message"] for result in report.results)
        self.assertIn("instruction.md must be a regular top-level file", messages)
        self.assertIn("eval must be a regular top-level directory", messages)

    def test_ignored_top_level_names_require_their_declared_kind(self) -> None:
        task = Path(self._tmp.name)
        (task / ".gitignore").mkdir()
        (task / ".gitignore/hidden.py").write_text("", encoding="utf-8")
        (task / "__pycache__").write_text("not a cache dir", encoding="utf-8")
        (task / ".pytest_cache").mkdir()
        (task / ".pytest_cache/hidden.py").write_text("", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_top_level_layout(task, report)
        self.assertTrue(report.has_fail)
        messages = "\n".join(result["message"] for result in report.results)
        self.assertIn(".gitignore must be a regular top-level file", messages)
        self.assertIn("__pycache__ is a non-standard top-level file", messages)
        self.assertIn(".pytest_cache is a non-standard top-level directory", messages)

    def test_reference_and_input_declarations_cannot_escape_task(self) -> None:
        task = Path(self._tmp.name) / "task"
        (task / "environment/data").mkdir(parents=True)
        outside = task.parent / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_declared_files_exist(
            task,
            {
                "reference_solution": {"script": "/etc/hosts"},
                "input_data": {"files": [{"name": "../outside.txt"}]},
            },
            report,
        )
        self.assertTrue(report.has_fail)
        messages = "\n".join(result["message"] for result in report.results)
        self.assertIn("must be task-relative", messages)
        self.assertIn("must stay under environment/data", messages)


class DockerCopyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.task = Path(self._tmp.name) / "task"
        self.env = self.task / "environment"
        self.env.mkdir(parents=True)

    def test_common_template_includes_cross_agent_pdf_readers(self) -> None:
        dockerfile = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/environment/Dockerfile"
        ).read_text(encoding="utf-8")
        for required in ("poppler-utils", "pypdf", "pdfplumber"):
            self.assertIn(required, dockerfile)

    def test_dotfile_copy_source_keeps_its_leading_dot(self) -> None:
        dotfile = self.env / ".env"
        dotfile.write_text("X=1\n", encoding="utf-8")
        self.assertEqual(
            [dotfile], self.validator._copy_source_matches(self.env, ".env")
        )
        self.assertEqual(
            [dotfile], self.validator._copy_source_matches(self.env, "./.env")
        )

    def test_copy_source_traversal_is_rejected(self) -> None:
        (self.task / "secret.txt").write_text("secret", encoding="utf-8")
        (self.env / "Dockerfile").write_text(
            "FROM python:3.11\nCOPY ../secret.txt /tmp/secret.txt\n",
            encoding="utf-8",
        )
        self.assertEqual(
            [], self.validator._copy_source_matches(self.env, "../secret.txt")
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        self.assertIn("must stay inside", "\n".join(
            result["message"] for result in report.results
        ))

    def test_nonempty_data_must_land_at_exact_harbor_runtime_path(self) -> None:
        data = self.env / "data"
        data.mkdir()
        (data / "input.csv").write_text("x\n1\n", encoding="utf-8")
        dockerfile = self.env / "Dockerfile"
        dockerfile.write_text(
            "FROM python:3.11\nRUN pip install anthropic\n"
            "COPY data/ /tmp/wrong-data/\n", encoding="utf-8"
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        self.assertIn("COPY data/ /home/agent/data/", "\n".join(
            result["message"] for result in report.results
        ))

        dockerfile.write_text(
            "FROM python:3.11\nRUN pip install anthropic\n"
            "COPY data /home/agent/data\n", encoding="utf-8"
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        self.assertIn("COPY data/ /home/agent/data/", "\n".join(
            result["message"] for result in report.results
        ))

        dockerfile.write_text(
            "FROM python:3.11\nRUN pip install anthropic\n"
            "COPY data/ /home/agent/data/\n", encoding="utf-8"
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertFalse(report.has_fail)

    def test_data_copy_flags_add_and_dot_prefix_cannot_spoof_canonical_copy(self) -> None:
        data = self.env / "data"
        data.mkdir()
        (data / "input.csv").write_text("x\n1\n", encoding="utf-8")
        bodies = (
            "COPY --exclude=* data/ /home/agent/data/",
            "COPY --chmod=000 data/ /home/agent/data/",
            "ADD data/ /home/agent/data/",
            "COPY ./data/ /home/agent/data/",
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\nRUN pip install anthropic\n" + body + "\n",
                    encoding="utf-8",
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertTrue(report.has_fail)
                self.assertIn(
                    "COPY data/ /home/agent/data/",
                    "\n".join(result["message"] for result in report.results),
                )

    def test_multistage_install_in_discarded_stage_is_rejected(self) -> None:
        (self.env / "Dockerfile").write_text(
            "FROM python:3.11 AS builder\n"
            "RUN pip install anthropic\n"
            "FROM python:3.11\n"
            "RUN pip install numpy\n",
            encoding="utf-8",
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        messages = "\n".join(result["message"] for result in report.results)
        self.assertIn("multi-stage Dockerfiles are not allowed", messages)
        self.assertIn("runtime stage must directly install", messages)

    def test_missing_anthropic_and_textual_spoofs_are_rejected(self) -> None:
        spoofed = (
            "FROM python:3.11\n"
            "# RUN pip install anthropic\n"
            "RUN apt-get update && apt-get install -y anthropic\n"
            "RUN pip install numpy  # anthropic\n"
            "RUN pip install anthropic-tools\n"
            "RUN pip install --index-url anthropic numpy\n"
            "RUN echo 'pip install anthropic'\n"
        )
        (self.env / "Dockerfile").write_text(spoofed, encoding="utf-8")
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        self.assertIn(
            "runtime stage must directly install",
            "\n".join(result["message"] for result in report.results),
        )

    def test_quoted_shell_and_option_value_spoofs_do_not_install_anthropic(self) -> None:
        bodies = (
            'RUN echo "&& pip install anthropic"',
            'RUN echo "&&" pip install anthropic',
            "RUN printf '%s' '&& pip install anthropic'",
            "RUN printf '%s' '&&' pip install anthropic",
            'RUN echo "&&" uv pip install anthropic',
            r"RUN echo \&\& pip install anthropic",
            "RUN /tmp/pip install anthropic",
            'RUN ["/tmp/pip", "install", "anthropic"]',
            "RUN PIP install anthropic",
            "RUN PiP install anthropic",
            "RUN pip install --log anthropic numpy",
            "RUN pip install --progress-bar anthropic numpy",
            "RUN pip install --exists-action anthropic numpy",
            "RUN pip --log install anthropic",
            "RUN pip --proxy install anthropic",
            "RUN pip --timeout install anthropic",
            "RUN python -m pip --log install anthropic",
            "RUN true || pip install anthropic",
            "RUN false && pip install anthropic",
            "RUN exit 0 && pip install anthropic",
            "RUN exec true && pip install anthropic",
            "RUN pip install --system anthropic",
            "RUN pip install --offline anthropic",
            "RUN pip install --refresh anthropic",
            "RUN pip install --dry-run anthropic",
            "RUN pip install --no-deps anthropic",
            "RUN pip install --target /tmp anthropic",
            "RUN pip --target /tmp install anthropic",
            "RUN uv pip install --python /tmp/other anthropic",
            "RUN uv pip --python /tmp/other install anthropic",
            "RUN pip --python /tmp/other install anthropic",
            "RUN PIP_TARGET=/tmp pip install anthropic",
            "RUN PIP_PREFIX=/tmp pip install anthropic",
            "RUN PIP_ROOT=/tmp pip install anthropic",
            "RUN PIP_USER=1 pip install anthropic",
            "RUN PIP_DRY_RUN=1 pip install anthropic",
            "RUN UV_PROJECT_ENVIRONMENT=/tmp/other uv pip install anthropic",
            "RUN env PIP_TARGET=/tmp pip install anthropic",
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + body + "\n", encoding="utf-8"
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertTrue(report.has_fail)
                self.assertIn(
                    "runtime stage must directly install",
                    "\n".join(result["message"] for result in report.results),
                )

    def test_stage_environment_cannot_relocate_or_dry_run_anthropic_install(self) -> None:
        prefixes = (
            "ENV PIP_TARGET=/tmp",
            "ENV PIP_PREFIX /tmp",
            "ENV PIP_TARGET =/tmp",
            "ENV PIP_TARGET = /tmp",
            "ARG PIP_DRY_RUN=1",
            "ENV PIP_NO_DEPS=1",
            "ENV PIP_CONFIG_FILE=/tmp/pip.conf",
            "ENV UV_PROJECT_ENVIRONMENT=/tmp/other",
            "ENV UV_CONFIG_FILE=/tmp/uv.toml",
        )
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + prefix
                    + "\nRUN pip install anthropic\n",
                    encoding="utf-8",
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertTrue(report.has_fail)
                self.assertIn(
                    "package relocation/dry-run environment",
                    "\n".join(result["message"] for result in report.results),
                )

    def test_multiline_uv_pip_install_is_recognized(self) -> None:
        (self.env / "Dockerfile").write_text(
            "FROM python:3.11\n"
            "RUN uv pip install --system \\\n"
            "    numpy \\\n"
            "    anthropic==0.49.0\n",
            encoding="utf-8",
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertFalse(report.has_fail)

    def test_valid_pip_and_uv_option_grammars_are_recognized(self) -> None:
        bodies = (
            "RUN pip install --upgrade-strategy eager anthropic",
            "RUN pip install -qU anthropic",
            "RUN uv pip install --system --link-mode copy anthropic",
            "RUN exec pip install anthropic",
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + body + "\n", encoding="utf-8",
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertFalse(report.has_fail)

    def test_shell_override_cannot_spoof_anthropic_install(self) -> None:
        (self.env / "Dockerfile").write_text(
            "FROM python:3.11\n"
            "SHELL [\"/bin/echo\"]\n"
            "RUN pip install anthropic\n",
            encoding="utf-8",
        )
        report = self.validator.Report()
        self.validator.check_dockerfile(self.task, report)
        self.assertTrue(report.has_fail)
        self.assertIn(
            "must not override Docker's canonical /bin/sh shell",
            "\n".join(result["message"] for result in report.results),
        )

    def test_anthropic_install_undone_in_runtime_stage_is_rejected(self) -> None:
        bodies = (
            "RUN pip install anthropic && pip uninstall -y anthropic",
            "RUN pip install anthropic\nRUN pip uninstall -y anthropic",
            "RUN uv pip install --system anthropic\n"
            "RUN uv pip uninstall --system anthropic",
            "RUN pip install anthropic\n"
            "RUN pip uninstall --no-input -y anthropic",
            "RUN pip install anthropic\n"
            "RUN pip uninstall --root-user-action ignore -y anthropic",
            "RUN pip install anthropic\n"
            "RUN pip uninstall -y -r /tmp/remove.txt",
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + body + "\n", encoding="utf-8",
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertTrue(report.has_fail)
                self.assertIn(
                    "runtime stage must directly install",
                    "\n".join(result["message"] for result in report.results),
                )

    def test_unrelated_uninstall_or_later_reinstall_preserves_sdk(self) -> None:
        bodies = (
            "RUN pip install anthropic\n"
            "RUN pip uninstall --no-input -y numpy",
            "RUN pip install anthropic\n"
            "RUN pip uninstall --no-input -y anthropic\n"
            "RUN pip install anthropic",
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + body + "\n", encoding="utf-8",
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertFalse(
                    report.has_fail,
                    "\n".join(result["message"] for result in report.results),
                )

    def test_pure_and_chain_can_directly_install_anthropic(self) -> None:
        bodies = (
            "RUN pip install --no-cache-dir anthropic numpy && rm -rf /root/.cache/pip",
            "RUN apt-get update && pip install anthropic",
            'RUN ["pip", "install", "anthropic"]',
        )
        for body in bodies:
            with self.subTest(body=body):
                (self.env / "Dockerfile").write_text(
                    "FROM python:3.11\n" + body + "\n", encoding="utf-8"
                )
                report = self.validator.Report()
                self.validator.check_dockerfile(self.task, report)
                self.assertFalse(report.has_fail)


class JudgeConfigContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.task = Path(self._tmp.name)
        (self.task / "tests").mkdir()
        (self.task / "solution/code").mkdir(parents=True)
        (self.task / "solution/figures").mkdir()
        (self.task / "solution/tests").mkdir()
        (self.task / "solution/report.md").write_text("report", encoding="utf-8")
        (self.task / "solution/answer.json").write_text("{}", encoding="utf-8")
        (self.task / "solution/code/model.py").write_text("x = 1\n", encoding="utf-8")
        (self.task / "solution/tests/test_model.py").write_text(
            "def test_model(): pass\n", encoding="utf-8"
        )
        (self.task / "solution/figures/plot.png").write_bytes(b"png")
        (self.task / "instruction.md").write_text(
            "## Deliverables\n"
            "- `/home/agent/results/report.md`\n"
            "- `/home/agent/results/answer.json`\n"
            "- `/home/agent/results/code/`\n"
            "- `/home/agent/results/tests/`\n"
            "- `/home/agent/results/figures/plot.png`\n",
            encoding="utf-8",
        )
        self.toml = {
            "expected_output": {"schema": {
                "figures": ["plot.png"], "code_files": ["code/model.py"],
                "artifact_files": [],
            }},
        }
        self.config_path = self.task / "tests/judge_config.json"
        self.config = {
            "_comment": "documentation-only keys are ignored by the runtime loader",
            "task_context": "Judge the task.",
            "text_deliverables": [
                {
                    "_comment_report": "single report file",
                    "label": "report", "tag": "report", "path": "report.md",
                },
                {
                    "label": "code", "tag": "code", "code_dir": "code",
                    "required_files": ["model.py"],
                },
                {
                    "label": "tests", "tag": "tests", "code_dir": "tests",
                    "required_files": [],
                },
                {"label": "answer", "tag": "answer", "path": "answer.json"},
                {
                    "label": "trajectory", "tag": "trajectory",
                    "path": "/logs/agent/trajectory.json", "optional": True,
                },
            ],
            "figure_files": [{"name": "plot.png", "label": "plot"}],
            "figure_dir": "figures",
        }

    def _report(self, config: dict, rubric: dict | None = None) -> object:
        report = self.validator.Report()
        parsed = {self.config_path: config}
        if rubric is not None:
            parsed[self.task / "tests/rubric.json"] = rubric
        self.validator.check_judge_config(
            self.task, "code_generation", self.toml,
            parsed, report,
        )
        return report

    def test_valid_declared_config_and_exact_external_trajectory_pass(self) -> None:
        self.assertFalse(self._report(self.config).has_fail)

    def test_grader_inputs_must_resolve_to_exposed_evidence(self) -> None:
        valid = {"rubrics": [{
            "grader_inputs": [
                "report.md", "code/", "tests/test_model.py",
                "figures/", "instruction", "trajectory",
            ],
        }]}
        self.assertFalse(self._report(self.config, valid).has_fail)

        invalid_values = ("reprot.md", "../report.md", "trajectory")
        for value in invalid_values:
            with self.subTest(value=value):
                rubric = {"rubrics": [{"grader_inputs": [value]}]}
                self.assertTrue(self._report(self.config, rubric).has_fail)

    def test_every_starter_rubric_routes_each_criterion_to_evidence(self) -> None:
        template_root = (
            ROOT / ".agents/skills/sci-agent-task-writer/templates"
        )
        rubric_paths = sorted(template_root.glob("*/tests/rubric.json"))
        self.assertEqual(7, len(rubric_paths))
        for rubric_path in rubric_paths:
            with self.subTest(rubric=rubric_path.parent.parent.name):
                rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
                self.assertTrue(rubric["rubrics"])
                self.assertTrue(all(
                    isinstance(item.get("grader_inputs"), list)
                    and item["grader_inputs"]
                    for item in rubric["rubrics"]
                ))

    def test_rubric_rejects_partial_grader_input_routing(self) -> None:
        rubric_path = self.task / "tests/rubric.json"
        items = [
            {
                "id": 1, "category": "Scientific Correctness", "weight": 5,
                "criterion": "Explains the mechanism.", "description": "Evidence.",
                "grader_inputs": ["report.md"],
            },
            {
                "id": 2, "category": "Communication", "weight": 3,
                "criterion": "Must not overclaim.", "description": "Evidence.",
            },
        ]
        report = self.validator.Report()
        self.validator.check_rubric(
            self.task, self.validator.TYPE_SPECS["code_generation"],
            {rubric_path: {"rubrics": items}}, report, "code_generation",
        )
        self.assertTrue(any(
            result["status"] == "FAIL"
            and "mixes routed and unrouted criteria" in result["message"]
            for result in report.results
        ))

    def test_unrouted_rubric_is_rejected(self) -> None:
        rubric_path = self.task / "tests/rubric.json"
        item = {
            "id": 1, "category": "Scientific Correctness", "weight": 5,
            "criterion": "Must not overclaim.", "description": "Evidence.",
        }
        report = self.validator.Report()
        self.validator.check_rubric(
            self.task, self.validator.TYPE_SPECS["code_generation"],
            {rubric_path: {"rubrics": [item]}}, report, "code_generation",
        )
        self.assertTrue(any(
            result["status"] == "FAIL"
            and "no grader_inputs declarations" in result["message"]
            for result in report.results
        ))

    def test_rubric_count_ranges_follow_task_type_contract(self) -> None:
        rubric_path = self.task / "tests/rubric.json"

        def count_status(task_type: str, count: int) -> str:
            items = [{
                "id": i,
                "category": "Scientific Correctness",
                "weight": 5,
                "criterion": f"Establishes scientific proposition {i}.",
                "description": "Inspect the submitted evidence.",
                "grader_inputs": ["report.md"],
            } for i in range(1, count + 1)]
            report = self.validator.Report()
            self.validator.check_rubric(
                self.task, self.validator.TYPE_SPECS[task_type],
                {rubric_path: {"rubrics": items}}, report, task_type,
            )
            matches = [
                result for result in report.results
                if any(marker in result["message"] for marker in (
                    "fewer than the required", "required range", "above the normal maximum"
                ))
            ]
            self.assertEqual(1, len(matches))
            return matches[0]["status"]

        for count, expected in ((14, "FAIL"), (15, "PASS"), (25, "PASS"), (26, "WARN")):
            with self.subTest(task_type="code_generation", count=count):
                self.assertEqual(expected, count_status("code_generation", count))
        for count, expected in ((19, "FAIL"), (20, "PASS"), (30, "PASS"), (31, "WARN")):
            with self.subTest(task_type="literature_synthesis", count=count):
                self.assertEqual(expected, count_status("literature_synthesis", count))

    def test_unprefixed_exact_code_file_populates_required_manifest(self) -> None:
        self.toml["expected_output"]["schema"]["code_files"] = ["model.py"]
        self.assertFalse(self._report(self.config).has_fail)

    def test_required_files_are_exposed_independently_of_globs(self) -> None:
        (self.task / "solution/code/config.yaml").write_text(
            "seed: 12345\n", encoding="utf-8"
        )
        self.toml["expected_output"]["schema"]["code_files"] = [
            "code/config.yaml"
        ]
        config = copy.deepcopy(self.config)
        code = config["text_deliverables"][1]
        code["required_files"] = ["config.yaml"]
        code["globs"] = ["**/*.py"]

        self.assertFalse(self._report(config).has_fail)

    def test_literature_code_criterion_only_requires_figure_generation(self) -> None:
        rubric_path = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/literature-synthesis/tests/rubric.json"
        )
        rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
        code_item = next(item for item in rubric["rubrics"] if item["id"] == 11)
        contract = f"{code_item['criterion']} {code_item['description']}".lower()

        self.assertIn("source-grounded evidence", contract)
        self.assertIn("scientific figures", contract)
        self.assertNotIn("report", contract)
        self.assertNotIn("answer.json", contract)

    def test_runtime_loader_shape_violations_fail_static_validation(self) -> None:
        cases = []
        empty = copy.deepcopy(self.config)
        empty["text_deliverables"] = []
        cases.append(empty)
        missing_label = copy.deepcopy(self.config)
        del missing_label["text_deliverables"][0]["label"]
        cases.append(missing_label)
        duplicate_tag = copy.deepcopy(self.config)
        duplicate_tag["text_deliverables"][1]["tag"] = "report"
        cases.append(duplicate_tag)
        null_figure_dir = copy.deepcopy(self.config)
        null_figure_dir["figure_dir"] = None
        cases.append(null_figure_dir)
        malformed_figure = copy.deepcopy(self.config)
        malformed_figure["figure_files"] = [42]
        cases.append(malformed_figure)
        missing_manifest = copy.deepcopy(self.config)
        del missing_manifest["text_deliverables"][1]["required_files"]
        cases.append(missing_manifest)
        unsafe_manifest = copy.deepcopy(self.config)
        unsafe_manifest["text_deliverables"][1]["required_files"] = ["../model.py"]
        cases.append(unsafe_manifest)
        for config in cases:
            with self.subTest(config=config):
                self.assertTrue(self._report(config).has_fail)

    def test_attachment_escape_glob_and_undeclared_paths_fail(self) -> None:
        cases = []
        for unsafe in ("../secret.txt", "/etc/passwd"):
            config = copy.deepcopy(self.config)
            config["text_deliverables"][0]["path"] = unsafe
            cases.append(config)
        unsafe_glob = copy.deepcopy(self.config)
        unsafe_glob["text_deliverables"][1]["globs"] = ["../*.py"]
        cases.append(unsafe_glob)
        backslash_glob = copy.deepcopy(self.config)
        backslash_glob["text_deliverables"][1]["globs"] = ["odd\\*.py"]
        cases.append(backslash_glob)
        malformed_recursive_glob = copy.deepcopy(self.config)
        malformed_recursive_glob["text_deliverables"][1]["globs"] = ["**.py"]
        cases.append(malformed_recursive_glob)
        for directory_only in ("**", "src/**", "*/"):
            directory_only_glob = copy.deepcopy(self.config)
            directory_only_glob["text_deliverables"][1]["globs"] = [directory_only]
            cases.append(directory_only_glob)
        drive_source = copy.deepcopy(self.config)
        drive_source["text_deliverables"][1]["code_dir"] = "C:code"
        cases.append(drive_source)
        nul_source = copy.deepcopy(self.config)
        nul_source["text_deliverables"][1]["code_dir"] = "bad\x00code"
        cases.append(nul_source)
        nul_manifest = copy.deepcopy(self.config)
        nul_manifest["text_deliverables"][1]["required_files"] = ["bad\x00.py"]
        cases.append(nul_manifest)
        unsafe_figure = copy.deepcopy(self.config)
        unsafe_figure["figure_files"] = [{"name": "../plot.png"}]
        cases.append(unsafe_figure)
        nul_figure = copy.deepcopy(self.config)
        nul_figure["figure_files"] = [{"name": "bad\x00.png"}]
        cases.append(nul_figure)
        (self.task / "solution/secret.txt").write_text("secret", encoding="utf-8")
        undeclared = copy.deepcopy(self.config)
        undeclared["text_deliverables"][0]["path"] = "secret.txt"
        cases.append(undeclared)
        for config in cases:
            with self.subTest(config=config):
                self.assertTrue(self._report(config).has_fail)

    def test_dot_path_and_code_dir_sources_fail_static_validation(self) -> None:
        for source_key, entry_index in (("path", 0), ("code_dir", 1)):
            for value in (".", "./"):
                with self.subTest(source_key=source_key, value=value):
                    config = copy.deepcopy(self.config)
                    config["text_deliverables"][entry_index][source_key] = value
                    report = self._report(config)
                    self.assertTrue(report.has_fail)
                    self.assertIn(
                        "must be a safe exact path",
                        "\n".join(item["message"] for item in report.results),
                    )

    def test_code_dir_globs_must_expose_every_matched_golden_file(self) -> None:
        wrong_language = copy.deepcopy(self.config)
        wrong_language["text_deliverables"][1]["globs"] = ["**/*.R"]
        self.assertTrue(self._report(wrong_language).has_fail)

        for index in range(8):
            (self.task / f"solution/code/helper_{index}.py").write_text(
                "x = 1\n", encoding="utf-8"
            )
        truncated = copy.deepcopy(self.config)
        truncated["text_deliverables"][1]["max_files"] = 8
        report = self._report(truncated)
        self.assertTrue(report.has_fail)
        self.assertIn("matches 9 files but max_files=8", report.results[-1]["message"])

    def test_every_required_judge_owned_result_must_be_attached(self) -> None:
        (self.task / "solution/metrics.csv").write_text("x\n1\n", encoding="utf-8")
        self.toml["expected_output"]["schema"]["artifact_files"] = ["metrics.csv"]
        instruction = self.task / "instruction.md"
        instruction.write_text(
            instruction.read_text(encoding="utf-8")
            + "- `/home/agent/results/metrics.csv`\n",
            encoding="utf-8",
        )
        complete = copy.deepcopy(self.config)
        complete["text_deliverables"].insert(
            -1, {"label": "metrics", "tag": "metrics", "path": "metrics.csv"}
        )
        self.assertFalse(self._report(complete).has_fail)

        for tag in ("report", "code", "tests", "answer", "metrics"):
            missing = copy.deepcopy(complete)
            missing["text_deliverables"] = [
                entry for entry in missing["text_deliverables"]
                if entry["tag"] != tag
            ]
            with self.subTest(tag=tag):
                report = self._report(missing)
                self.assertTrue(report.has_fail)
                self.assertIn("does not expose", report.results[-1]["message"])

    def test_duplicate_or_optional_required_attachment_is_rejected(self) -> None:
        duplicate = copy.deepcopy(self.config)
        duplicate["text_deliverables"].insert(
            1, {"label": "report copy", "tag": "report_copy", "path": "report.md"}
        )
        self.assertTrue(self._report(duplicate).has_fail)

        optional = copy.deepcopy(self.config)
        optional["text_deliverables"][0]["optional"] = True
        report = self._report(optional)
        self.assertTrue(report.has_fail)
        self.assertIn("optional=true is allowed only", report.results[-1]["message"])

        required_trajectory = copy.deepcopy(self.config)
        required_trajectory["text_deliverables"][-1].pop("optional")
        report = self._report(required_trajectory)
        self.assertTrue(report.has_fail)
        self.assertIn("trajectory must set optional=true", report.results[-1]["message"])


class ReferenceFigureContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()
        with (ROOT / "examples/adaptive_gradient_mppt_pv_low_power/task.toml").open("rb") as fh:
            cls.base = tomllib.load(fh)

    def test_reference_figures_must_exactly_mirror_schema(self) -> None:
        mutations = []
        omitted = copy.deepcopy(self.base)
        omitted["reference_solution"]["figures"].pop()
        mutations.append(omitted)
        extra = copy.deepcopy(self.base)
        extra["reference_solution"]["figures"].append("solution/report.md")
        mutations.append(extra)
        duplicate = copy.deepcopy(self.base)
        duplicate["reference_solution"]["figures"].append(
            duplicate["reference_solution"]["figures"][0]
        )
        mutations.append(duplicate)
        for toml_data in mutations:
            report = self.validator.Report()
            self.validator.check_task_toml_schema(
                toml_data, "code_generation", report
            )
            messages = "\n".join(item["message"] for item in report.results)
            self.assertTrue(report.has_fail)
            self.assertIn("[reference_solution] figures", messages)


class TaskRootSymlinkContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def test_task_root_symlink_is_rejected_before_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "real-task"
            target.mkdir()
            link = root / "linked-task"
            link.symlink_to(target, target_is_directory=True)
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                result = self.validator.main([
                    str(link), "--type", "code_generation", "--json",
                ])
        self.assertEqual(1, result)
        payload = json.loads(stdout.getvalue())
        self.assertEqual("symlinks", payload["results"][0]["check"])
        self.assertIn("itself is a symlink", payload["results"][0]["message"])


class FullValidatorClosedDirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()

    def test_full_validator_rejects_placeholder_only_managed_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp) / "task"
            shutil.copytree(
                ROOT / "examples/projected_tensorial_mkct_expectation_value", task
            )
            stale = task / "solution/code/undeclared_empty"
            stale.mkdir()
            (stale / ".gitkeep").write_text("", encoding="utf-8")
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                result = self.validator.main([str(task), "--json"])
        self.assertEqual(1, result)
        payload = json.loads(stdout.getvalue())
        messages = "\n".join(item["message"] for item in payload["results"])
        self.assertIn("solution/code/undeclared_empty/", messages)


class LiteratureExampleContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load_validator()
        cls.task = ROOT / "examples/tts_verifier_synthesis"
        cls.checker = cls.task / "tests/check_programmatic.py"

    def _run_checker(self, output: Path) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            result_file = Path(tmp) / "programmatic.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(self.checker),
                    "--output",
                    str(output),
                    "--result-file",
                    str(result_file),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            return json.loads(result_file.read_text(encoding="utf-8"))

    def test_example_passes_current_task_contract(self) -> None:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = self.validator.main([str(self.task), "--json"])
        payload = json.loads(stdout.getvalue())
        failures = [
            item["message"] for item in payload["results"]
            if item["status"] == "FAIL"
        ]
        self.assertEqual(result, 0, "\n".join(failures))

    def test_programmatic_checker_gives_golden_full_credit(self) -> None:
        result = self._run_checker(self.task / "solution")
        self.assertEqual(result["score"], 1.0)
        self.assertTrue(result["passed"])
        self.assertTrue(all(check["passed"] for check in result["checks"]))

    def test_programmatic_checker_fails_malformed_answer_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            (output / "answer.json").write_text("{not-json", encoding="utf-8")
            result = self._run_checker(output)
        self.assertEqual(result["score"], 0.0)
        self.assertFalse(result["passed"])
        self.assertTrue(all(not check["passed"] for check in result["checks"]))

    def test_programmatic_checker_discriminates_wrong_science_additively(self) -> None:
        answer = json.loads(
            (self.task / "solution/answer.json").read_text(encoding="utf-8")
        )
        answer["papers"][0]["method_code"] = 8
        answer["cross_source_summary"]["final_verdict_code"] = 0
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            (output / "answer.json").write_text(
                json.dumps(answer), encoding="utf-8"
            )
            result = self._run_checker(output)

        checks = {check["name"]: check for check in result["checks"]}
        self.assertGreater(result["score"], 0.0)
        self.assertLess(result["score"], 1.0)
        self.assertEqual(checks["source_set_identity"]["score"], 1.0)
        self.assertAlmostEqual(
            checks["method_classifications"]["score"], 8 / 9, places=6
        )
        self.assertEqual(checks["final_verdict"]["score"], 0.0)


if __name__ == "__main__":
    unittest.main()
