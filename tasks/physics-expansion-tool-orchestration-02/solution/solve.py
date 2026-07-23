#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path

SOLUTION_DIR = Path(__file__).resolve().parent
DATA_DIR = Path("/home/agent/data") if Path("/home/agent/data").exists() else SOLUTION_DIR.parent / "environment" / "data"
RESULTS_DIR = Path("/home/agent/results")


def main() -> None:
    output_code = RESULTS_DIR / "code" / "pipeline.py"
    output_code.parent.mkdir(parents=True, exist_ok=True)
    source_code = SOLUTION_DIR / "code" / "pipeline.py"
    if not output_code.exists() or not os.path.samefile(source_code, output_code):
        shutil.copy2(source_code, output_code)
    spec = importlib.util.spec_from_file_location("submitted_pipeline", output_code)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load pipeline")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run_pipeline(DATA_DIR, RESULTS_DIR)


if __name__ == "__main__":
    main()
