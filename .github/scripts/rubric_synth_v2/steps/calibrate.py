"""Stage 6: discriminative calibration.

Scores the rubric against the agent submissions in `tasks/<task>/eval/<model>/`,
adjusts weights based on discrimination signal, and iteratively drops items to
hit a target count and mean-score band.

Requires:
  - `tasks/<task>/eval/<model>/` subdirectories with agent output to score.
  - `tasks/<task>/tests/llm_judge.py` with a per-item schema.

If either is missing the stage degrades to weight rescale + trim only.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from rubric import RubricItem
from .golden_prune import _normalize_per_item


TARGET_COUNT_LOW  = 10
TARGET_COUNT_HIGH = 25

WEIGHT_MIN = 1
WEIGHT_MAX = 5

# Floor on the pass_rate -> weight multiplier. 0.85 caps the empirical
# nudge at ~15% so expert weight stays the dominant signal. Set to 1.0
# to disable pass_rate influence on weight entirely.
DISCRIMINATION_FLOOR = 0.85

# Below this, score-band drops and pass_rate weighting are both skipped —
# binary pass_rate on N=1-2 runs is noise.
MIN_DISCRIMINATION_SUBMISSIONS = 5

# Stable anchor: adjusted weight == EXPERT_WEIGHT_ANCHOR_MAX rounds to
# WEIGHT_MAX. Global (not per-rubric) so the same expert weight maps to
# the same final weight across rubrics. 10 matches the typical upper
# bound of expert weights in tests/rubric.json.
EXPERT_WEIGHT_ANCHOR_MAX = 10

# Target mean-submission-score band. Items get dropped iteratively to land
# inside this band.
SCORE_BAND_LOW  = 0.35
SCORE_BAND_HIGH = 0.55


def _find_submissions(task_dir: Path) -> list[Path]:
    """
    Each subdir under tasks/<task>/eval/ is one model run. The agent's output
    files typically live in a `results/` subdir. Fall back to the model dir.
    """
    eval_dir = task_dir / "eval"
    if not eval_dir.is_dir():
        return []

    submissions: list[Path] = []
    for model_dir in sorted(p for p in eval_dir.iterdir() if p.is_dir()):
        results = model_dir / "results"
        submissions.append(results if results.is_dir() else model_dir)
    return submissions


def _write_temp_rubric(items: list[RubricItem], path: Path) -> None:
    path.write_text(json.dumps({"rubrics": [
        {
            "id": it.id, "category": it.category, "weight": it.weight,
            "criterion": it.criterion, "description": it.description,
            "source": it.source,
        }
        for it in items
    ]}, indent=2))


def _run_judge(judge: Path, rubric: Path, agent_output: Path, result_file: Path) -> dict | None:
    cmd = [
        sys.executable, str(judge),
        "--agent-output", str(agent_output),
        "--rubric", str(rubric),
        "--result-file", str(result_file),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0 or not result_file.exists():
        return None
    try:
        return json.loads(result_file.read_text())
    except json.JSONDecodeError:
        return None


def _per_item_pass_from_verdicts(verdicts: dict) -> dict[int, bool] | None:
    rates = _normalize_per_item(verdicts)
    if rates is None:
        return None
    return {iid: (rate >= 0.5) for iid, rate in rates.items()}


def _discrimination_factor(item: RubricItem, pass_rate: dict[int, float]) -> float:
    """Returns 1.0 at pass_rate=0.5, DISCRIMINATION_FLOOR at pass_rate=0 or 1."""
    pr = pass_rate.get(item.id)
    if pr is None:
        return 1.0
    discrimination = 1.0 - 2.0 * abs(pr - 0.5)
    return DISCRIMINATION_FLOOR + (1.0 - DISCRIMINATION_FLOOR) * discrimination


def _calibrated_weight(item: RubricItem, pass_rate: dict[int, float]) -> float:
    return float(item.weight) * _discrimination_factor(item, pass_rate)


def _apply_adjusted_and_normalize(
    items: list[RubricItem],
    pass_rate: dict[int, float],
    weights_pre: dict[int, int] | None = None,
    expert_weights: dict[int, int] | None = None,
) -> dict[int, dict]:
    """Mutate item.weight to its calibrated 1-5 value, return per-item telemetry.

    Rescale anchor is EXPERT_WEIGHT_ANCHOR_MAX (global), not the per-rubric max,
    so identical expert weights map to identical final weights across rubrics.
    """
    if not items:
        return {}

    item_detail: dict[int, dict] = {}
    for it in items:
        factor = _discrimination_factor(it, pass_rate)
        adj = float(it.weight) * factor
        new_w = max(WEIGHT_MIN, min(WEIGHT_MAX, round(adj * WEIGHT_MAX / EXPERT_WEIGHT_ANCHOR_MAX)))

        pr = pass_rate.get(it.id)
        # Stage 5 should have dropped golden_fail items; flag any that slipped
        # through (e.g. unrecognized judge schema) without penalizing weight.
        golden_tag = ""
        if it.golden_pass_rate is not None and it.golden_pass_rate < 0.5:
            golden_tag = f"_golden_flag({it.golden_pass_rate:.2f})"
        if pr is None:
            it.transformations.append(
                f"calibrate:no_pass_rate_data{golden_tag}_weight_{it.weight}->{new_w}"
            )
        else:
            it.transformations.append(
                f"calibrate:pass_rate={pr:.2f}{golden_tag}_weight_{it.weight}->{new_w}"
            )

        w_pre = weights_pre.get(it.id, it.weight) if weights_pre else it.weight
        expert_w = None
        if expert_weights is not None:
            # Match by origin_id so split/dedup'd items trace back to the source.
            origin = it.origin_id if it.origin_id is not None else it.id
            expert_w = expert_weights.get(origin)

        item_detail[it.id] = {
            "id": it.id,
            "category": it.category,
            "expert_weight": expert_w,
            "weight_at_calibrate_entry": w_pre,
            "pass_rate": pr,
            "golden_pass_rate": it.golden_pass_rate,
            "discrimination_factor": round(factor, 4),
            "adjusted": round(adj, 4),
            "weight_final": new_w,
            "dropped": False,
            "drop_reason": None,
        }
        it.weight = new_w

    return item_detail


def _trim_to_target(items: list[RubricItem]) -> tuple[list[RubricItem], int]:
    """Lowest-weight-first trim when we have no pass-rate data."""
    if len(items) <= TARGET_COUNT_HIGH:
        return items, 0
    items_sorted = sorted(items, key=lambda it: (-it.weight, it.id))
    kept = items_sorted[:TARGET_COUNT_HIGH]
    kept_ids = {it.id for it in kept}
    return [it for it in items if it.id in kept_ids], len(items) - len(kept)


def _mean_submission_score(
    items: list[RubricItem],
    per_sub_per_item: dict[int, list[bool]],
    n_subs: int,
) -> float | None:
    if not items or n_subs == 0:
        return None
    total_w = sum(it.weight for it in items) or 1
    submission_scores = []
    for sub_idx in range(n_subs):
        score = 0.0
        for it in items:
            sub_results = per_sub_per_item.get(it.id, [])
            if sub_idx < len(sub_results) and sub_results[sub_idx]:
                score += it.weight
        submission_scores.append(score / total_w)
    return sum(submission_scores) / len(submission_scores)


def _drop_to_band(
    items: list[RubricItem],
    pass_rate: dict[int, float],
    per_sub_per_item: dict[int, list[bool]],
    n_subs: int,
    stats: dict,
) -> tuple[list[RubricItem], list[dict]]:
    """
    Drop items until count is in [TARGET_COUNT_LOW, TARGET_COUNT_HIGH] AND
    mean submission score is in [SCORE_BAND_LOW, SCORE_BAND_HIGH].

    Priority each iteration: count > HIGH drops lowest-weight; mean > HIGH
    drops the least-important easy item (pass_rate > 0.5, weight then
    -pass_rate as tiebreaker); mean < LOW symmetrically on hard items.
    Never drops below TARGET_COUNT_LOW.
    """
    drop_log: list[dict] = []
    max_iter = max(50, 4 * len(items))
    for _ in range(max_iter):
        n = len(items)
        if n == 0:
            break

        mean = _mean_submission_score(items, per_sub_per_item, n_subs)
        in_count = TARGET_COUNT_LOW <= n <= TARGET_COUNT_HIGH
        in_band  = mean is not None and SCORE_BAND_LOW <= mean <= SCORE_BAND_HIGH
        if in_count and in_band:
            return items, drop_log

        if n <= TARGET_COUNT_LOW:
            stats["count_floor_hit"] = True
            return items, drop_log

        if n > TARGET_COUNT_HIGH:
            target = min(items, key=lambda it: (it.weight, it.id))
            reason = "over_count"
            stats["dropped_over_count"] = stats.get("dropped_over_count", 0) + 1

        elif mean is not None and mean > SCORE_BAND_HIGH:
            candidates = [it for it in items if pass_rate.get(it.id, 0.5) > 0.5]
            if not candidates:
                stats["band_unreachable"] = True
                return items, drop_log
            target = min(candidates, key=lambda it: (it.weight, -pass_rate.get(it.id, 0.5)))
            reason = "score_above_band"
            stats["dropped_score_above_band"] = stats.get("dropped_score_above_band", 0) + 1

        elif mean is not None and mean < SCORE_BAND_LOW:
            candidates = [it for it in items if pass_rate.get(it.id, 0.5) < 0.5]
            if not candidates:
                stats["band_unreachable"] = True
                return items, drop_log
            target = min(candidates, key=lambda it: (it.weight, pass_rate.get(it.id, 0.5)))
            reason = "score_below_band"
            stats["dropped_score_below_band"] = stats.get("dropped_score_below_band", 0) + 1

        else:
            return items, drop_log

        drop_log.append({"id": target.id, "reason": reason})
        items = [it for it in items if it.id != target.id]

    stats["max_iter_hit"] = True
    return items, drop_log


def _build_analysis(
    submissions: list[Path],
    task_dir: Path,
    scored_count: int,
    pass_rate: dict[int, float],
    item_detail: dict[int, dict],
    drop_log: list[dict],
    mean_score: float | None,
    in_band: bool | None,
) -> dict:
    """Build calibrate_analysis.json. `per_item` includes dropped items
    (filter on `dropped: false` for the surviving rubric). `per_item_pass_rate`
    is a v1-schema shim for older consumers.
    """
    for entry in drop_log:
        if entry["id"] in item_detail:
            item_detail[entry["id"]]["dropped"] = True
            item_detail[entry["id"]]["drop_reason"] = entry["reason"]

    cat: dict[str, dict] = defaultdict(lambda: {
        "count_total": 0, "count_kept": 0,
        "weight_pre_sum": 0, "weight_final_sum": 0,
    })
    for d in item_detail.values():
        c = d["category"]
        cat[c]["count_total"] += 1
        cat[c]["weight_pre_sum"] += d["weight_at_calibrate_entry"]
        if not d["dropped"]:
            cat[c]["count_kept"] += 1
            cat[c]["weight_final_sum"] += d["weight_final"]

    total_pre = sum(c["weight_pre_sum"] for c in cat.values()) or 1
    total_final = sum(c["weight_final_sum"] for c in cat.values()) or 1
    per_category: dict[str, dict] = {}
    for name, c in cat.items():
        per_category[name] = {
            **c,
            "weight_pre_mean": round(c["weight_pre_sum"] / c["count_total"], 3) if c["count_total"] else None,
            "weight_final_mean": round(c["weight_final_sum"] / c["count_kept"], 3) if c["count_kept"] else None,
            "weight_pre_share": round(c["weight_pre_sum"] / total_pre, 3),
            "weight_final_share": round(c["weight_final_sum"] / total_final, 3),
        }

    # Golden-fail items: stage 5 should have dropped these. If any are listed
    # here it means stage 5 hit an unrecognized judge schema and skipped its
    # filter — surface them so the task author can fix the judge schema.
    golden_fail = [
        {"id": d["id"], "category": d["category"], "golden_pass_rate": d["golden_pass_rate"]}
        for d in item_detail.values()
        if d["golden_pass_rate"] is not None and d["golden_pass_rate"] < 0.5
    ]

    sub_paths: list[str] = []
    for s in submissions:
        try:
            sub_paths.append(str(s.relative_to(task_dir.parent)))
        except ValueError:
            sub_paths.append(str(s))

    return {
        "submissions": sub_paths,
        "submissions_scored": scored_count,
        "mean_submission_score": mean_score,
        "in_band": in_band,
        "per_item": list(item_detail.values()),
        "per_item_pass_rate": {str(d["id"]): d["pass_rate"] for d in item_detail.values() if d["pass_rate"] is not None},
        "per_category": per_category,
        "golden_fail_items": golden_fail,
        "drop_log": drop_log,
    }


def run(items: list[RubricItem], task_dir: Path, out_dir: Path | None = None) -> tuple[list[RubricItem], dict]:
    stats = {
        "input": len(items), "output": 0,
        "submissions_found": 0, "submissions_scored": 0,
        "trimmed_to_target_count": 0,
        "rescale_mode": None,
        "mean_score": None, "in_band": None,
    }

    weights_pre = {it.id: it.weight for it in items}

    # Original expert weights for telemetry, keyed by id which items track via origin_id.
    expert_weights: dict[int, int] = {}
    expert_rubric_path = task_dir / "tests" / "rubric.json"
    if expert_rubric_path.exists():
        try:
            expert_data = json.loads(expert_rubric_path.read_text())
            for row in expert_data.get("rubrics", []):
                rid = row.get("id")
                w = row.get("weight")
                if rid is not None and w is not None:
                    expert_weights[int(rid)] = int(w)
        except (json.JSONDecodeError, ValueError, TypeError) as e:
            print(f"WARN [calibrate]: could not load expert weights from "
                  f"{expert_rubric_path}: {e}", flush=True)

    submissions = _find_submissions(task_dir)
    stats["submissions_found"] = len(submissions)
    judge = task_dir / "tests" / "llm_judge.py"

    if not submissions or not judge.exists():
        print(
            f"WARN [calibrate]: no submissions or judge missing, "
            f"using importance-only weights (no discrimination signal).",
            flush=True,
        )
        item_detail = _apply_adjusted_and_normalize(items, pass_rate={}, weights_pre=weights_pre, expert_weights=expert_weights)
        stats["rescale_mode"] = "proportional"
        items, trimmed = _trim_to_target(items)
        stats["trimmed_to_target_count"] = trimmed
        stats["output"] = len(items)
        if out_dir is not None:
            analysis = _build_analysis(submissions, task_dir, 0, {}, item_detail, [], None, None)
            (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))
        return items, stats

    per_sub_per_item: dict[int, list[bool]] = {it.id: [] for it in items}
    scored_count = 0

    with tempfile.TemporaryDirectory(prefix="rubric_synth_calibrate_") as td:
        td_path = Path(td)
        temp_rubric = td_path / "rubric.json"
        _write_temp_rubric(items, temp_rubric)

        for i, sub in enumerate(submissions):
            result_file = td_path / f"sub_{i}.json"
            verdicts = _run_judge(judge, temp_rubric, sub, result_file)
            if verdicts is None:
                print(f"WARN [calibrate]: judge failed for {sub.name}", flush=True)
                continue

            per_item = _per_item_pass_from_verdicts(verdicts)
            if per_item is None:
                print(
                    f"WARN [calibrate]: judge for {sub.name} has aggregate-only schema, "
                    f"using importance-only weights.",
                    flush=True,
                )
                item_detail = _apply_adjusted_and_normalize(
                    items, pass_rate={}, weights_pre=weights_pre
                )
                stats["rescale_mode"] = "proportional"
                items, trimmed = _trim_to_target(items)
                stats["trimmed_to_target_count"] = trimmed
                stats["output"] = len(items)
                if out_dir is not None:
                    analysis = _build_analysis(
                        submissions, task_dir, scored_count, {}, item_detail, [], None, None
                    )
                    (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))
                return items, stats

            scored_count += 1
            for it in items:
                if it.id in per_item:
                    per_sub_per_item[it.id].append(per_item[it.id])

    stats["submissions_scored"] = scored_count

    if scored_count == 0:
        print("WARN [calibrate]: all judges failed, using importance-only weights.", flush=True)
        item_detail = _apply_adjusted_and_normalize(items, pass_rate={}, weights_pre=weights_pre, expert_weights=expert_weights)
        stats["rescale_mode"] = "proportional"
        items, trimmed = _trim_to_target(items)
        stats["trimmed_to_target_count"] = trimmed
        stats["output"] = len(items)
        if out_dir is not None:
            analysis = _build_analysis(submissions, task_dir, 0, {}, item_detail, [], None, None)
            (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))
        return items, stats

    pass_rate: dict[int, float] = {}
    for it in items:
        results = per_sub_per_item[it.id]
        if results:
            pass_rate[it.id] = sum(results) / len(results)

    if scored_count < MIN_DISCRIMINATION_SUBMISSIONS:
        print(
            f"WARN [calibrate]: only {scored_count} submission(s) scored "
            f"(threshold {MIN_DISCRIMINATION_SUBMISSIONS}); "
            f"using importance-only weights (pass_rate on small N is noise).",
            flush=True,
        )
        item_detail = _apply_adjusted_and_normalize(items, pass_rate={}, weights_pre=weights_pre, expert_weights=expert_weights)
        stats["rescale_mode"] = "proportional_low_sample"
        items, trimmed = _trim_to_target(items)
        stats["trimmed_to_target_count"] = trimmed
        stats["output"] = len(items)
        if out_dir is not None:
            analysis = _build_analysis(
                submissions, task_dir, scored_count, pass_rate, item_detail, [], None, None
            )
            (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))
        return items, stats

    item_detail = _apply_adjusted_and_normalize(items, pass_rate, weights_pre=weights_pre, expert_weights=expert_weights)
    stats["rescale_mode"] = "discriminative"

    items, drop_log = _drop_to_band(items, pass_rate, per_sub_per_item, scored_count, stats)

    mean = _mean_submission_score(items, per_sub_per_item, scored_count)
    if mean is not None:
        stats["mean_score"] = round(mean, 4)
        stats["in_band"] = SCORE_BAND_LOW <= mean <= SCORE_BAND_HIGH
        if not stats["in_band"]:
            print(
                f"WARN [calibrate]: mean submission score {mean:.2f} outside the "
                f"{SCORE_BAND_LOW:.0%}-{SCORE_BAND_HIGH:.0%} band, couldn't reach via "
                f"drops (count_floor={stats.get('count_floor_hit', False)}, "
                f"band_unreachable={stats.get('band_unreachable', False)}).",
                flush=True,
            )

    if out_dir is not None:
        analysis = _build_analysis(
            submissions, task_dir, scored_count, pass_rate,
            item_detail, drop_log, stats["mean_score"], stats["in_band"],
        )
        (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))

    if len(items) < TARGET_COUNT_LOW:
        print(
            f"WARN [calibrate]: only {len(items)} items remain (target "
            f"{TARGET_COUNT_LOW}-{TARGET_COUNT_HIGH}).",
            flush=True,
        )

    stats["output"] = len(items)
    return items, stats
