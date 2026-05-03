#!/usr/bin/env python3
"""
Run the appropriate SciCode data/ screeners per task layout under a staging root.

Used by CI: each child of --root is a mini task tree (instruction.md, optional
browsing_sources.md, data/) copied from the PR head. Classification:

  expert   — data/problem.md AND at least one other file under data/
  github   — data/source_url.md or data/source_url.txt exists (any path)
  paper    — every file under data/ is *.pdf and there is at least one PDF
  dataset  — default (e.g. CSV, PNG, mixed types, problem-only, etc.)

Writes merged screening_report.md + screening_report.json and exits 1 if any
task result has overall_verdict REJECT.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

BOT_MARKER = "<!-- scicode-task-data-screening -->"

SCRIPT_NAMES = {
    "paper": "screen_paper.py",
    "dataset": "screen_dataset.py",
    "github": "screen_github_project.py",
    "expert": "screen_expert_scenario.py",
}


def classify_data_layout(data_dir: Path) -> str:
    """Return one of: expert, github, paper, dataset."""
    if not data_dir.is_dir():
        return "dataset"

    files = [p for p in data_dir.rglob("*") if p.is_file()]
    if not files:
        return "dataset"

    problem_path = (data_dir / "problem.md").resolve()
    has_problem = problem_path.is_file()
    non_problem = [p for p in files if p.resolve() != problem_path]
    if has_problem and non_problem:
        return "expert"

    for p in files:
        if p.name in ("source_url.md", "source_url.txt"):
            return "github"

    if all(p.suffix.lower() == ".pdf" for p in files):
        return "paper"

    return "dataset"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("/tmp/task-data"),
        help="Directory containing one subfolder per task (each with data/)",
    )
    parser.add_argument(
        "--scripts-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory containing screen_*.py scripts",
    )
    parser.add_argument("--model", default="gpt-5.2-2025-12-11")
    parser.add_argument("--output", type=Path, default=Path("screening_report.md"))
    parser.add_argument("--json-output", type=Path, default=Path("screening_report.json"))
    args = parser.parse_args()

    root: Path = args.root.resolve()
    scripts_dir: Path = args.scripts_dir.resolve()

    groups: dict[str, list[Path]] = {k: [] for k in SCRIPT_NAMES}
    for task_dir in sorted(root.iterdir(), key=lambda p: str(p).lower()):
        if not task_dir.is_dir():
            continue
        data_dir = task_dir / "data"
        if not data_dir.is_dir():
            continue
        kind = classify_data_layout(data_dir)
        groups[kind].append(task_dir)

    if not any(groups.values()):
        args.output.write_text(
            f"{BOT_MARKER}\n# Task data screening report\n\n"
            "_No task folders with `data/` were found under the staging root._\n",
            encoding="utf-8",
        )
        args.json_output.write_text(json.dumps({"tasks": []}, indent=2), encoding="utf-8")
        print("No staged tasks with data/ — wrote empty reports.")
        return

    merged_md_parts: list[str] = [
        f"{BOT_MARKER}\n",
        "# Task data screening report\n\n",
        "_Automated checks: paper, dataset, GitHub OSS, and/or expert scenario screeners "
        "as determined by each task's `data/` layout._\n\n",
    ]
    merged_json: dict[str, object] = {"tasks": []}
    any_reject = False

    order = ("expert", "github", "paper", "dataset")
    for kind in order:
        dirs = groups[kind]
        if not dirs:
            continue
        script = scripts_dir / SCRIPT_NAMES[kind]
        if not script.is_file():
            print(f"Missing script: {script}", file=sys.stderr)
            sys.exit(2)

        frag_md = Path(f"/tmp/screener_{kind}_report.md")
        frag_json = Path(f"/tmp/screener_{kind}_report.json")
        task_dir_arg = " ".join(str(d) for d in dirs)
        cmd: list[str] = [
            sys.executable,
            str(script),
            "--task-dir",
            task_dir_arg,
            "--output",
            str(frag_md),
            "--json-output",
            str(frag_json),
            "--model",
            args.model,
        ]
        if kind == "github":
            cmd.extend(["--explore-budget", "90000"])
        if kind == "expert":
            cmd.extend(["--context-budget", "130000"])

        print(f"\n>>> Running {kind}: {len(dirs)} task(s)")
        print(" ".join(cmd[:6]), "...")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.stdout:
            print(proc.stdout)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)

        if proc.returncode != 0:
            print(f"Screener {kind} exited with code {proc.returncode}", file=sys.stderr)
            sys.exit(proc.returncode if proc.returncode else 1)

        if frag_json.is_file():
            try:
                payload = json.loads(frag_json.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = {"error": "invalid json", "raw": frag_json.read_text(encoding="utf-8")[:500]}
        else:
            payload = {"error": "no json output"}

        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict) and item.get("overall_verdict") == "REJECT":
                    any_reject = True
        elif isinstance(payload, dict) and payload.get("overall_verdict") == "REJECT":
            any_reject = True

        merged_md_parts.append(f"## {kind.upper()} screener\n\n")
        if frag_md.is_file():
            merged_md_parts.append(frag_md.read_text(encoding="utf-8"))
            merged_md_parts.append("\n\n---\n\n")
        else:
            merged_md_parts.append(f"_({kind}: no markdown report written)_\n\n---\n\n")

        if isinstance(payload, list):
            for item in payload:
                merged_json["tasks"].append(
                    {"screener": kind, "result": item},
                )
        elif isinstance(payload, dict):
            merged_json["tasks"].append({"screener": kind, "result": payload})

    args.output.write_text("".join(merged_md_parts), encoding="utf-8")
    args.json_output.write_text(json.dumps(merged_json, indent=2), encoding="utf-8")
    print(f"\nWrote {args.output} and {args.json_output}")

    if any_reject:
        print("One or more tasks were REJECT.", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
