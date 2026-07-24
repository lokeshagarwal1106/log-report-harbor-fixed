#!/usr/bin/env python3
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    out.mkdir(parents=True, exist_ok=True)
    source_pipeline = Path(__file__).resolve().parent / "code" / "pipeline.py"
    code_dir = out / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    target_pipeline = code_dir / "pipeline.py"
    if source_pipeline.resolve() != target_pipeline.resolve():
        shutil.copy2(source_pipeline, target_pipeline)
    data_dir = Path("/home/agent/data")
    subprocess.run(
        [sys.executable, str(target_pipeline), "--data-dir", str(data_dir), "--output-dir", str(out)],
        check=True,
    )


if __name__ == "__main__":
    main()
