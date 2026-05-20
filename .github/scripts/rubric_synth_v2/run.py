"""
Orchestrator for rubric_synth v2. Runs stages 1-6 in sequence and writes
each stage's output as a separate JSON file alongside a run log.

Usage:
  python .github/scripts/rubric_synth_v2/run.py tasks/<task> [--out DIR] [--stop-after STEP]

STEP one of: destack, validity, graderability, dedup, golden_prune, calibrate
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

# Make our flat package importable without a package wrapper. `.github` can't
# be part of a dotted module name, so we add this dir to sys.path instead.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rubric
from steps import destack, validity, graderability, dedup, golden_prune, calibrate


STEPS = ["destack", "validity", "graderability", "dedup", "golden_prune", "calibrate"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_dir")
    ap.add_argument("--out", help="default: .github/scripts/rubric_synth_v2/runs/<task>")
    ap.add_argument("--stop-after", choices=STEPS, default="calibrate",
                    help="run steps up to (and including) this one")
    args = ap.parse_args()

    task_dir = Path(args.task_dir).resolve()
    rubric_path = task_dir / "tests" / "rubric.json"
    if not rubric_path.exists():
        print(f"missing rubric: {rubric_path}", file=sys.stderr)
        return 1

    out_dir = (
        Path(args.out) if args.out
        else Path(__file__).resolve().parent / "runs" / task_dir.name
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        line = f"{dt.datetime.now().isoformat(timespec='seconds')}  {msg}"
        print(line, file=sys.stderr)
        log_lines.append(line)

    def write_log() -> None:
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n")

    def sanity(stats: dict, step_name: str) -> None:
        if stats["output"] < 0.5 * stats["input"] or stats["output"] > 3 * stats["input"]:
            log(f"WARN [{step_name}]: output {stats['output']} outside 0.5-3x input {stats['input']}")

    items = rubric.load(rubric_path)
    target_total = sum(it.weight for it in items)
    log(f"loaded {len(items)} expert items from {rubric_path}, weight total {target_total}")

    # Stage 1: split bundled items into atomic ones.
    items, stats = destack.run(items)
    rubric.normalize_weights(items, target_total)
    rubric.renumber(items)
    log(f"step 1 destack: {stats}")
    sanity(stats, "destack")
    rubric.save(items, out_dir / "rubric.after_step1.json")
    if args.stop_after == "destack":
        write_log()
        return 0

    # Stage 2: drop or repair items the task spec or expert writeup contradicts.
    instruction_path = task_dir / "instruction.md"
    instruction = instruction_path.read_text() if instruction_path.exists() else ""
    writeup_path = task_dir / "golden_solution.md"
    trajectory = writeup_path.read_text() if writeup_path.exists() else ""
    if not trajectory:
        log(f"WARN [validity]: {writeup_path} missing, judging without expert writeup")

    items, stats = validity.run(items, instruction, trajectory)
    rubric.normalize_weights(items, target_total)
    rubric.renumber(items)
    log(f"step 2 validity: {stats}")
    sanity(stats, "validity")
    rubric.save(items, out_dir / "rubric.after_step2.json")
    if args.stop_after == "validity":
        write_log()
        return 0

    # Stage 3: each item declares its grader inputs, drop or rewrite vague ones.
    items, stats = graderability.run(items)
    rubric.normalize_weights(items, target_total)
    rubric.renumber(items)
    log(f"step 3 graderability: {stats}")
    sanity(stats, "graderability")
    rubric.save(items, out_dir / "rubric.after_step3.json")
    if args.stop_after == "graderability":
        write_log()
        return 0

    # Stage 4: prune strict duplicates with conservative semantic matching.
    items, stats = dedup.run(items)
    rubric.normalize_weights(items, target_total)
    rubric.renumber(items)
    log(f"step 4 dedup: {stats}")
    sanity(stats, "dedup")
    rubric.save(items, out_dir / "rubric.after_step4.json")
    if args.stop_after == "dedup":
        write_log()
        return 0

    # Stage 5: run the task's own llm_judge against the expert solution, drop items it fails.
    items, stats = golden_prune.run(items, task_dir, out_dir=out_dir)
    rubric.normalize_weights(items, target_total)
    rubric.renumber(items)
    log(f"step 5 golden_prune: {stats}")
    sanity(stats, "golden_prune")
    rubric.save(items, out_dir / "rubric.after_step5.json")
    if args.stop_after == "golden_prune":
        write_log()
        return 0

    # Stage 6: discriminative reweighting on a 1-5 scale, drop to hit count and score band.
    # We renumber but skip weight-total normalization (stage 6 sets its own 1-5 weights).
    items, stats = calibrate.run(items, task_dir, out_dir=out_dir)
    rubric.renumber(items)
    log(f"step 6 calibrate: {stats}")
    sanity(stats, "calibrate")
    rubric.save(items, out_dir / "rubric.final.json")

    write_log()
    return 0


if __name__ == "__main__":
    sys.exit(main())
