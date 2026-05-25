"""Pipeline orchestrator: runs stages in ALL_STAGES order, handles checkpoints, weight normalization, ID renumbering, and --stop-after/--resume-from."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Callable

from . import rubric, stages, writer_feedback
from .infra import adapter
from .models import RubricItem, StageResult


def main() -> int:
    ap = argparse.ArgumentParser(prog="rubric-pipeline")
    ap.add_argument("task_dir")
    ap.add_argument("--out", help="default: rubric_pipeline/runs/<task>")
    ap.add_argument("--stop-after", choices=stages.ALL_STAGES, default="calibrate",
                    help="run stages up to (and including) this one")
    ap.add_argument("--resume-from", choices=stages.ALL_STAGES, default=None,
                    help="load rubric.after_<STAGE>.json and skip stages "
                         "up to and including STAGE (default: run from start)")
    ap.add_argument("--batch-size", type=int, default=5,
                    help="grade_trajectories: criteria per LLM call")
    ap.add_argument("--thinking-budget", type=int, default=0,
                    help="grade_trajectories: extended-thinking budget tokens "
                         "(0 disables; 1024+ enables)")
    ap.add_argument("--max-parallel", type=int, default=8,
                    help="grade_trajectories: max concurrent LLM calls")
    ap.add_argument("--weight-method", choices=("z_score", "quota"),
                    default="z_score",
                    help="calibrate weight assignment: z_score buckets by σ; "
                         "quota uses fixed rank-based percentages")
    args = ap.parse_args()

    task_dir = Path(args.task_dir).resolve()
    rubric_path = task_dir / "tests" / "rubric.json"
    if not rubric_path.exists():
        print(f"missing rubric: {rubric_path}", file=sys.stderr)
        return 1

    out_dir = (
        Path(args.out) if args.out
        else Path(__file__).resolve().parent.parent / "runs" / task_dir.name
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    # Logging
    log_lines: list[str] = []

    def log(msg: str) -> None:
        line = f"{dt.datetime.now().isoformat(timespec='seconds')}  {msg}"
        print(line, file=sys.stderr)
        log_lines.append(line)

    def write_log() -> None:
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n")

    # Load: from initial rubric or from resume checkpoint
    if args.resume_from:
        ckpt_path = out_dir / f"rubric.after_{args.resume_from}.json"
        if not ckpt_path.is_file():
            print(f"--resume-from {args.resume_from} but {ckpt_path} not found",
                  file=sys.stderr)
            return 1
        items = rubric.load(ckpt_path)
        log(f"RESUME: loaded {len(items)} items from {ckpt_path.name}")
    else:
        items = rubric.load(rubric_path)
        log(f"loaded {len(items)} expert items from {rubric_path}")
    # Snapshot the initial draft for the writer-feedback diff at the end.
    initial_items = [
        RubricItem.from_dict(it.to_dict()) for it in items
    ]
    stage_stats: dict[str, dict] = {}
    target_total = sum(it.weight for it in items)
    log(f"  weight total = {target_total}")

    # Shared inputs cached once.
    instruction_path = task_dir / "instruction.md"
    instruction = instruction_path.read_text() if instruction_path.exists() else ""
    golden_text = adapter.golden_context(
        task_dir,
        include_solution_code=True,
        include_verifier=False,           # overfit_check pulls it separately
        include_structural_check=False,
        include_browsing_sources=False,
    )
    if golden_text == "(no golden context available)":
        log(f"WARN: no golden material under {task_dir} — validity / "
            f"golden_recheck will operate without expert reference")
    else:
        log(f"  golden context: {len(golden_text)} chars "
            f"(~{len(golden_text)//4} tokens)")

    # Stage helpers
    def should_skip(name: str) -> bool:
        if not args.resume_from:
            return False
        return stages.ALL_STAGES.index(name) <= stages.ALL_STAGES.index(args.resume_from)

    def sanity(stats: dict, name: str) -> None:
        if "input" in stats and "output" in stats:
            i, o = stats["input"], stats["output"]
            if i > 0 and (o < 0.5 * i or o > 3 * i):
                log(f"WARN [{name}]: output {o} outside 0.5-3x input {i}")

    def run_stage(
        name: str,
        fn: Callable[[], StageResult],
        *,
        dump_from_stats: dict | None = None,
    ) -> bool:
        """Run one stage. Returns True iff --stop-after fires.

        `fn()` must return a StageResult.
        If `.audit` is non-None, it is dumped to `<name>_audit.json`.

        `dump_from_stats` is for stages that embed bulky audit data in `stats`
        instead of using StageResult.audit:
            {"file.json": "key"}      -> dump stats.pop(key, []) as the file
            {"file.json": ["k1","k2"]} -> bundle several keys into a single dict
        """
        if should_skip(name):
            return args.stop_after == name

        t0 = time.time()
        result = fn()
        items[:] = result.items
        stats = result.stats
        stats["wall_s"] = round(time.time() - t0, 1)

        # Stage's own audit dict (from StageResult.audit).
        if result.audit is not None:
            (out_dir / f"{name}_audit.json").write_text(
                json.dumps(result.audit, indent=2))

        # Stages that embed audit data in stats: pop keys and write file.
        for filename, spec in (dump_from_stats or {}).items():
            if isinstance(spec, str):
                payload = stats.pop(spec, [])
            else:
                payload = {k: stats.pop(k, []) for k in spec}
            (out_dir / filename).write_text(json.dumps(payload, indent=2))

        if name in stages.NORMALIZE_AFTER:
            rubric.normalize_weights(items, target_total)
        rubric.renumber(items)
        log(f"step [{name}]: {stats}")
        sanity(stats, name)
        # Snapshot stats for writer_feedback's post-run summary.
        stage_stats[name] = dict(stats)
        rubric.save(items, out_dir / f"rubric.after_{name}.json")
        return args.stop_after == name

    # Stages
    if run_stage("destack", lambda: stages.destack.run(items)):
        write_log(); return 0
    if run_stage("destack_fixup", lambda: stages.destack_fixup.run(items)):
        write_log(); return 0
    if run_stage("destack_collapse", lambda: stages.destack_collapse.run(items),
                 dump_from_stats={"destack_collapse_audit.json": "decisions"}):
        write_log(); return 0

    # Snapshot pre-validity items so golden_recheck can rescue false drops.
    items_before_validity = [RubricItem.from_dict(it.to_dict()) for it in items]
    if run_stage("validity",
                 lambda: stages.validity.run(items, instruction, golden_text)):
        write_log(); return 0

    # golden_recheck: only fires when validity dropped items and golden_text exists.
    if not should_skip("golden_recheck"):
        kept_ids = {it.id for it in items}
        dropped = [it for it in items_before_validity if it.id not in kept_ids]
        if dropped and golden_text:
            def _gr_run() -> StageResult:
                gr = stages.golden_recheck.run(dropped, golden_text)
                (out_dir / "golden_recheck_verdicts.json").write_text(
                    json.dumps(gr.stats.pop("verdicts", []), indent=2))
                return StageResult(items=items + gr.items, stats=gr.stats)
            if run_stage("golden_recheck", _gr_run):
                write_log(); return 0
        else:
            log("step [golden_recheck]: skipped (no validity drops or no golden_solution.md)")
            rubric.save(items, out_dir / "rubric.after_golden_recheck.json")
    if args.stop_after == "golden_recheck":
        write_log(); return 0

    if run_stage("graderability", lambda: stages.graderability.run(items)):
        write_log(); return 0
    if run_stage("dedup", lambda: stages.dedup.run(items)):
        write_log(); return 0
    if run_stage(
        "overfit_check",
        lambda: stages.overfit_check.run(items, task_dir),
        dump_from_stats={"overfit_check_audit.json": [
            "verdicts", "events",
            "pending_fix_instruction", "pending_fix_environment",
        ]},
    ):
        write_log(); return 0
    if run_stage("artifact_grounding",
                 lambda: stages.artifact_grounding.run(items, task_dir)):
        write_log(); return 0
    if run_stage("golden_prune",
                 lambda: stages.golden_prune.run(items, task_dir, out_dir=out_dir)):
        write_log(); return 0
    if run_stage("alignment_polish",
                 lambda: stages.alignment_polish.run(items),
                 dump_from_stats={"alignment_polish_audit.json": "decisions"}):
        write_log(); return 0
    if run_stage("contradiction_check",
                 lambda: stages.contradiction_check.run(items)):
        write_log(); return 0
    if run_stage("contradiction_resolve",
                 lambda: stages.contradiction_resolve.run(
                     items, out_dir / "contradiction_audit.json"),
                 dump_from_stats={"contradiction_resolve_audit.json": "decisions"}):
        write_log(); return 0
    if run_stage("post_resolve_cleanup",
                 lambda: stages.post_resolve_cleanup.run(items)):
        write_log(); return 0
    if run_stage("grade_trajectories", lambda: stages.grade_trajectories.run(
        items, task_dir, out_dir,
        batch_size=args.batch_size,
        thinking_budget=args.thinking_budget,
        max_parallel=args.max_parallel,
    )):
        write_log(); return 0

    # calibrate: terminal. Writes rubric.final.json (not after_calibrate).
    if not should_skip("calibrate"):
        t0 = time.time()
        result = stages.calibrate.run(
            items, task_dir, out_dir=out_dir,
            weight_method=args.weight_method,
        )
        items[:] = result.items
        stats = result.stats
        stats["wall_s"] = round(time.time() - t0, 1)
        rubric.renumber(items)
        log(f"step [calibrate]: {stats}")
        stage_stats["calibrate"] = dict(stats)
        rubric.save(items, out_dir / "rubric.final.json")

    # Generate the writer-facing summary now that the final rubric exists.
    try:
        fb_path = writer_feedback.generate(initial_items, items, stage_stats, out_dir)
        log(f"wrote writer feedback: {fb_path.name}")
    except Exception as exc:  # noqa: BLE001
        log(f"WARN: writer_feedback.generate failed: {exc}")

    write_log()
    return 0


if __name__ == "__main__":
    sys.exit(main())
