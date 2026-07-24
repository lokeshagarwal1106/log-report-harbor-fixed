#!/usr/bin/env python3
import argparse
import importlib.util
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--data-dir", default="/home/agent/data")
    args = parser.parse_args()
    source = Path(__file__).resolve().parent / "code" / "pipeline.py"
    spec = importlib.util.spec_from_file_location("reference_pipeline", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run(args.data_dir, args.output)


if __name__ == "__main__":
    main()
