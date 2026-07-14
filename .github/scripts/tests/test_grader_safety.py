from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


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
        cls.judge = _load(
            "grader_safety_judge",
            ROOT / ".agents/skills/sci-agent-task-writer/templates/_common/tests/llm_judge.py",
        )
        cls.store = _load(
            "grader_safety_store",
            ROOT / ".github/scripts/eval_baseline/store_run.py",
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


if __name__ == "__main__":
    unittest.main()
