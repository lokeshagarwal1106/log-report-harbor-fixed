from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from projects.scicode.layers import execution, post, scicode_checks
from projects.scicode.scoring import SCORING_WEIGHTS, normalize_task_type, scoring_weights
from qceval.context import RunCell, TaskBundle


class NormalizedScoreTests(unittest.TestCase):
    def test_accepts_only_finite_json_numbers_in_unit_interval(self) -> None:
        for value in (0, 1, 0.0, 0.25, 1.0):
            with self.subTest(value=value):
                self.assertEqual(float(value), execution._normalized_score(value))

        invalid = (
            None,
            True,
            False,
            "0.5",
            "1",
            float("nan"),
            float("inf"),
            float("-inf"),
            -0.01,
            1.01,
        )
        for value in invalid:
            with self.subTest(value=value):
                self.assertIsNone(execution._normalized_score(value))

    def test_grader_score_uses_the_same_closed_interval_contract(self) -> None:
        self.assertEqual(0.4, execution._grader_score({"score": 0.4}))
        self.assertEqual(0.6, execution._grader_score({"score_fraction": 0.6}))
        for value in (True, "0.5", math.nan, math.inf, -100.0, 8.0):
            with self.subTest(value=value):
                self.assertIsNone(execution._grader_score({"score": value}))

    def test_out_of_range_mutation_score_cannot_count_as_a_valid_drop(self) -> None:
        golden_score = execution._grader_score({"score": 1.0})
        mutated_score = execution._grader_score({"score": -100.0})
        self.assertEqual(1.0, golden_score)
        self.assertIsNone(mutated_score)


