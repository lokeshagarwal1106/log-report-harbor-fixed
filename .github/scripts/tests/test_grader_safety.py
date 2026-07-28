from __future__ import annotations

import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[3]
_UNSET = object()


def _write_valid_png(path: Path) -> None:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(payload, zlib.crc32(kind)) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    scanline = b"\x00\x00\x00\x00\xff"
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(scanline))
        + chunk(b"IEND", b"")
    )


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class GraderSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        qceval_dir = ROOT / ".github/scripts/qceval"
        if str(qceval_dir) not in sys.path:
            sys.path.insert(0, str(qceval_dir))
        cls.judge = _load(
            "grader_safety_judge",
            ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/llm_judge.py",
        )
        cls.store = _load(
            "grader_safety_store",
            ROOT / ".github/scripts/eval_baseline/store_run.py",
        )
        cls.validator = _load(
            "grader_safety_validator",
            ROOT / ".agents/skills/sci-agent-task-writer/scripts/validate_task.py",
        )
        cls.static_layers = _load(
            "grader_safety_static_layers",
            ROOT / ".github/scripts/qceval/projects/scicode/layers/static.py",
        )
        cls.llm_layers = _load(
            "grader_safety_llm_layers",
            ROOT / ".github/scripts/qceval/projects/scicode/layers/llm_judges.py",
        )
        cls.renderer = _load(
            "grader_safety_renderer",
            ROOT / ".github/scripts/qceval/render_report.py",
        )
        from qceval.config import Manifest
        from qceval.context import Context, TaskBundle
        cls.Context = Context
        cls.Manifest = Manifest
        cls.TaskBundle = TaskBundle
        cls.project_dir = ROOT / ".github/scripts/qceval/projects/scicode"

    def _run_test_sh_aggregation(
        self,
        template: Path,
        *,
        programmatic: object = _UNSET,
        llm_judge: object,
        task_type: str = "code_generation",
    ) -> tuple[float, dict]:
        shell = template.read_text(encoding="utf-8")
        marker = "if ! python3 - <<'PY' 2>&1\n"
        self.assertIn(marker, shell)
        embedded = shell.split(marker, 1)[1].split("\nPY\nthen", 1)[0]

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            eval_dir = root / "eval"
            log_dir = root / "verifier"
            eval_dir.mkdir()
            log_dir.mkdir()
            (eval_dir / "setup_errors.json").write_text("[]", encoding="utf-8")
            (eval_dir / "llm_judge.json").write_text(
                json.dumps({"score_fraction": llm_judge}), encoding="utf-8"
            )
            if programmatic is not _UNSET:
                (eval_dir / "programmatic.json").write_text(
                    json.dumps({"score": programmatic}), encoding="utf-8"
                )

            embedded = embedded.replace("/tmp/eval", str(eval_dir))
            embedded = embedded.replace("/logs/verifier", str(log_dir))
            proc = subprocess.run(
                [sys.executable, "-c", embedded],
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, "SCICODE_TASK_TYPE": task_type},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            reward = float((log_dir / "reward.txt").read_text(encoding="utf-8"))
            details = json.loads(
                (log_dir / "reward_details.json").read_text(encoding="utf-8")
            )
            return reward, details

    def _run_common_harness_with_judge_error(self, error: str) -> dict:
        template = (
            ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tests = root / "tests"
            results = root / "results"
            tests.mkdir()
            results.mkdir()
            (tests / "rubric.json").write_text('{"rubrics": []}', encoding="utf-8")
            (tests / "check_programmatic.py").write_text(
                "import json,sys\n"
                "p=sys.argv[sys.argv.index('--result-file')+1]\n"
                "open(p,'w').write(json.dumps({'score':1.0}))\n",
                encoding="utf-8",
            )
            (tests / "llm_judge.py").write_text(
                "import json,sys\n"
                "p=sys.argv[sys.argv.index('--result-file')+1]\n"
                f"open(p,'w').write(json.dumps({{'score_fraction':0.0,'error':{error!r}}}))\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            shell = template.read_text(encoding="utf-8")
            shell = shell.replace("/tmp/eval", str(root / "eval"))
            shell = shell.replace("/logs/verifier", str(root / "verifier"))
            shell = shell.replace("/home/agent/results", str(results))
            shell = shell.replace("/tests", str(tests))
            runner = root / "test.sh"
            runner.write_text(shell, encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(runner)], capture_output=True, text=True, check=False,
                env={**os.environ, "SCICODE_TASK_TYPE": "code_generation"},
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            return json.loads(
                (root / "verifier/reward_details.json").read_text(encoding="utf-8")
            )

    def test_only_exact_trajectory_filenames_are_compacted(self) -> None:
        cases = {
            "answer.json": '[{"source_id":"P1","finding":"scientific result"}]',
            "records.jsonl": '{"result":1}\n{"result":2}',
            "messages.json": '{"messages":[{"text":"result"}],"summary":"ok"}',
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, raw in cases.items():
                path = root / name
                path.write_text(raw, encoding="utf-8")
                events: list[str] = []
                self.assertEqual(self.judge._read_capped(path, 10_000, events), raw)
                self.assertFalse(any("trajectory filtered" in event for event in events))

            trajectory = root / "trajectory.json"
            trajectory.write_text('[{"role":"tool","content":"ok"}]', encoding="utf-8")
            events = []
            self.assertEqual(
                self.judge._read_capped(trajectory, 10_000, events),
                '{"role":"tool","content":"ok"}',
            )
            self.assertTrue(any("trajectory filtered" in event for event in events))

    def test_invalid_trajectory_shape_is_not_compacted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "trajectory.json"
            path.write_text("[1,2,3]", encoding="utf-8")
            events: list[str] = []
            self.assertEqual(self.judge._read_capped(path, 10_000, events), "[1,2,3]")
            self.assertTrue(any("unrecognized trajectory structure" in event for event in events))

    def test_trajectory_reads_are_bounded_before_materialization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = '[{"content":"' + "x" * 256 + '"}]'
            plain = root / "trajectory.json"
            compressed = root / "trajectory.json.gz"
            plain.write_text(payload, encoding="utf-8")
            with gzip.open(compressed, "wt", encoding="utf-8") as handle:
                handle.write(payload)

            cases = (
                (plain, "_MAX_JSONL_TOTAL_BYTES"),
                (compressed, "_MAX_GZIP_DECOMPRESSED_BYTES"),
            )
            for path, limit_name in cases:
                with self.subTest(path=path.name), mock.patch.object(
                    self.judge, limit_name, 64,
                ):
                    events: list[str] = []
                    body = self.judge._read_capped(path, 10_000, events)
                    self.assertIn("read error", body)
                    self.assertTrue(any(
                        "_ArtifactLimitExceeded" in event for event in events
                    ))

    def test_trajectory_is_not_limited_as_required_json_document(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = '[{"role":"tool","content":"' + "x" * 256 + '"}]'
            plain = root / "trajectory.json"
            compressed = root / "trajectory.json.gz"
            plain.write_text(payload, encoding="utf-8")
            with gzip.open(compressed, "wt", encoding="utf-8") as handle:
                handle.write(payload)

            with (
                mock.patch.object(self.judge, "_MAX_JSON_DOCUMENT_BYTES", 64),
                mock.patch.object(self.judge, "_MAX_JSONL_TOTAL_BYTES", 1024),
                mock.patch.object(self.judge, "_MAX_GZIP_COMPRESSED_BYTES", 1024),
                mock.patch.object(self.judge, "_MAX_GZIP_DECOMPRESSED_BYTES", 1024),
            ):
                for path in (plain, compressed):
                    with self.subTest(path=path.name):
                        events: list[str] = []
                        body = self.judge._read_capped(path, 10_000, events)
                        self.assertNotIn("read error", body)
                        self.assertIn("tool", body)

    def test_required_artifact_preflight_uses_exact_directory_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "code").mkdir()
            (root / "figures").mkdir()
            (root / "report.md").write_text("scientific report\n", encoding="utf-8")
            (root / "code/required.py").write_text("x = 1\n", encoding="utf-8")
            (root / "code/sibling.py").write_text("y = 2\n", encoding="utf-8")
            _write_valid_png(root / "figures/plot.png")
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[
                    {"label": "report", "tag": "report", "path": "report.md"},
                    {
                        "label": "code", "tag": "code", "code_dir": "code",
                        "required_files": ["required.py"], "max_files": 2,
                    },
                ],
                figure_files=[{"name": "plot.png", "label": None}],
            )
            self.assertEqual([], self.judge.required_artifact_failures(cfg, root))

            (root / "code/required.py").unlink()
            (root / "report.md").write_text("", encoding="utf-8")
            failures = self.judge.required_artifact_failures(cfg, root)
            self.assertIn(
                {"path": "code/required.py", "reason": "missing"}, failures,
            )
            self.assertIn({"path": "report.md", "reason": "empty"}, failures)

    def test_canonical_grader_and_harness_hash_pins_are_current(self) -> None:
        paths_and_pins = (
            (
                ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/llm_judge.py",
                self.validator.EXPECTED_LLM_JUDGE_SHA256,
            ),
            (
                ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh",
                self.validator.EXPECTED_TESTSH_SHA256_DEFAULT,
            ),
        )
        for path, expected in paths_and_pins:
            with self.subTest(path=path):
                self.assertEqual(expected, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_programmatic_starter_has_no_presence_only_component(self) -> None:
        starter = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/check_programmatic.py"
        ).read_text(encoding="utf-8")

        self.assertNotIn("RECORDED_ONLY", starter)
        self.assertNotIn("presence only", starter.lower())
        self.assertIn("agent-chosen values are unscored", starter)
        self.assertIn("CHECK_WEIGHTS", starter)
        self.assertIn("earned_weight / total_weight", starter)
        self.assertNotIn("passed / len(checks)", starter)

    def test_programmatic_starter_weights_primary_answer_more(self) -> None:
        starter_path = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/check_programmatic.py"
        )
        spec = importlib.util.spec_from_file_location("weighted_checker_starter", starter_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.GOLDEN = {"primary_answer": 10, "supporting_metric": 20}
        module.CHECK_WEIGHTS = {"primary_answer": 5.0, "supporting_metric": 1.0}

        with tempfile.TemporaryDirectory() as td:
            results = Path(td)
            (results / "answer.json").write_text(
                json.dumps({"primary_answer": 10, "supporting_metric": -1}),
                encoding="utf-8",
            )
            primary_score, checks = module.check(results)
            (results / "answer.json").write_text(
                json.dumps({"primary_answer": -1, "supporting_metric": 20}),
                encoding="utf-8",
            )
            supporting_score, _ = module.check(results)
            module.CHECK_WEIGHTS = {"primary_answer": 0.0, "supporting_metric": 1.0}
            with self.assertRaisesRegex(ValueError, "positive and finite"):
                module.check(results)

        self.assertAlmostEqual(5.0 / 6.0, primary_score)
        self.assertAlmostEqual(1.0 / 6.0, supporting_score)
        self.assertEqual([5.0, 1.0], [c["weight"] for c in checks])

    def test_programmatic_starter_contains_agent_system_exit(self) -> None:
        starter_path = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/check_programmatic.py"
        )
        checker_name = "agent_import_boundary_checker"
        checker = _load(checker_name, starter_path)
        self.addCleanup(sys.modules.pop, checker_name, None)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code_dir = str(root.resolve())
            self.addCleanup(
                lambda: sys.path.remove(code_dir) if code_dir in sys.path else None
            )
            agent_path = root / "agent.py"
            agent_path.write_text("raise SystemExit(7)\n", encoding="utf-8")
            agent_name = "agent_import_boundary_probe"

            with self.assertRaises(checker.AgentModuleImportError) as raised:
                checker.load_agent_module(agent_path, agent_name)

            self.assertIsInstance(raised.exception.__cause__, SystemExit)
            self.assertEqual(7, raised.exception.__cause__.code)
            self.assertNotIn(agent_name, sys.modules)

            result = checker._safe_check(
                "agent_import",
                lambda: checker.load_agent_module(agent_path, agent_name),
                weight=1.0,
            )
            self.assertFalse(result["passed"])
            self.assertIn("AgentModuleImportError", result["detail"])
            self.assertIn("SystemExit: 7", result["detail"])
            self.assertNotIn(agent_name, sys.modules)

    def test_all_criteria_with_failed_evidence_score_zero_without_api_call(self) -> None:
        judge_path = (
            ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/llm_judge.py"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            results = root / "results"
            results.mkdir()
            config = root / "judge_config.json"
            config.write_text(json.dumps({
                "task_context": "Judge scientific value.",
                "text_deliverables": [
                    {"label": "report", "tag": "report", "path": "report.md"},
                ],
                "figure_files": [],
                "figure_dir": "figures",
            }), encoding="utf-8")
            rubric = root / "rubric.json"
            rubric.write_text(json.dumps({"rubrics": [{
                "id": 1, "category": "Scientific Correctness", "weight": 5,
                "criterion": "Explains the governing mechanism.",
                "description": "Judge the scientific explanation.",
                "grader_inputs": ["report.md"],
            }]}), encoding="utf-8")
            result_file = root / "result.json"
            env = dict(os.environ)
            env.pop("ANTHROPIC_API_KEY", None)
            proc = subprocess.run([
                sys.executable, str(judge_path),
                "--results-dir", str(results),
                "--config", str(config),
                "--rubric", str(rubric),
                "--result-file", str(result_file),
            ], capture_output=True, text=True, env=env, check=False)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            result = json.loads(result_file.read_text(encoding="utf-8"))
            self.assertEqual(0.0, result["score_fraction"])
            self.assertNotIn("error", result)
            self.assertEqual("required_artifact_preflight_failed", result["mode"])
            self.assertEqual(
                [{"path": "report.md", "reason": "missing"}],
                result["artifact_preflight"]["failures"],
            )

    def test_missing_figure_fails_only_dependent_criterion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            results = root / "results"
            results.mkdir()
            (results / "report.md").write_text(
                "A substantive scientific explanation.\n", encoding="utf-8",
            )
            config = root / "judge_config.json"
            config.write_text(json.dumps({
                "task_context": "Judge scientific value.",
                "text_deliverables": [
                    {"label": "report", "tag": "report", "path": "report.md"},
                ],
                "figure_files": ["plot.png"],
                "figure_dir": "figures",
            }), encoding="utf-8")
            rubric = root / "rubric.json"
            rubric.write_text(json.dumps({"rubrics": [
                {
                    "id": 1, "category": "Scientific Correctness", "weight": 5,
                    "criterion": "Explains the governing mechanism.",
                    "grader_inputs": ["report.md"],
                },
                {
                    "id": 2, "category": "Communication", "weight": 3,
                    "criterion": "The figure presents the mechanism correctly.",
                    "grader_inputs": ["./figures/plot.png"],
                },
            ]}), encoding="utf-8")
            result_file = root / "result.json"
            response = json.dumps({
                "criteria_results": [
                    {"id": 1, "verdict": "PASS", "explanation": "present"},
                ],
            })
            argv = [
                "llm_judge.py",
                "--results-dir", str(results),
                "--config", str(config),
                "--rubric", str(rubric),
                "--result-file", str(result_file),
            ]
            with (
                mock.patch.object(self.judge, "call_anthropic", return_value=(response, "end_turn")) as call,
                mock.patch.object(sys, "argv", argv),
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.judge.main()

            result = json.loads(result_file.read_text(encoding="utf-8"))
            self.assertEqual(0.625, result["score_fraction"])
            self.assertEqual(5.0, result["total_score"])
            self.assertEqual(8.0, result["max_score"])
            self.assertTrue(result["scores"]["1"]["pass"])
            self.assertFalse(result["scores"]["2"]["pass"])
            self.assertEqual(
                [{"path": "figures/plot.png", "reason": "missing"}],
                result["scores"]["2"]["forced_by_artifact_preflight"],
            )
            self.assertFalse(result["artifact_preflight"]["passed"])
            self.assertEqual(
                "anthropic_per_criterion_with_artifact_failures", result["mode"],
            )
            prompt, figures, _events = call.call_args.args
            self.assertIn('"id": 1', prompt)
            self.assertNotIn('"id": 2', prompt)
            self.assertEqual("text", figures[0]["type"])
            self.assertIn("UNAVAILABLE", figures[0]["text"])

    def test_failed_artifacts_are_not_read_during_partial_grading(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            results = root / "results"
            results.mkdir()
            (results / "report.md").write_text(
                "A safe scientific explanation.\n", encoding="utf-8",
            )
            outside_answer = root / "outside-answer.json"
            outside_answer.write_text(
                '{"payload":"TOP_SECRET_PAYLOAD"}\n', encoding="utf-8",
            )
            (results / "answer.json").symlink_to(outside_answer)
            outside_code = root / "outside-code"
            outside_code.mkdir()
            (outside_code / "secret_unlisted_name.py").write_text(
                "TOP_SECRET_CODE = True\n", encoding="utf-8",
            )
            (results / "code").symlink_to(outside_code, target_is_directory=True)

            config = root / "judge_config.json"
            config.write_text(json.dumps({
                "task_context": "Judge scientific value.",
                "text_deliverables": [
                    {"label": "report", "tag": "report", "path": "report.md"},
                    {"label": "answer", "tag": "answer", "path": "./answer.json"},
                    {
                        "label": "code", "tag": "code", "code_dir": "./code",
                        "required_files": ["main.py"], "max_files": 3,
                    },
                ],
                "figure_files": [],
                "figure_dir": "figures",
            }), encoding="utf-8")
            rubric = root / "rubric.json"
            rubric.write_text(json.dumps({"rubrics": [
                {
                    "id": 1, "category": "Scientific Correctness", "weight": 5,
                    "criterion": "Explains the governing mechanism.",
                    "grader_inputs": ["report.md"],
                },
                {
                    "id": 2, "category": "Scientific Correctness", "weight": 3,
                    "criterion": "Interprets the structured answer.",
                    "grader_inputs": ["answer.json"],
                },
                {
                    "id": 3, "category": "Reproducibility", "weight": 4,
                    "criterion": "Implements the analysis.",
                    "grader_inputs": ["code/"],
                },
            ]}), encoding="utf-8")
            response = json.dumps({
                "criteria_results": [
                    {"id": 1, "verdict": "PASS", "explanation": "present"},
                ],
            })
            result_file = root / "result.json"
            argv = [
                "llm_judge.py", "--results-dir", str(results),
                "--config", str(config), "--rubric", str(rubric),
                "--result-file", str(result_file),
            ]
            with (
                mock.patch.object(self.judge, "call_anthropic", return_value=(response, "end_turn")) as call,
                mock.patch.object(sys, "argv", argv),
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.judge.main()

            prompt, _figures, _events = call.call_args.args
            self.assertNotIn("TOP_SECRET_PAYLOAD", prompt)
            self.assertNotIn("TOP_SECRET_CODE", prompt)
            self.assertNotIn("secret_unlisted_name.py", prompt)
            self.assertIn("answer.json is UNAVAILABLE", prompt)
            self.assertIn("code is UNAVAILABLE", prompt)
            result = json.loads(result_file.read_text(encoding="utf-8"))
            self.assertEqual(0.4167, result["score_fraction"])
            self.assertTrue(result["scores"]["1"]["pass"])
            self.assertFalse(result["scores"]["2"]["pass"])
            self.assertFalse(result["scores"]["3"]["pass"])

    def test_malformed_rubric_fails_as_setup_before_artifact_preflight(self) -> None:
        judge_path = (
            ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/llm_judge.py"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            results = root / "results"
            results.mkdir()
            config = root / "judge_config.json"
            config.write_text(json.dumps({
                "task_context": "Judge scientific value.",
                "text_deliverables": [
                    {"label": "report", "tag": "report", "path": "report.md"},
                ],
                "figure_files": [], "figure_dir": "figures",
            }), encoding="utf-8")
            rubric = root / "rubric.json"
            rubric.write_text('{"rubrics":[{"weight":5}]}', encoding="utf-8")
            result_file = root / "result.json"
            proc = subprocess.run([
                sys.executable, str(judge_path), "--results-dir", str(results),
                "--config", str(config), "--rubric", str(rubric),
                "--result-file", str(result_file),
            ], capture_output=True, text=True, check=False)
            self.assertEqual(1, proc.returncode)
            result = json.loads(result_file.read_text(encoding="utf-8"))
            self.assertEqual("judge_unavailable_fail_closed", result["mode"])
            self.assertIn("rubric.json invalid", result["error"])

    def test_required_code_files_are_shown_before_globbed_extras(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            code.mkdir()
            (code / "a_extra.py").write_text("EXTRA = 1\n", encoding="utf-8")
            (code / "z_required.py").write_text("REQUIRED = 1\n", encoding="utf-8")
            body = self.judge._read_code_dir(
                root, code, 10_000, 1, ("**/*.py",), ("z_required.py",), [],
            )
            self.assertIn("z_required.py", body)
            self.assertIn("REQUIRED = 1", body)
            self.assertNotIn("EXTRA = 1", body)

    def test_code_reader_skips_empty_and_symlinked_extra_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            code.mkdir()
            (root / "secret.py").write_text("SECRET = 99\n", encoding="utf-8")
            (code / "a_empty.py").write_text("", encoding="utf-8")
            (code / "b_leak.py").symlink_to(root / "secret.py")
            (code / "z_valid.py").write_text("VALID = 1\n", encoding="utf-8")
            events: list[str] = []
            body = self.judge._read_code_dir(
                root, code, 10_000, 1, ("**/*.py",), (), events,
            )
            self.assertIn("z_valid.py", body)
            self.assertIn("VALID = 1", body)
            self.assertNotIn("SECRET = 99", body)
            self.assertTrue(any("skipped (symlink)" in event for event in events))

    def test_code_glob_does_not_follow_literal_prefix_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            outside = root / "outside"
            code.mkdir()
            outside.mkdir()
            (outside / "secret.py").write_text("SECRET = 99\n", encoding="utf-8")
            (code / "src").symlink_to(outside, target_is_directory=True)
            candidates = self.judge._bounded_code_candidates(
                code, ("src/**/*.py",),
            )
            self.assertEqual([], candidates)

    def test_code_glob_does_not_follow_wildcard_prefix_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            outside = root / "outside"
            (code / "real/nested").mkdir(parents=True)
            outside.mkdir()
            (code / "real/nested/valid.py").write_text("VALID = 1\n", encoding="utf-8")
            (outside / "secret.py").write_text("SECRET = 99\n", encoding="utf-8")
            (code / "linked").symlink_to(outside, target_is_directory=True)
            candidates = self.judge._bounded_code_candidates(
                code, ("*/**/*.py",),
            )
            self.assertEqual(
                ["real/nested/valid.py"],
                [path.relative_to(code).as_posix() for path in candidates],
            )

    def test_runtime_loader_rejects_escaping_code_glob(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "judge_config.json"
            config.write_text(json.dumps({
                "task_context": "Judge science.",
                "text_deliverables": [{
                    "label": "code", "tag": "code", "code_dir": "code",
                    "required_files": [], "globs": ["../*.py"],
                }],
                "figure_files": [],
                "figure_dir": "figures",
            }), encoding="utf-8")
            with self.assertRaises(self.judge.ConfigError):
                self.judge.load_config(config)

            malformed = json.loads(config.read_text(encoding="utf-8"))
            malformed["text_deliverables"][0]["globs"] = ["**/*.py"]
            malformed["text_deliverables"][0]["max_files"] = True
            config.write_text(json.dumps(malformed), encoding="utf-8")
            with self.assertRaises(self.judge.ConfigError):
                self.judge.load_config(config)

            malformed["text_deliverables"][0]["max_files"] = 8
            malformed["text_deliverables"][0]["globs"] = ["**.py"]
            config.write_text(json.dumps(malformed), encoding="utf-8")
            with self.assertRaises(self.judge.ConfigError):
                self.judge.load_config(config)

            for directory_only in ("**", "src/**", "*/"):
                with self.subTest(directory_only_glob=directory_only):
                    malformed["text_deliverables"][0]["globs"] = [directory_only]
                    config.write_text(json.dumps(malformed), encoding="utf-8")
                    with self.assertRaises(self.judge.ConfigError):
                        self.judge.load_config(config)

            for unsafe in ("bad\x00path", "C:drive", "../escape", "link\\name"):
                with self.subTest(exact_path=unsafe):
                    self.assertFalse(self.judge._safe_relative_exact(unsafe))

    def test_preflight_rejects_malformed_required_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "answer.json").write_text("{bad", encoding="utf-8")
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[{
                    "label": "answer", "tag": "answer", "path": "answer.json",
                }],
                figure_files=[],
            )
            self.assertEqual(
                [{"path": "answer.json", "reason": "invalid JSON"}],
                self.judge.required_artifact_failures(cfg, root),
            )

    def test_preflight_rejects_deep_and_json_lines_serialization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "deep.geojson").write_text(
                "[" * 10_000 + "0" + "]" * 10_000, encoding="utf-8"
            )
            (root / "records.jsonl").write_text('{"ok":1}\n{bad\n', encoding="utf-8")
            with gzip.open(root / "records.ndjson.gz", "wt", encoding="utf-8") as handle:
                handle.write('{"ok":1}\n{bad\n')
            (root / "corrupt.jsonl.gz").write_bytes(
                bytes.fromhex("1f8b0800000000000003ffffffff0000000000000000")
            )
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[
                    {"label": name, "tag": f"item{index}", "path": name}
                    for index, name in enumerate(
                        (
                            "deep.geojson", "records.jsonl", "records.ndjson.gz",
                            "corrupt.jsonl.gz",
                        )
                    )
                ],
                figure_files=[],
            )
            self.assertEqual(
                [
                    {"path": "deep.geojson", "reason": "invalid JSON"},
                    {"path": "records.jsonl", "reason": "invalid JSON"},
                    {"path": "records.ndjson.gz", "reason": "invalid JSON"},
                    {"path": "corrupt.jsonl.gz", "reason": "invalid JSON"},
                ],
                self.judge.required_artifact_failures(cfg, root),
            )

    def test_preflight_rejects_nonstandard_numbers_and_huge_integers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "nan.json").write_text('{"value":NaN}', encoding="utf-8")
            (root / "infinity.jsonl").write_text(
                '{"value":Infinity}\n', encoding="utf-8",
            )
            (root / "huge.json").write_text(
                '{"value":' + "9" * 5_000 + "}", encoding="utf-8",
            )
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[
                    {"label": name, "tag": f"item{index}", "path": name}
                    for index, name in enumerate(
                        ("nan.json", "infinity.jsonl", "huge.json")
                    )
                ],
                figure_files=[],
            )
            self.assertEqual(
                [
                    {"path": "nan.json", "reason": "invalid JSON"},
                    {"path": "infinity.jsonl", "reason": "invalid JSON"},
                    {"path": "huge.json", "reason": "invalid JSON"},
                ],
                self.judge.required_artifact_failures(cfg, root),
            )

    def test_preflight_limits_plain_and_gzip_expanded_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "report.md").write_bytes(b"x" * 513)
            with gzip.open(root / "records.jsonl.gz", "wb") as handle:
                handle.write(b'{"value":"' + b"x" * 256 + b'"}\n')
            (root / "stored.jsonl.gz").write_bytes(gzip.compress(bytes(range(256))))
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[
                    {"label": "report", "tag": "report", "path": "report.md"},
                    {
                        "label": "records", "tag": "records",
                        "path": "records.jsonl.gz",
                    },
                    {
                        "label": "stored", "tag": "stored",
                        "path": "stored.jsonl.gz",
                    },
                ],
                figure_files=[],
            )
            with (
                mock.patch.object(self.judge, "_MAX_REQUIRED_ARTIFACT_BYTES", 512),
                mock.patch.object(self.judge, "_MAX_GZIP_COMPRESSED_BYTES", 128),
                mock.patch.object(self.judge, "_MAX_JSONL_TOTAL_BYTES", 64),
            ):
                self.assertEqual(
                    [
                        {"path": "report.md", "reason": "too large"},
                        {"path": "records.jsonl.gz", "reason": "too large"},
                        {"path": "stored.jsonl.gz", "reason": "too large"},
                    ],
                    self.judge.required_artifact_failures(cfg, root),
                )

    def test_preflight_caps_json_documents_and_individual_jsonl_records(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            document = '{"value":"' + "x" * 128 + '"}'
            record = b'{"value":"' + b"x" * 128 + b'"}\n'
            (root / "large.json").write_text(document, encoding="utf-8")
            (root / "large.jsonl").write_bytes(record)
            with gzip.open(root / "large.jsonl.gz", "wb") as handle:
                handle.write(record)
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[
                    {"label": name, "tag": f"item{index}", "path": name}
                    for index, name in enumerate(
                        ("large.json", "large.jsonl", "large.jsonl.gz")
                    )
                ],
                figure_files=[],
            )
            with (
                mock.patch.object(self.judge, "_MAX_JSON_DOCUMENT_BYTES", 64),
                mock.patch.object(self.judge, "_MAX_JSONL_RECORD_BYTES", 64),
                mock.patch.object(self.judge, "_MAX_JSONL_TOTAL_BYTES", 512),
            ):
                self.assertEqual(
                    [
                        {"path": "large.json", "reason": "too large"},
                        {"path": "large.jsonl", "reason": "too large"},
                        {"path": "large.jsonl.gz", "reason": "too large"},
                    ],
                    self.judge.required_artifact_failures(cfg, root),
                )

    def test_preflight_classifies_json_memory_error_as_agent_owned(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "answer.json").write_text('{"value":1}', encoding="utf-8")
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[{
                    "label": "answer", "tag": "answer", "path": "answer.json",
                }],
                figure_files=[],
            )
            with mock.patch.object(
                self.judge, "_strict_json_loads", side_effect=MemoryError,
            ):
                self.assertEqual(
                    [{"path": "answer.json", "reason": "too large"}],
                    self.judge.required_artifact_failures(cfg, root),
                )

    def test_preflight_rejects_excessive_code_tree_before_globbing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            code.mkdir()
            for index in range(4):
                (code / f"file_{index}.py").write_text("x = 1\n", encoding="utf-8")
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[{
                    "label": "code", "tag": "code", "code_dir": "code",
                    "required_files": [], "max_files": 1,
                    "globs": ["**/*.py"],
                }],
                figure_files=[],
            )
            with mock.patch.object(self.judge, "_MAX_CODE_TREE_ENTRIES", 3):
                self.assertEqual(
                    [{
                        "path": "code",
                        "reason": "contains too many entries (limit 3)",
                    }],
                    self.judge.required_artifact_failures(cfg, root),
                )

    def test_code_reader_bounds_dropped_filename_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = root / "code"
            code.mkdir()
            for index in range(10):
                (code / f"file_{index}.py").write_text("x = 1\n", encoding="utf-8")
            events: list[str] = []
            with mock.patch.object(self.judge, "_MAX_DIAGNOSTIC_PATHS", 2):
                body = self.judge._read_code_dir(
                    root, code, 10_000, 1, ("**/*.py",), (), events,
                )
            self.assertIn("... and 7 more", body)
            self.assertIn("... and 7 more", events[-1])
            self.assertNotIn("file_9.py", body)

    def test_preflight_requires_a_decodable_png_figure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            figures = root / "figures"
            figures.mkdir()
            figure = figures / "plot.png"
            _write_valid_png(figure)
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[{
                    "label": "report", "tag": "report", "path": "report.md",
                }],
                figure_files=[{"name": "plot.png", "label": None}],
            )
            (root / "report.md").write_text("report\n", encoding="utf-8")
            self.assertEqual([], self.judge.required_artifact_failures(cfg, root))

            figure.write_bytes(b"\x89PNG\r\n\x1a\nnot-decodable")
            failures = self.judge.required_artifact_failures(cfg, root)
            self.assertEqual(
                [{"path": "figures/plot.png", "reason": "invalid PNG"}],
                failures,
            )
            blocks = self.judge.figure_blocks(cfg, root, [], failures)
            self.assertEqual(1, len(blocks))
            self.assertEqual("text", blocks[0]["type"])
            self.assertIn("UNAVAILABLE", blocks[0]["text"])

    def test_figure_attachment_read_stays_bounded_after_preflight(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            figures = root / "figures"
            figures.mkdir()
            _write_valid_png(figures / "plot.png")
            cfg = self.judge.JudgeConfig(
                task_context="Judge science.",
                text_deliverables=[],
                figure_files=[{"name": "plot.png", "label": None}],
            )
            events: list[str] = []
            with mock.patch.object(self.judge, "_MAX_REQUIRED_ARTIFACT_BYTES", 8):
                blocks = self.judge.figure_blocks(cfg, root, events)
            self.assertEqual(1, len(blocks))
            self.assertEqual("text", blocks[0]["type"])
            self.assertIn("UNAVAILABLE", blocks[0]["text"])
            self.assertIn("too large", events[0])

    def test_runtime_rubric_loader_rejects_non_integer_or_non_finite_weights(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rubric = Path(td) / "rubric.json"
            for raw_weight in ("NaN", "1e400", "1.5", "6"):
                with self.subTest(weight=raw_weight):
                    rubric.write_text(
                        '{"rubrics":[{"id":1,"category":"Scientific Correctness",'
                        '"weight":' + raw_weight + ',"criterion":"Valid science"}]}',
                        encoding="utf-8",
                    )
                    with self.assertRaises(self.judge.RubricError):
                        self.judge.load_rubric(rubric)

    def test_runtime_rubric_inputs_must_match_judge_config(self) -> None:
        cfg = self.judge.JudgeConfig(
            task_context="Judge science.",
            text_deliverables=[
                {"path": "report.md"},
                {"code_dir": "code"},
                {"path": "/logs/agent/trajectory.json", "optional": True},
            ],
            figure_files=[{"name": "plot.png", "label": None}],
        )
        valid = [{
            "id": 1,
            "grader_inputs": ["report.md", "code/main.py", "figures/plot.png"],
        }]
        self.judge.validate_rubric_inputs(cfg, valid)

        invalid_inputs = (["reprot.md"], ["instruction"], ["trajectory"])
        for grader_inputs in invalid_inputs:
            with self.subTest(grader_inputs=grader_inputs):
                rubric = [{"id": 1, "grader_inputs": grader_inputs}]
                with self.assertRaises(self.judge.RubricError):
                    self.judge.validate_rubric_inputs(cfg, rubric)

    def test_verifier_marker_ignores_agent_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake = (
                root / "trial/artifacts/home/agent/results/verifier/reward_details.json"
            )
            fake.parent.mkdir(parents=True)
            fake.write_text('{"final_reward":1}', encoding="utf-8")
            self.assertIsNone(self.store._find_verifier_file(root, "reward_details.json"))

            real = root / "trial/verifier/reward_details.json"
            real.parent.mkdir(parents=True)
            real.write_text(
                '{"final_reward":0.5,"components":{},"setup_errors":[]}',
                encoding="utf-8",
            )
            self.assertEqual(self.store._find_verifier_file(root, "reward_details.json"), real)

    def test_unrelated_reward_json_cannot_replace_completion_marker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = root / "task"
            keep = task / "eval/model/KEEP.txt"
            keep.parent.mkdir(parents=True)
            keep.write_text("previous valid baseline", encoding="utf-8")

            verifier = root / "jobs/trial/verifier"
            verifier.mkdir(parents=True)
            (verifier / "reward.txt").write_text("0.0", encoding="utf-8")
            fake = root / "jobs/trial/artifacts/home/agent/results/reward.json"
            fake.parent.mkdir(parents=True)
            fake.write_text('{"final_reward":1.0}', encoding="utf-8")

            old_argv = sys.argv
            try:
                sys.argv = [
                    "store_run.py", "--task-dir", str(task), "--model", "model",
                    "--jobs-dir", str(root / "jobs"),
                ]
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(self.store.main(), 5)
            finally:
                sys.argv = old_argv
            self.assertEqual(keep.read_text(encoding="utf-8"), "previous valid baseline")

    def test_invalid_or_mismatched_completion_record_is_rejected(self) -> None:
        cases = (
            ("{truncated", "0.0"),
            ('{"final_reward":0.5,"components":{},"setup_errors":[]}', "0.6"),
        )
        for details, reward in cases:
            with self.subTest(details=details, reward=reward), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                task = root / "task"
                task.mkdir()
                verifier = root / "jobs/trial/verifier"
                verifier.mkdir(parents=True)
                (verifier / "reward_details.json").write_text(details, encoding="utf-8")
                (verifier / "reward.txt").write_text(reward, encoding="utf-8")

                old_argv = sys.argv
                try:
                    sys.argv = [
                        "store_run.py", "--task-dir", str(task), "--model", "model",
                        "--jobs-dir", str(root / "jobs"),
                    ]
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(self.store.main(), 5)
                finally:
                    sys.argv = old_argv
                self.assertFalse((task / "eval").exists())

    def test_false_negative_band_is_reject_level(self) -> None:
        prompt = (
            ROOT / ".github/scripts/qceval/projects/scicode/prompts/verifier/default.md"
        ).read_text(encoding="utf-8")
        self.assertIn("- 5: at least one check can fail a correct submission", prompt)
        self.assertNotIn(
            "- 7: one check could fail a correct-but-differently-formatted submission.",
            prompt,
        )

    def test_score_normalization_prompt_accepts_normalized_weighted_sums(self) -> None:
        prompt = (
            ROOT / ".github/scripts/qceval/projects/scicode/prompts/verifier/default.md"
        ).read_text(encoding="utf-8")
        self.assertIn("## Eleven quality dimensions", prompt)
        self.assertIn("critical dimensions are **A, D, J, K, L**", prompt)
        self.assertIn("those relative weights do not need to sum to 1 in source", prompt)
        self.assertIn("the code proves the weights sum to 1", prompt)
        self.assertIn("Explicit unequal linear component weights are an intended idiom", prompt)
        self.assertIn("primary result carrying the largest share", prompt)
        self.assertIn("never require equal component weights", prompt)
        self.assertIn("nonlinear branch erases more than the failed component's declared share", prompt)
        self.assertIn("Caps are never allowed", prompt)
        self.assertNotIn(
            "a **sum of weights** never divided by the total weight",
            prompt,
        )
        self.assertIn("- 6: Normalization cannot be confirmed", prompt)
        self.assertNotIn("- 7: Normalization cannot be confirmed", prompt)

    def test_rubric_prompt_reserves_weight_for_scientific_value(self) -> None:
        prompt = (
            ROOT / ".github/scripts/qceval/projects/scicode/prompts/rubric/default.md"
        ).read_text(encoding="utf-8")
        layers = (
            ROOT / ".github/scripts/qceval/projects/scicode/layers/llm_judges.py"
        ).read_text(encoding="utf-8")
        self.assertIn("## Eleven quality dimensions", prompt)
        self.assertIn("### required_deliverable_coverage  *(critical)*", prompt)
        self.assertIn("preflight owns the exact required-file contract", prompt)
        self.assertIn("required PNG decodability", prompt)
        self.assertIn("over its verifier limit", prompt)
        self.assertIn("must not award points merely because a named artifact", prompt)
        self.assertIn("`literature_synthesis` uses a 0.20 programmatic / 0.80 judge split", prompt)
        self.assertIn('"required_deliverable_coverage"', layers)
        self.assertIn('"task_toml": ctx.task.toml_text', layers)

    def test_source_judges_receive_an_explicit_evaluation_date(self) -> None:
        layer = (
            ROOT / ".github/scripts/qceval/projects/scicode/layers/llm_judges.py"
        ).read_text(encoding="utf-8")
        paper = (
            ROOT / ".github/scripts/qceval/projects/scicode/prompts/sourcing/paper.md"
        ).read_text(encoding="utf-8")
        recency = (
            ROOT
            / ".github/scripts/qceval/projects/scicode/prompts/sourcing/paper_recency.md"
        ).read_text(encoding="utf-8")
        self.assertIn('"evaluation_date": _evaluation_date_utc()', layer)
        self.assertIn("<evaluation_date>", paper)
        self.assertIn("<evaluation_date>", recency)

    def test_aggregate_workflow_fails_for_a_blocking_rendered_verdict(self) -> None:
        workflow = (ROOT / ".github/workflows/qc-aggregate.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("expected exactly one", workflow)
        self.assertIn("renderer produced invalid gate marker", workflow)
        self.assertIn("trusted gate marker is not the final report line", workflow)
        self.assertIn('[ "$GATE" = "REJECT" ]', workflow)
        self.assertIn('[ "$GATE" = "ERROR" ]', workflow)
        self.assertIn("aggregate QC found blocking issues", workflow)
        self.assertIn("statuses: write", workflow)
        self.assertIn('repos/$REPO/statuses/$HEAD_SHA', workflow)
        self.assertIn('-f context="QC Aggregate"', workflow)
        self.assertIn("--expect static,llm,docker", workflow)
        self.assertIn(
            'gh run download "$RUN_ID" --repo "$REPO" --name pr-context', workflow
        )
        self.assertIn("SOURCE_SHA=$(jq -r '.head_sha // empty'", workflow)
        self.assertIn('[ "$CONTEXT_RUN_ID" != "$RUN_ID" ]', workflow)
        self.assertNotIn("${{ github.event.workflow_run.head_sha }}", workflow)
        self.assertIn('SOURCE_SHA" != "$CURRENT_SHA', workflow)
        self.assertIn("refusing pending downgrade", workflow)
        self.assertIn("Fail a current PR head that the trigger did not evaluate", workflow)
        self.assertIn("QC trigger is stale for this PR revision", workflow)
        self.assertIn("steps.stale.outputs.status_published != 'true'", workflow)
        self.assertIn("base_sha: ${{ steps.pr.outputs.base_sha }}", workflow)
        self.assertIn("BASE_SHA=$(jq -r '.base_sha // empty'", workflow)
        self.assertIn("git diff --name-only --diff-filter=ACMRT", workflow)
        self.assertIn('"$BASE_SHA...$CURRENT_SHA"', workflow)
        self.assertIn('[ "$TASK_COUNT" -ne 1 ]', workflow)
        self.assertNotIn('gh pr diff "$PR"', workflow)
        self.assertNotIn('pulls/$PR/files?per_page=', workflow)
        self.assertIn(
            'HEAD_SHA=$(gh api "repos/$REPO/pulls/$PR" --jq \'.head.sha\'',
            workflow,
        )

        auto = (ROOT / ".github/workflows/auto-qc.yml").read_text(encoding="utf-8")
        self.assertIn("MARKER_COUNT=", workflow)
        self.assertIn("expected exactly one", workflow)
        self.assertIn("APPROVE|NEEDS_REVIEW|REJECT|ERROR", workflow)
        self.assertIn("trusted gate marker is not the final report line", workflow)
        # Auto QC delegates the same fail-closed checks to the renderer instead of
        # maintaining a second shell parser. SKIPPED is never a canonical gate result.
        self.assertIn("--check-gate /tmp/summary.md", auto)
        self.assertNotIn("!tasks/**/eval/**", auto)

    def test_workflow_chain_uses_immutable_pr_context_not_workflow_run_head(self) -> None:
        auto = (ROOT / ".github/workflows/auto-qc.yml").read_text(encoding="utf-8")
        baseline = (ROOT / ".github/workflows/eval-baseline.yml").read_text(
            encoding="utf-8"
        )
        aggregate = (ROOT / ".github/workflows/qc-aggregate.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("name: pr-context", auto)
        self.assertIn("source_run_id: $run", auto)
        self.assertIn('gh run download "$RUN_ID" --repo "$REPO" --name pr-context', baseline)
        self.assertIn('[ "$SOURCE_RUN" = "$RUN_ID" ]', baseline)
        self.assertIn("auto_qc_run_id: $auto_run", baseline)
        self.assertIn("AUTO_QC_RUN_ID: ${{ needs.resolve.outputs.auto_qc_run_id }}", aggregate)
        self.assertNotIn("${{ github.event.workflow_run.head_sha }}", baseline)
        self.assertNotIn("${{ github.event.workflow_run.head_sha }}", aggregate)
        self.assertNotIn("LATEST_AUTOQC_SHA", baseline)

    def test_eval_propagation_accepts_only_this_runs_task_eval_commits(self) -> None:
        workflow = (ROOT / ".github/workflows/eval-baseline.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn('git diff --name-only "$PRE_SHA" "$CURRENT_SHA" -- "$TASK"', workflow)
        self.assertIn('git rev-list "$PRE_SHA..$CURRENT_SHA" -- "$TASK"', workflow)
        self.assertIn(
            "Generated by eval-baseline workflow run $THIS_RUN_ID", workflow
        )
        self.assertIn("needs.detect-eligible.outputs.fresh == 'true'", workflow)

    def test_human_edited_eval_cell_is_never_treated_as_current(self) -> None:
        workflow = (ROOT / ".github/workflows/eval-baseline.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("BEST_SCORE=-1", workflow)
        self.assertIn("CELL_RUN_ID=$(git show", workflow)
        self.assertIn("Generated by eval-baseline workflow run", workflow)
        self.assertIn('CELL_AUTHOR" != "github-actions[bot]', workflow)
        self.assertIn('CELL_COMMITTER" != "github-actions[bot]', workflow)
        self.assertIn('actions/runs/$CELL_RUN_ID', workflow)
        self.assertIn('Eval Baseline|workflow_run|completed', workflow)

    def test_programmatic_checker_must_be_fully_visible_to_verifier(self) -> None:
        layer = (
            ROOT / ".github/scripts/qceval/projects/scicode/layers/llm_judges.py"
        ).read_text(encoding="utf-8")
        self.assertIn("_MAX_PROGRAMMATIC_CHECKER_BYTES = 128_000", layer)
        self.assertIn(
            'text_limits={"check_programmatic": _MAX_PROGRAMMATIC_CHECKER_BYTES}',
            layer,
        )
        self.assertIn(
            'text_limits={"tests": _MAX_PROGRAMMATIC_CHECKER_BYTES}', layer,
        )
        self.assertIn("check_programmatic_fully_visible", layer)
        self.assertNotIn(
            '(ctx.task.text(f"tests/{name}") or "")[:50000]', layer
        )

    def test_common_harness_rejects_invalid_component_scores(self) -> None:
        template = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        )
        invalid_values = (
            "not-a-number",
            True,
            None,
            float("nan"),
            float("inf"),
            float("-inf"),
            -0.01,
            1.01,
        )
        for bad in invalid_values:
            with self.subTest(component="programmatic", value=bad):
                reward, details = self._run_test_sh_aggregation(
                    template, programmatic=bad, llm_judge=0.5
                )
                self.assertEqual(reward, 0.15)
                self.assertEqual(details["components"]["programmatic"]["score"], 0.0)
                self.assertTrue(
                    any("check_programmatic: score" in e for e in details["setup_errors"])
                )

            with self.subTest(component="llm_judge", value=bad):
                reward, details = self._run_test_sh_aggregation(
                    template, programmatic=0.5, llm_judge=bad
                )
                self.assertEqual(reward, 0.35)
                self.assertEqual(details["components"]["llm_judge"]["score"], 0.0)
                self.assertTrue(
                    any("llm_judge: score_fraction" in e for e in details["setup_errors"])
                )

    def test_literature_harness_rejects_invalid_judge_scores(self) -> None:
        template = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        )
        invalid_values = (
            "not-a-number",
            False,
            None,
            float("nan"),
            float("inf"),
            float("-inf"),
            -0.01,
            1.01,
        )
        for bad in invalid_values:
            with self.subTest(value=bad):
                reward, details = self._run_test_sh_aggregation(
                    template, programmatic=1.0, llm_judge=bad,
                    task_type="literature_synthesis",
                )
                self.assertEqual(reward, 0.2)
                self.assertEqual(details["components"]["llm_judge"]["score"], 0.0)
                self.assertTrue(
                    any("llm_judge: score_fraction" in e for e in details["setup_errors"])
                )

    def test_harness_accepts_valid_bounded_component_scores(self) -> None:
        common = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        )
        reward, details = self._run_test_sh_aggregation(
            common, programmatic=0.25, llm_judge=0.75
        )
        self.assertEqual(reward, 0.4)
        self.assertEqual(details["setup_errors"], [])

        reward, details = self._run_test_sh_aggregation(
            common, programmatic=1.0, llm_judge=1.0,
            task_type="literature_synthesis",
        )
        self.assertEqual(reward, 1.0)
        self.assertEqual(details["setup_errors"], [])

    def test_common_harness_applies_every_task_type_split(self) -> None:
        common = (
            ROOT
            / ".agents/skills/sci-agent-task-writer/templates/_common/tests/test.sh"
        )
        expected_weights = {
            "code_generation": (0.70, 0.30),
            "error_diagnosis": (0.65, 0.35),
            "tool_orchestration": (0.55, 0.45),
            "end_to_end_analysis": (0.50, 0.50),
            "hypothesis_validation": (0.50, 0.50),
            "result_interpretation": (0.45, 0.55),
            "literature_synthesis": (0.20, 0.80),
        }

        for task_type, (programmatic_weight, judge_weight) in expected_weights.items():
            with self.subTest(task_type=task_type):
                reward, details = self._run_test_sh_aggregation(
                    common,
                    programmatic=0.8,
                    llm_judge=0.2,
                    task_type=task_type,
                )
                self.assertEqual(
                    reward,
                    round(0.8 * programmatic_weight + 0.2 * judge_weight, 4),
                )
                self.assertEqual(
                    details["components"]["programmatic"]["weight"],
                    programmatic_weight,
                )
                self.assertEqual(
                    details["components"]["llm_judge"]["weight"],
                    judge_weight,
                )
                self.assertEqual(details["setup_errors"], [])

    def test_failing_judge_preserves_structured_error_for_attribution(self) -> None:
        details = self._run_common_harness_with_judge_error(
            "429 rate limit: temporarily unavailable"
        )
        self.assertEqual(
            "429 rate limit: temporarily unavailable",
            details["llm_judge_details"]["error"],
        )
        self.assertTrue(
            any(
                error.startswith("llm_judge:") and "429 rate limit" in error
                for error in details["setup_errors"]
            )
        )

    def test_workflows_gate_on_canonical_blocking_verdicts(self) -> None:
        workflow = (ROOT / ".github/workflows/qc-aggregate.yml").read_text(encoding="utf-8")
        render = workflow.index("Render and post the sticky comment")
        publish = workflow.index('repos/$REPO/statuses/$HEAD_SHA', render)
        block = workflow.index("aggregate QC found blocking issues", publish)
        self.assertLess(render, publish)
        self.assertLess(publish, block)
        self.assertIn("--expect static,llm,docker", workflow[render:publish])
        self.assertIn("<!-- gate:", workflow[render:publish])

        auto = (ROOT / ".github/workflows/auto-qc.yml").read_text(encoding="utf-8")
        self.assertIn("render_report.py --check-gate /tmp/summary.md", auto)
        unique_qc_dir = (
            "${{ runner.temp }}/qceval-${{ github.run_id }}-${{ github.run_attempt }}"
        )
        self.assertIn(unique_qc_dir, auto)
        self.assertNotIn("path: /tmp/qc", auto)
        self.assertIn(unique_qc_dir, workflow)
        self.assertNotIn("ARGS=(/tmp/qc", workflow)

        cases = {
            "<!-- gate:APPROVE -->": 0,
            "<!-- gate:NEEDS_REVIEW -->": 0,
            "<!-- gate:REJECT -->": 1,
            "<!-- gate:ERROR -->": 1,
            "<!-- gate:BOGUS -->": 1,
            "": 1,
            "<!-- gate:APPROVE -->\n<!-- gate:REJECT -->": 1,
            "<!-- gate:APPROVE -->\ntrailing text": 1,
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self.renderer._check_gate(body), expected)

    def test_renderer_uses_canonical_blocking_verdict_for_gate(self) -> None:
        artifact = {
            "verdict": "APPROVE",
            "results": [{
                "layer_name": "source_suitability",
                "phase": "llm",
                "verdict": "ERROR",
                "error": "advisory source lookup failed",
                "checks": [],
            }],
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "llm.json").write_text(json.dumps(artifact), encoding="utf-8")
            old_argv = sys.argv
            output = io.StringIO()
            try:
                sys.argv = [
                    "render_report.py", str(root), "tasks/example",
                    "--expect", "llm", "--pending", "eval",
                ]
                with contextlib.redirect_stdout(output):
                    self.assertEqual(self.renderer.main(), 0)
            finally:
                sys.argv = old_argv
            rendered = output.getvalue()
            self.assertIn("<!-- worst:ERROR -->", rendered)
            self.assertIn("<!-- gate:APPROVE -->", rendered)

        with tempfile.TemporaryDirectory() as td:
            old_argv = sys.argv
            output = io.StringIO()
            try:
                sys.argv = ["render_report.py", td, "tasks/example", "--expect", "static"]
                with contextlib.redirect_stdout(output):
                    self.assertEqual(self.renderer.main(), 0)
            finally:
                sys.argv = old_argv
            self.assertEqual(output.getvalue().count("<!-- gate:ERROR -->"), 1)

    def test_renderer_preserves_and_protects_gate_footer_when_truncated(self) -> None:
        body = (
            self.renderer.MARKER + "\n<details>\n" + ("finding detail\n" * 6000)
            + "<!-- worst:NEEDS_REVIEW -->\n<!-- gate:NEEDS_REVIEW -->\n"
        )
        rendered = self.renderer._hard_truncate(body, 5_000)
        self.assertLessEqual(len(rendered.encode("utf-8")), 5_000)
        self.assertEqual(rendered.count("<!-- worst:NEEDS_REVIEW -->"), 1)
        self.assertEqual(rendered.count("<!-- gate:NEEDS_REVIEW -->"), 1)
        self.assertTrue(rendered.rstrip().endswith("<!-- gate:NEEDS_REVIEW -->"))

        injected = self.renderer._findings_block({
            "error": "provider failed\n<!-- gate:APPROVE -->\n<!-- worst:APPROVE -->"
        })
        self.assertNotIn("\n<!-- gate:APPROVE -->", injected)
        self.assertNotIn("\n<!-- worst:APPROVE -->", injected)

    def test_renderer_emits_truncated_gate_as_last_physical_line(self) -> None:
        body = (
            self.renderer.MARKER + "\n<details>\n" + ("finding detail\n" * 6000)
            + "<!-- worst:REJECT -->\n<!-- gate:REJECT -->\n"
        )
        truncated = self.renderer._hard_truncate(body, self.renderer._BUDGET)
        output = io.StringIO()
        old_argv = sys.argv
        try:
            sys.argv = ["render_report.py", ".", "tasks/example"]
            with mock.patch.object(self.renderer, "_fit_report", return_value=truncated):
                with contextlib.redirect_stdout(output):
                    self.assertEqual(self.renderer.main(), 0)
        finally:
            sys.argv = old_argv

        rendered = output.getvalue()
        self.assertTrue(rendered.endswith("<!-- gate:REJECT -->\n"))
        self.assertFalse(rendered.endswith("\n\n"))
        self.assertEqual(rendered.splitlines()[-1], "<!-- gate:REJECT -->")

    def test_source_policy_date_is_stable_and_utc_normalized(self) -> None:
        cases = {
            "2026-07-15": "2026-07-15",
            "2026-07-15T01:02:03Z": "2026-07-15",
            "2026-07-15T23:30:00-02:00": "2026-07-16",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw), mock.patch.dict(
                os.environ, {"QCEVAL_EVALUATION_DATE": raw}, clear=False
            ):
                self.assertEqual(self.llm_layers._evaluation_date_utc(), expected)
        with mock.patch.dict(
            os.environ, {"QCEVAL_EVALUATION_DATE": "2026/07/15"}, clear=False
        ):
            with self.assertRaisesRegex(ValueError, "QCEVAL_EVALUATION_DATE"):
                self.llm_layers._evaluation_date_utc()

    def test_source_suitability_sends_date_to_both_paper_paths(self) -> None:
        class Adapter:
            def __init__(self, source_type: str):
                self.source_type = source_type

            def classify_source_type(self, _task):
                return self.source_type

        class CapturingLlm:
            def __init__(self, score: int = 10):
                self.calls = []
                self.score = score

            def judge(self, system, user, documents=None):
                self.calls.append((system, user, documents))
                return [
                    types.SimpleNamespace(
                        id=dim, score=self.score, rationale="in policy",
                        samples=(self.score, self.score, self.score)
                    )
                    for dim in ("suitability", "novelty", "in_policy")
                ]

        with mock.patch.dict(
            os.environ, {"QCEVAL_EVALUATION_DATE": "2026-07-15"}, clear=False
        ):
            for source_type, recency_prompt in (("paper", False), ("expert", True)):
                with self.subTest(source_type=source_type), tempfile.TemporaryDirectory() as td:
                    task_dir = Path(td) / "task"
                    data = task_dir / "environment/data"
                    data.mkdir(parents=True)
                    (data / "paper.pdf").write_bytes(b"%PDF-test")
                    (task_dir / "instruction.md").write_text("Review the source", encoding="utf-8")
                    (task_dir / "README.md").write_text("source record", encoding="utf-8")
                    llm = CapturingLlm()
                    ctx = self.Context(
                        manifest=self.Manifest(),
                        project_dir=self.project_dir,
                        adapter=Adapter(source_type),
                        task=self.TaskBundle(task_dir),
                        llm=llm,
                    )
                    self.llm_layers.source_suitability(ctx)
                    dated_calls = [
                        call for call in llm.calls
                        if "<evaluation_date>\n2026-07-15\n</evaluation_date>" in call[1]
                    ]
                    self.assertTrue(dated_calls)
                    if recency_prompt:
                        self.assertTrue(any("date-checking ONE paper" in call[0]
                                            for call in dated_calls))

            # paper_recency.md declares 7 as the pass bar and 6 as review. The
            # supporting-paper call must implement that boundary, even though the
            # non-paper anchor's other source dimensions use pass_at=6.
            with tempfile.TemporaryDirectory() as td:
                task_dir = Path(td) / "task"
                data = task_dir / "environment/data"
                data.mkdir(parents=True)
                (data / "paper.pdf").write_bytes(b"%PDF-test")
                llm = CapturingLlm(score=6)
                ctx = self.Context(
                    manifest=self.Manifest(), project_dir=self.project_dir,
                    adapter=Adapter("expert"), task=self.TaskBundle(task_dir), llm=llm,
                )
                result = self.llm_layers.source_suitability(ctx)
                recency = next(c for c in result.checks
                               if c.name == "in_policy[paper.pdf]")
                self.assertFalse(recency.passed)
                self.assertEqual(result.verdict, "NEEDS_REVIEW")

    def test_source_prompts_bind_future_dates_to_evaluation_date(self) -> None:
        for rel in ("sourcing/paper.md", "sourcing/paper_recency.md"):
            with self.subTest(prompt=rel):
                prompt = (self.project_dir / "prompts" / rel).read_text(encoding="utf-8")
                prompt = " ".join(prompt.split())
                self.assertIn("`<evaluation_date>` is the sole current-date reference", prompt)
                self.assertIn("on or before `<evaluation_date>` is not future-dated", prompt)

        workflow = (ROOT / ".github/workflows/auto-qc.yml").read_text(encoding="utf-8")
        self.assertNotIn("QCEVAL_EVALUATION_DATE", workflow)
        self.assertNotIn("source-policy evaluation date", workflow)

    def test_verifier_prompt_keeps_execution_evidence_out_of_critical_coverage(self) -> None:
        prompt = (
            ROOT / ".github/scripts/qceval/projects/scicode/prompts/verifier/default.md"
        ).read_text(encoding="utf-8")
        self.assertIn("**Execution-evidence misclassification:**", prompt)
        self.assertIn("Keep A at 8-10 for the inspected deliverable", prompt)
        self.assertIn("process-probe defect under I\nat 5 or below", prompt)
        self.assertIn("If no checker touches a required output at all", prompt)
        self.assertIn("`literature_synthesis` has a narrow 0.20 programmatic share", prompt)
        self.assertIn(
            "restrict deterministic checks to genuinely computable structured outputs", prompt
        )
        self.assertIn(
            "For result interpretation, hypothesis validation, tool orchestration, "
            "and end-to-end analysis",
            prompt,
        )
        self.assertIn("For `literature_synthesis`", prompt)

    def test_literature_synthesis_requires_programmatic_checker(self) -> None:
        spec = self.validator.TYPE_SPECS["literature_synthesis"]
        with tempfile.TemporaryDirectory() as td:
            task_dir = Path(td)
            report = self.validator.Report()
            self.validator.check_required_files(
                task_dir, spec, "literature_synthesis", report
            )
            self.assertTrue(any(
                r["status"] == "FAIL" and "tests/check_programmatic.py is missing" in r["message"]
                for r in report.results
            ))

            checker = task_dir / "tests/check_programmatic.py"
            checker.parent.mkdir()
            checker.write_text("# required for this task type\n", encoding="utf-8")
            report = self.validator.Report()
            self.validator.check_required_files(
                task_dir, spec, "literature_synthesis", report
            )
            self.assertTrue(any(
                r["status"] == "PASS" and "tests/check_programmatic.py exists" in r["message"]
                for r in report.results
            ))

    def test_path_limit_uses_repository_relative_paths_in_both_gates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            outer = Path(td)
            for i in range(6):
                outer /= f"runner-prefix-{i}-" + ("x" * 28)
            repo = outer / "repo"
            (repo / ".git").mkdir(parents=True)
            task_dir = repo / "tasks/short-task"
            task_dir.mkdir(parents=True)
            shipped = task_dir / "ok.txt"
            shipped.write_text("ok", encoding="utf-8")
            self.assertGreater(len(str(shipped)), 240)
            self.assertLess(len(str(shipped.relative_to(repo))), 240)

            report = self.validator.Report()
            self.validator.check_path_lengths(task_dir, report)
            check = next(r for r in report.results if r["check"] == "path_lengths")
            self.assertEqual(check["status"], "PASS")

            ctx = types.SimpleNamespace(task=self.TaskBundle(task_dir))
            result = self.static_layers.asset_integrity(ctx)
            path_check = next(c for c in result.checks if c.name == "path_lengths_ok")
            self.assertTrue(path_check.passed)

    def test_path_limit_still_rejects_a_long_repository_relative_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".git").mkdir(parents=True)
            task_dir = repo / "tasks" / ("t" * 231)
            task_dir.mkdir(parents=True)
            (task_dir / "ok.txt").write_text("ok", encoding="utf-8")

            report = self.validator.Report()
            self.validator.check_path_lengths(task_dir, report)
            check = next(r for r in report.results if r["check"] == "path_lengths")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("tasks/", check["message"])
            self.assertNotIn(str(Path(td)), check["message"])

            ctx = types.SimpleNamespace(task=self.TaskBundle(task_dir))
            result = self.static_layers.asset_integrity(ctx)
            path_check = next(c for c in result.checks if c.name == "path_lengths_ok")
            self.assertFalse(path_check.passed)

    def test_path_limit_covers_pruned_files_and_directory_symlinks(self) -> None:
        def assert_both_fail(task_dir: Path) -> None:
            report = self.validator.Report()
            self.validator.check_path_lengths(task_dir, report)
            check = next(r for r in report.results if r["check"] == "path_lengths")
            self.assertEqual(check["status"], "FAIL")

            ctx = types.SimpleNamespace(task=self.TaskBundle(task_dir))
            result = self.static_layers.asset_integrity(ctx)
            path_check = next(c for c in result.checks if c.name == "path_lengths_ok")
            self.assertFalse(path_check.passed)

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".git").mkdir(parents=True)
            task_dir = repo / "tasks/short-task"
            dist = task_dir / "dist"
            dist.mkdir(parents=True)
            (dist / ("f" * 224)).write_text("tracked payload", encoding="utf-8")
            self.assertGreater(len(str(next(dist.iterdir()).relative_to(repo))), 240)
            assert_both_fail(task_dir)

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".git").mkdir(parents=True)
            task_dir = repo / "tasks/short-task"
            target = task_dir / "target"
            target.mkdir(parents=True)
            link = task_dir / ("s" * 224)
            link.symlink_to("target", target_is_directory=True)
            self.assertGreater(len(str(link.relative_to(repo))), 240)
            assert_both_fail(task_dir)


if __name__ == "__main__":
    unittest.main()
