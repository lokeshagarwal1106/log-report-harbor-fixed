"""Grades the latest attempt per combo via first_pass -> recheck -> reconcile, writing rubric.graded.json. No-ops if evals/ is missing."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..infra import adapter
from ..grading import grader as _grader
from ..grading import recheck as _recheck
from ..grading import reconcile as _reconcile
from ..grading.trajectory import render_full
from ..models import RubricItem, StageResult

def _rubric_item_to_criterion(it: RubricItem) -> dict:
    """Convert a RubricItem to the grader's expected {id, title, check_prompt} dict."""
    return {
        "id": str(it.id),
        "title": it.criterion,
        # description is the longer explanation; fall back to the criterion
        # text when missing so the grader still has something to anchor on.
        "check_prompt": it.description or it.criterion,
    }

def _trajectory_text(traj_path: Path) -> str:
    """Render the trajectory.json into the linear text format the grader sees.

    Uses the rubric_qc/golden_summarizer.py render_full() which produces a
    deterministic chronological transcript of every step's message, command,
    and observation. Identical format to what gdm's eval_grader feeds the LLM.
    """
    return render_full(traj_path)

def run(items: list[RubricItem], task_dir: Path, out_dir: Path,
        *, batch_size: int = 5, thinking_budget: int = 0,
        max_parallel: int = 8) -> StageResult:
    """Grade `items` against every (combo, latest-attempt) trajectory.

    Returns (items unchanged, stats). Side effects: writes rubric.graded.json
    into out_dir, plus per-combo checkpoints under out_dir/grade/.

    items pass through unchanged — this stage produces per-item evidence
    rather than modifying the rubric.
    """
    stats: dict = {
        "input": len(items),
        "output": len(items),
        "combos_found": 0,
        "combos_graded": 0,
        "per_combo": {},
    }

    trajectory_paths = adapter.find_trajectory_paths(task_dir)
    stats["combos_found"] = len(trajectory_paths)

    if not trajectory_paths:
        print("WARN [grade_trajectories]: no trajectories found under "
              f"evals/{task_dir.name}/, skipping.", file=sys.stderr)
        return StageResult(items=items, stats=stats)

    criteria = [_rubric_item_to_criterion(it) for it in items]
    criteria_ids = [c["id"] for c in criteria]

    ckpt_dir = out_dir / "grade"
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    evaluations: dict[str, dict] = {}
    per_combo_stats: dict[str, dict] = {}

    for combo_name, traj_path in trajectory_paths.items():
        print(f"[grade_trajectories] {combo_name}  loading {traj_path}",
              file=sys.stderr)
        trajectory_text = _trajectory_text(traj_path)

        # First pass — batched.
        fp = _grader.grade_trajectory(
            trajectory_text, criteria,
            batch_size=batch_size,
            thinking_budget=thinking_budget,
            max_parallel=max_parallel,
        )
        (ckpt_dir / f"{combo_name}.first_pass.json").write_text(json.dumps(fp, indent=2))
        fp_stats = fp["stats"]
        print(f"  first_pass: {fp_stats['calls']} calls "
              f"missing={len(fp_stats['missing_verdicts'])} "
              f"parse_errors={fp_stats['parse_errors']}", file=sys.stderr)

        # Recheck — failed criteria only.
        failed_ids = [
            cid for cid in criteria_ids
            if not _reconcile.is_pass(fp["verdicts"].get(cid, {}))
        ]
        failed_criteria = [c for c in criteria if c["id"] in failed_ids]
        if failed_criteria:
            rc = _recheck.recheck_failures(
                trajectory_text, failed_criteria,
                thinking_budget=thinking_budget,
                max_parallel=max_parallel,
            )
            (ckpt_dir / f"{combo_name}.recheck.json").write_text(json.dumps(rc, indent=2))
            rc_stats = rc["stats"]
            print(f"  recheck: {rc_stats['calls']} calls "
                  f"parse_errors={rc_stats['parse_errors']}", file=sys.stderr)
        else:
            rc = {"verdicts": {}, "stats": {"calls": 0, "criteria": 0}}
            print("  recheck: 0 failures, skipping", file=sys.stderr)

        # Reconcile.
        reconciled = _reconcile.reconcile(fp, rc, criteria_ids)
        summary = _reconcile.summarize(reconciled)
        print(f"  reconcile: {summary['pass']}/{summary['criteria']} pass "
              f"({summary['pass_rate']:.1%})  revised={summary['revised_from_fail']}",
              file=sys.stderr)

        evaluations[combo_name] = reconciled
        per_combo_stats[combo_name] = {
            "first_pass": fp_stats,
            "recheck": rc["stats"],
            "summary": summary,
        }
        stats["combos_graded"] += 1

    stats["per_combo"] = per_combo_stats

    # Final per-item, per-combo verdict file.
    graded = {
        "task": task_dir.name,
        "n_items": len(items),
        "items": [it.to_dict() for it in items],
        "evaluations": evaluations,
        "stats": per_combo_stats,
    }
    (out_dir / "rubric.graded.json").write_text(json.dumps(graded, indent=2))

    return StageResult(items=items, stats=stats)