class ProgrammaticComponentContractTests(unittest.TestCase):
    def test_non_literature_missing_component_is_critical_failure(self) -> None:
        result = execution._programmatic_score_check("code_generation", {})
        self.assertIsNotNone(result)
        assert result is not None
        self.assertFalse(result.passed)
        self.assertEqual("critical", result.severity)
        self.assertIn("missing components.programmatic.score", result.detail)

    def test_non_literature_rejects_every_malformed_component_score(self) -> None:
        for value in (True, "0.5", math.nan, math.inf, -0.1, 1.1):
            with self.subTest(value=value):
                result = execution._programmatic_score_check(
                    "code_generation",
                    {"components": {"programmatic": {"score": value}}},
                )
                self.assertIsNotNone(result)
                assert result is not None
                self.assertFalse(result.passed)
                self.assertEqual("critical", result.severity)

    def test_non_literature_requires_full_golden_component_score(self) -> None:
        result = execution._programmatic_score_check(
            "code_generation",
            {"components": {"programmatic": {"score": 0.75}}},
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertFalse(result.passed)
        self.assertIn("exactly 1.0", result.detail)

        full = execution._programmatic_score_check(
            "code_generation",
            {"components": {"programmatic": {"score": 1.0}}},
        )
        self.assertIsNotNone(full)
        assert full is not None
        self.assertTrue(full.passed)

    def test_literature_synthesis_requires_programmatic_component(self) -> None:
        result = execution._programmatic_score_check("literature_synthesis", {})
        self.assertIsNotNone(result)
        assert result is not None
        self.assertFalse(result.passed)
        self.assertIn("missing components.programmatic.score", result.detail)


class GoldenVerifierArtifactTests(unittest.TestCase):
    def test_preserves_only_component_results_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test.sh").write_text("# test\n", encoding="utf-8")
            (root / "solution").mkdir()
            artifacts = root / "artifacts"
            programmatic = b'{"score": 1.0, "n_fail": 0}\n'
            programmatic_trace = b'{"score": 1.0, "n_fail": 0}\n'
            judge = b'{"score_fraction": 1.0, "scores": {}}\n'
            judge_trace = b'{"score_fraction": 1.0, "scores": {}}\n'

            def docker_run(_tag, _command, *, mounts, env):
                del env
                mounted = {}
                for mount in mounts:
                    host, container, _mode = mount.rsplit(":", 2)
                    mounted[container] = Path(host)
                eval_dir = mounted["/tmp/eval"]
                logs_dir = mounted["/logs/verifier"]
                (eval_dir / "programmatic.json").write_bytes(programmatic)
                (eval_dir / "llm_judge.json").write_bytes(judge)
                (logs_dir / "check_programmatic.log").write_bytes(programmatic_trace)
                (logs_dir / "llm_judge.log").write_bytes(judge_trace)
                (logs_dir / "reward.txt").write_text("1.0\n", encoding="utf-8")
                (logs_dir / "reward_details.json").write_text(
                    json.dumps({
                        "components": {
                            "programmatic": {"score": 1.0},
                            "llm_judge": {"score": 1.0},
                        },
                        "programmatic_details": {"score": 1.0, "n_fail": 0},
                    }),
                    encoding="utf-8",
                )
                return SimpleNamespace(exit_code=0, stdout="", stderr="")

            ctx = SimpleNamespace(
                manifest=SimpleNamespace(
                    mount_paths={},
                    canonical_test_sh=None,
                ),
                docker=SimpleNamespace(run=docker_run),
            )
            reward, details = execution._run_verifier(
                ctx,
                "task-image",
                TaskBundle(root),
                root / "solution",
                artifact_dir=artifacts,
            )

            self.assertEqual(1.0, reward)
            self.assertEqual(1.0, details["components"]["programmatic"]["score"])
            self.assertEqual(
                {
                    "programmatic.json",
                    "check_programmatic.log",
                    "llm_judge.json",
                    "llm_judge.log",
                },
                {path.name for path in artifacts.iterdir()},
            )
            self.assertEqual(programmatic, (artifacts / "programmatic.json").read_bytes())
            self.assertEqual(
                programmatic_trace,
                (artifacts / "check_programmatic.log").read_bytes(),
            )
            self.assertEqual(judge, (artifacts / "llm_judge.json").read_bytes())
            self.assertEqual(judge_trace, (artifacts / "llm_judge.log").read_bytes())

    def test_artifact_copy_ignores_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eval_dir = root / "eval"
            logs_dir = root / "logs"
            artifacts = root / "artifacts"
            eval_dir.mkdir()
            logs_dir.mkdir()
            secret = root / "secret"
            secret.write_text("do not copy\n", encoding="utf-8")
            (eval_dir / "programmatic.json").symlink_to(secret)
            (logs_dir / "check_programmatic.log").write_text(
                "safe trace\n", encoding="utf-8",
            )

            execution._preserve_golden_verifier_artifacts(
                eval_dir, logs_dir, artifacts,
            )

            self.assertFalse((artifacts / "programmatic.json").exists())
            self.assertEqual(
                "safe trace\n",
                (artifacts / "check_programmatic.log").read_text(encoding="utf-8"),
            )


class ScoringPolicyTests(unittest.TestCase):
    EXPECTED = {
        "code_generation": (0.70, 0.30),
        "error_diagnosis": (0.65, 0.35),
        "tool_orchestration": (0.55, 0.45),
        "end_to_end": (0.50, 0.50),
        "hypothesis_validation": (0.50, 0.50),
        "result_interpretation": (0.45, 0.55),
        "literature_synthesis": (0.20, 0.80),
    }

    def test_fixed_scoring_table(self) -> None:
        self.assertEqual(self.EXPECTED, SCORING_WEIGHTS)
        self.assertEqual("end_to_end", normalize_task_type("end-to-end-analysis"))
        for task_type, weights in self.EXPECTED.items():
            with self.subTest(task_type=task_type):
                self.assertEqual(weights, scoring_weights(task_type))
                self.assertAlmostEqual(1.0, sum(weights))

    def test_static_qc_accepts_matching_eval_and_runtime_task_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "task.toml").write_text(
                """[metadata]
task_type = "error_diagnosis"
[eval_config]
programmatic_weight = 0.65
llm_judge_weight = 0.35
[verifier.env]
SCICODE_TASK_TYPE = "error_diagnosis"
""",
                encoding="utf-8",
            )
            result = scicode_checks.grading_split(
                SimpleNamespace(task=TaskBundle(root))
            )
        self.assertEqual("APPROVE", result.verdict)

    def test_static_qc_rejects_mismatched_weights_or_runtime_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "task.toml").write_text(
                """[metadata]
task_type = "result_interpretation"
[eval_config]
programmatic_weight = 0.50
llm_judge_weight = 0.50
[verifier.env]
SCICODE_TASK_TYPE = "hypothesis_validation"
""",
                encoding="utf-8",
            )
            result = scicode_checks.grading_split(
                SimpleNamespace(task=TaskBundle(root))
            )
        self.assertEqual("REJECT", result.verdict)
        failed = {item.name for item in result.checks if not item.passed}
        self.assertEqual(
            {"task_type_scoring_weights", "verifier_scoring_task_type"}, failed
        )

    def test_qc_forwards_runtime_task_type_to_canonical_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "task.toml").write_text(
                """[metadata]
task_type = "literature_synthesis"
[verifier.env]
SCICODE_TASK_TYPE = "literature_synthesis"
""",
                encoding="utf-8",
            )
            env = execution._verifier_env(TaskBundle(root))
        self.assertIn("ANTHROPIC_API_KEY", env)
        self.assertIn("OPENAI_API_KEY", env)
        self.assertIn("SCICODE_TASK_TYPE=literature_synthesis", env)


