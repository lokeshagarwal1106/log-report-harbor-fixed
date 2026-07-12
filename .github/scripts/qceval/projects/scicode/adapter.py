"""SciCode project adapter: the Tier-3 hooks the engine calls."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path


class SciCodeAdapter:
    def classify_source_type(self, task) -> str:
        # SciCode ships data at environment/data/ — there is no root-level data/
        # (see qceval.context.TaskBundle.data_dir). Reading task.dir/"data" always missed,
        # so EVERY task fell through to "paper": dataset/github/expert tasks were
        # judged against the paper-source policy, and the novelty judge's non-paper
        # skip never fired.
        data = task.dir / "environment" / "data"
        if not data.is_dir():
            return "paper"
        names = [p.name.lower() for p in data.iterdir()]
        files = [p for p in data.iterdir() if p.is_file()]
        if any(n.startswith("source_url") for n in names):
            return "github"
        if any(n == "problem.md" for n in names):
            return "expert"
        if files and all(p.suffix.lower() == ".pdf" for p in files):
            return "paper"
        return "dataset"

    def mutate_solution(self, task_dir) -> Path:
        """Oracle broken direction: produce a degenerate results dir (zeroed answer,
        empty report, no figures). A correct verifier must score this 0.0."""
        task_dir = Path(task_dir)
        out = Path(tempfile.mkdtemp(prefix="qceval-broken-"))
        # zeroed answer.json keyed like the golden, if available
        golden = task_dir / "solution" / "answer.json"
        zeroed = {}
        if golden.exists():
            try:
                data = json.loads(golden.read_text())
                zeroed = {k: (0 if isinstance(v, (int, float)) else None) for k, v in data.items()} \
                    if isinstance(data, dict) else {}
            except Exception:
                zeroed = {}
        (out / "answer.json").write_text(json.dumps(zeroed))
        (out / "report.md").write_text("")
        (out / "code").mkdir(exist_ok=True)
        return out


ADAPTER = SciCodeAdapter()
