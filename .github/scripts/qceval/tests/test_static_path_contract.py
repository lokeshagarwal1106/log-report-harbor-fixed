from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from projects.scicode.layers import static
from qceval.context import TaskBundle


class StaticPathLengthContractTests(unittest.TestCase):
    def _result_for(self, task: Path):
        return static.asset_integrity(SimpleNamespace(task=TaskBundle(task)))

    def test_checkout_prefix_is_not_part_of_the_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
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

            result = self._result_for(task)
            path_check = next(c for c in result.checks if c.name == "path_lengths_ok")
            self.assertTrue(path_check.passed)

    def test_repo_relative_path_over_limit_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            (repo / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
            task = repo / "tasks/task-with-a-material-prefix"
            path = task
            for i in range(4):
                path = path / (f"artifact-{i}-" + "x" * 55)
            path.mkdir(parents=True)
            (path / "result.json").write_text("{}", encoding="utf-8")
            self.assertGreater(len(str((path / "result.json").relative_to(repo))), 240)

            result = self._result_for(task)
            path_check = next(c for c in result.checks if c.name == "path_lengths_ok")
            self.assertFalse(path_check.passed)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