class PdfRuntimeContractTests(unittest.TestCase):
    def test_non_pdf_task_skips_the_runtime_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "environment/data").mkdir(parents=True)
            ctx = SimpleNamespace(task=TaskBundle(root))
            result = execution.pdf_runtime_available(ctx)
        self.assertEqual("SKIPPED", result.verdict)
        self.assertIn("no mounted PDFs", result.notes)

    def test_pdf_task_probes_poppler_and_python_readers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "environment/data"
            data.mkdir(parents=True)
            (data / "paper.pdf").write_bytes(b"%PDF")
            docker = mock.Mock()
            docker.run.return_value = SimpleNamespace(
                ok=True, stdout="", stderr="", exit_code=0,
            )
            ctx = SimpleNamespace(task=TaskBundle(root), docker=docker)
            with mock.patch.object(execution, "_image", return_value="task-image"):
                result = execution.pdf_runtime_available(ctx)

        self.assertEqual("APPROVE", result.verdict)
        command = docker.run.call_args.args[1]
        for required in ("pdftotext", "pdftoppm", "pdfinfo", "pdfplumber", "pypdf"):
            self.assertIn(required, command)

    def test_missing_pdf_reader_is_a_critical_task_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "environment/data"
            data.mkdir(parents=True)
            (data / "paper.pdf").write_bytes(b"%PDF")
            docker = mock.Mock()
            docker.run.return_value = SimpleNamespace(
                ok=False, stdout="", stderr="missing pypdf", exit_code=1,
            )
            ctx = SimpleNamespace(task=TaskBundle(root), docker=docker)
            with mock.patch.object(execution, "_image", return_value="task-image"):
                result = execution.pdf_runtime_available(ctx)

        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("critical", result.checks[0].severity)
        self.assertIn("poppler-utils", result.checks[0].fix)


class RunValidityZeroAttributionTests(unittest.TestCase):
    def _classify(self, final_reward: float, components: dict) -> tuple[post.Cls, str]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        run = Path(temporary.name)
        (run / "run").mkdir()
        (run / "meta.json").write_text(
            json.dumps({"exit_code": 0, "final_reward": final_reward}),
            encoding="utf-8",
        )
        (run / "run/reward.json").write_text(
            json.dumps(
                {
                    "final_reward": final_reward,
                    "setup_errors": [],
                    "components": components,
                }
            ),
            encoding="utf-8",
        )
        (run / "run/trajectory.json").write_text(
            json.dumps({"steps": [{"action": "completed work"}]}),
            encoding="utf-8",
        )
        return post.classify(RunCell("task", "model", "run", run))

    def test_programmatic_zero_with_completed_judge_is_valid(self) -> None:
        classification, detail = self._classify(
            0.35,
            {
                "programmatic": {"score": 0.0},
                "llm_judge": {"score": 0.5},
            },
        )
        self.assertEqual(post.Cls.VALID, classification, detail)

    def test_judge_zero_remains_quarantined(self) -> None:
        classification, detail = self._classify(
            0.3,
            {
                "programmatic": {"score": 1.0},
                "llm_judge": {"score": 0.0},
            },
        )
        self.assertEqual(post.Cls.UNKNOWN, classification)
        self.assertIn("components.llm_judge=0", detail)
        self.assertNotIn("components.programmatic=0", detail)

    def test_legacy_total_zero_without_components_stays_quarantined(self) -> None:
        classification, detail = self._classify(0.0, {})
        self.assertEqual(post.Cls.UNKNOWN, classification)
        self.assertIn("final_reward=0.0", detail)

    def test_total_zero_with_components_but_no_judge_score_stays_quarantined(self) -> None:
        # A components block that never recorded a numeric llm_judge score
        # cannot explain an exact 0.0 total (the canonical test.sh writes both
        # together): an older/partial verifier layout must not pass as a
        # legitimate zero and single-handedly APPROVE the calibration gate.
        classification, detail = self._classify(
            0.0,
            {"programmatic": {"score": 0.0}},
        )
        self.assertEqual(post.Cls.UNKNOWN, classification)
        self.assertIn("no llm_judge score", detail)

    def test_total_zero_with_positive_judge_stays_quarantined(self) -> None:
        classification, detail = self._classify(
            0.0,
            {
                "programmatic": {"score": 0.0},
                "llm_judge": {"score": 0.5},
            },
        )
        self.assertEqual(post.Cls.UNKNOWN, classification)
        self.assertIn("nonzero or malformed llm_judge score", detail)

    def test_total_zero_with_malformed_judge_stays_quarantined(self) -> None:
        for value in ("0.5", math.nan, math.inf, -0.1, 1.1):
            with self.subTest(value=value):
                classification, detail = self._classify(
                    0.0,
                    {
                        "programmatic": {"score": 0.0},
                        "llm_judge": {"score": value},
                    },
                )
                self.assertEqual(post.Cls.UNKNOWN, classification)
                self.assertIn("nonzero or malformed llm_judge score", detail)

    def test_honest_zero_with_completed_zero_judge_is_still_judge_quarantined(self) -> None:
        # An exact judge zero remains the fail-closed marker regardless of the
        # new missing-judge branch.
        classification, detail = self._classify(
            0.0,
            {
                "programmatic": {"score": 0.0},
                "llm_judge": {"score": 0.0},
            },
        )
        self.assertEqual(post.Cls.UNKNOWN, classification)
        self.assertIn("components.llm_judge=0", detail)


