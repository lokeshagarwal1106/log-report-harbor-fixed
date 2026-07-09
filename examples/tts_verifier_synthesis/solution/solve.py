#!/usr/bin/env python3
"""Deterministic oracle: validates the input corpus, then runs the reproducible
builder (solution/code/build_synthesis.py) to construct answer.json, report.md,
and both synthesis figures, and ships the builder itself as the code deliverable."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

BUILDER_PATH = Path(__file__).resolve().parent / "code" / "build_synthesis.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_synthesis", BUILDER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/home/agent/data"))


def output_dir() -> Path:
    return Path(os.environ.get("RESULTS_DIR", "/home/agent/results"))


def validate_inputs(expected_arxiv_ids: list[str]) -> None:
    data = data_dir()
    meta_path = data / "metadata.json"
    if not meta_path.exists():
        raise ValueError(f"Missing metadata.json in {data}")
    metadata = json.loads(meta_path.read_text())
    papers = metadata.get("papers")
    if not isinstance(papers, list) or len(papers) != 9:
        raise ValueError("metadata.json must contain exactly nine papers")
    observed = [p.get("arxiv_id") for p in papers]
    if observed != expected_arxiv_ids:
        raise ValueError(f"Unexpected arXiv ID order: {observed}")
    for row in papers:
        filename = row.get("filename")
        if not isinstance(filename, str) or not filename.endswith(".pdf"):
            raise ValueError(f"Malformed filename in metadata row: {row}")
        pdf_path = data / filename
        if not pdf_path.exists():
            raise ValueError(f"Missing PDF {pdf_path}")
        if not pdf_path.read_bytes().startswith(b"%PDF"):
            raise ValueError(f"Not a PDF: {pdf_path}")


def main() -> None:
    builder = load_builder()
    validate_inputs([p["arxiv_id"] for p in builder.ANSWER["papers"]])
    out = output_dir()
    builder.write_outputs(out)
    (out / "code").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BUILDER_PATH, out / "code" / "build_synthesis.py")


if __name__ == "__main__":
    main()
