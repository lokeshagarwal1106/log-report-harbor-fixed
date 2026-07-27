from __future__ import annotations

import shutil
import sys
from pathlib import Path

SOLUTION = Path(__file__).resolve().parent
sys.path.insert(0, str(SOLUTION / "code"))
from pipeline import run_pipeline  # noqa: E402


def main():
    results = Path(sys.argv[1]) if len(sys.argv) > 1 else SOLUTION
    if len(sys.argv) > 2:
        data = Path(sys.argv[2])
    else:
        data = Path("/home/agent/data") if Path("/home/agent/data").is_dir() else SOLUTION.parent / "environment" / "data"
    results.mkdir(parents=True, exist_ok=True)
    if results.resolve() != SOLUTION.resolve():
        (results / "code").mkdir(exist_ok=True)
        shutil.copy2(SOLUTION / "code" / "pipeline.py", results / "code" / "pipeline.py")
    run_pipeline(results, data)


if __name__ == "__main__":
    main()