class MissingProgrammaticGraderTests(unittest.TestCase):
    def _run_without_grader(self, task_type: str):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "task.toml").write_text(
                f'[metadata]\ntask_type = "{task_type}"\n', encoding="utf-8"
            )
            return execution.grader_robustness(
                SimpleNamespace(task=TaskBundle(root))
            )

    def test_non_literature_missing_grader_rejects(self) -> None:
        result = self._run_without_grader("code_generation")
        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("programmatic_grader_present", result.checks[0].name)
        self.assertEqual("critical", result.checks[0].severity)

    def test_literature_missing_grader_rejects(self) -> None:
        result = self._run_without_grader("literature_synthesis")
        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("programmatic_grader_present", result.checks[0].name)


class OracleComponentAttributionTests(unittest.TestCase):
    def _run_oracle(self, task_type: str, details: object, reward: float = 0.95):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "solution").mkdir()
            (root / "task.toml").write_text(
                f'[metadata]\ntask_type = "{task_type}"\n', encoding="utf-8"
            )
            ctx = SimpleNamespace(
                task=TaskBundle(root),
                manifest=SimpleNamespace(extra={}),
                adapter=None,
            )
            with (
                mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
                mock.patch.object(execution, "_image", return_value="image"),
                mock.patch.object(
                    execution, "_run_verifier", return_value=(reward, details)
                ),
            ):
                return execution.oracle_bidirectional(ctx)

    def test_partial_programmatic_golden_rejects_despite_high_combined_reward(self) -> None:
        result = self._run_oracle(
            "code_generation",
            {
                "setup_errors": [],
                "components": {
                    "programmatic": {"score": 0.8},
                    "llm_judge": {"score": 1.0},
                },
            },
            reward=0.94,
        )
        checks = {item.name: item for item in result.checks}
        self.assertTrue(checks["golden_passes"].passed)
        self.assertFalse(checks["programmatic_golden_full_credit"].passed)
        self.assertEqual("REJECT", result.verdict)

    def test_programmatic_setup_error_is_not_reported_as_judge_failure(self) -> None:
        result = self._run_oracle(
            "code_generation",
            {
                "setup_errors": [
                    "check_programmatic: score must be a JSON number in [0, 1]"
                ],
                "components": {
                    "programmatic": {"score": 0.0},
                    "llm_judge": {"score": 1.0},
                },
            },
            reward=0.7,
        )
        names = {item.name for item in result.checks}
        self.assertIn("check_programmatic_setup", names)
        self.assertIn("programmatic_golden_full_credit", names)
        self.assertNotIn("llm_judge_setup", names)
        self.assertEqual("REJECT", result.verdict)

    def test_unlabelled_setup_error_stays_generic(self) -> None:
        result = self._run_oracle(
            "code_generation",
            {
                "setup_errors": ["aggregation produced malformed diagnostics"],
                "components": {"programmatic": {"score": 1.0}},
            },
        )
        names = {item.name for item in result.checks}
        self.assertIn("verifier_setup", names)
        self.assertNotIn("llm_judge_setup", names)

    def test_setup_error_does_not_hide_missing_programmatic_component(self) -> None:
        result = self._run_oracle(
            "code_generation",
            {
                "setup_errors": ["llm_judge: missing runtime dependency"],
                "components": {"llm_judge": {"score": 0.0}},
            },
            reward=0.0,
        )
        checks = {item.name: item for item in result.checks}
        self.assertIn("llm_judge_setup", checks)
        self.assertIn("programmatic_golden_full_credit", checks)
        self.assertIn(
            "missing components.programmatic.score",
            checks["programmatic_golden_full_credit"].detail,
        )

    def test_literature_rejects_without_programmatic_component(self) -> None:
        result = self._run_oracle(
            "literature_synthesis",
            {
                "setup_errors": [],
                "components": {"llm_judge": {"score": 0.95}},
            },
        )
        checks = {item.name: item for item in result.checks}
        self.assertIn("programmatic_golden_full_credit", checks)
        self.assertFalse(checks["programmatic_golden_full_credit"].passed)
        self.assertEqual("REJECT", result.verdict)

    def test_transient_judge_error_is_retryable_infrastructure_failure(self) -> None:
        with self.assertRaises(execution._InfraFailure):
            self._run_oracle(
                "code_generation",
                {
                    "setup_errors": [
                        "llm_judge: 429 rate limit: temporarily unavailable"
                    ],
                    "components": {
                        "programmatic": {"score": 1.0},
                        "llm_judge": {"score": 0.0},
                    },
                },
                reward=0.3,
            )

    def test_permanent_judge_configuration_error_is_task_owned(self) -> None:
        result = self._run_oracle(
            "code_generation",
            {
                "setup_errors": ["llm_judge: missing judge_config.json"],
                "components": {
                    "programmatic": {"score": 1.0},
                    "llm_judge": {"score": 0.0},
                },
            },
            reward=0.3,
        )
        checks = {item.name: item for item in result.checks}
        self.assertFalse(checks["llm_judge_setup"].passed)
        self.assertEqual("critical", checks["llm_judge_setup"].severity)
        self.assertEqual("REJECT", result.verdict)

    def test_artifact_capture_is_requested_only_for_the_golden_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "solution").mkdir()
            broken = root / "broken"
            broken.mkdir()
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8",
            )
            ctx = SimpleNamespace(
                task=TaskBundle(root),
                manifest=SimpleNamespace(extra={}),
                adapter=SimpleNamespace(mutate_solution=lambda _task_dir: broken),
            )
            details = {
                "setup_errors": [],
                "components": {
                    "programmatic": {"score": 1.0},
                    "llm_judge": {"score": 1.0},
                },
            }
            artifact_dir = root / "artifacts"
            with (
                mock.patch.dict(
                    "os.environ",
                    {
                        "ANTHROPIC_API_KEY": "test-key",
                        "QCEVAL_GOLDEN_ARTIFACT_DIR": str(artifact_dir),
                    },
                ),
                mock.patch.object(execution, "_image", return_value="image"),
                mock.patch.object(
                    execution, "_run_verifier",
                    side_effect=[(1.0, details), (0.0, {})],
                ) as run_verifier,
            ):
                result = execution.oracle_bidirectional(ctx)

            self.assertEqual("APPROVE", result.verdict)
            self.assertEqual(
                artifact_dir,
                run_verifier.call_args_list[0].kwargs["artifact_dir"],
            )
            self.assertNotIn("artifact_dir", run_verifier.call_args_list[1].kwargs)


class GraderRobustnessGoldenTests(unittest.TestCase):
    def test_partial_golden_score_is_critical_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/check_programmatic.py").write_text("# checker\n")
            (root / "solution").mkdir()
            (root / "solution/answer.json").write_text("{}\n")
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8"
            )

            def probe(*_args, output_dir: str, **_kwargs):
                if output_dir in {"/tmp/qceval-empty", "/tmp/qceval-malformed"}:
                    return 0, {"score": 0.0, "checks": {}}
                return 0, {"score": 0.8, "checks": {}}

            ctx = SimpleNamespace(task=TaskBundle(root))
            with (
                mock.patch.object(execution, "_image", return_value="image"),
                mock.patch.object(execution, "_run_grader_probe", side_effect=probe),
            ):
                result = execution.grader_robustness(ctx)

        checks = {item.name: item for item in result.checks}
        self.assertTrue(checks["check_programmatic_score_normalized"].passed)
        self.assertFalse(checks["check_programmatic_golden_full_credit"].passed)
        self.assertEqual("critical", checks["check_programmatic_golden_full_credit"].severity)
        self.assertEqual("REJECT", result.verdict)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
