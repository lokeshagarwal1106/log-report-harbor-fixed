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
from pathlib import Path

from rubric import RubricItem
from .golden_prune import _normalize_per_item


TARGET_COUNT_LOW  = 10
TARGET_COUNT_HIGH = 25

WEIGHT_MIN = 1
WEIGHT_MAX = 5

# How much the expert's importance weighting is preserved for non-discriminative
# items. 0.4 means even an item with discrimination=0 keeps 40% of its expert
# weight (down-weight, don't delete).
DISCRIMINATION_FLOOR = 0.4

# Additional multiplier applied when the EXPERT solution fails this item
# (golden_pass_rate < 0.5). Stage 5 is non-destructive, so items the golden
# fails are heavily down-weighted here instead of dropped at stage 5. The
# drop-to-band loop then tends to drop them first (lowest weight wins).
GOLDEN_FAIL_PENALTY = 0.4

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


def _prenormalize_weights_to_1_5(items: list[RubricItem]) -> None:
    """Linear rescale current weights to 1-5 before applying discrimination."""
    if not items:
        return
    w_min = min(it.weight for it in items)
    w_max = max(it.weight for it in items)
    span = max(1, w_max - w_min)
    for it in items:
        normalized = (it.weight - w_min) / span
        it.weight = max(WEIGHT_MIN, min(WEIGHT_MAX, round(WEIGHT_MIN + normalized * (WEIGHT_MAX - WEIGHT_MIN))))


def _calibrated_weight(item: RubricItem, pass_rate: dict[int, float]) -> float:
    """Importance times discrimination factor (and golden-fail penalty), as a float."""
    pr = pass_rate.get(item.id)
    if pr is None:
        factor = 1.0
    else:
        discrimination = 1.0 - 2.0 * abs(pr - 0.5)
        factor = DISCRIMINATION_FLOOR + (1.0 - DISCRIMINATION_FLOOR) * discrimination

    if item.golden_pass_rate is not None and item.golden_pass_rate < 0.5:
        factor *= GOLDEN_FAIL_PENALTY

    return float(item.weight) * factor


def _apply_adjusted_and_normalize(items: list[RubricItem], pass_rate: dict[int, float]) -> None:
    """
    Apply discrimination factor, then normalize the spread to 1-5.

    Order matters. Applying the factor before normalization preserves the
    spread. Normalizing first would crush tightly-clustered weights into a
    narrow band that the factor can't recover.
    """
    if not items:
        return

    adjusted = [_calibrated_weight(it, pass_rate) for it in items]
    w_min = min(adjusted)
    w_max = max(adjusted)
    span = w_max - w_min

    for it, adj in zip(items, adjusted):
        if span < 1e-9:
            new_w = (WEIGHT_MIN + WEIGHT_MAX) // 2
        else:
            normalized = (adj - w_min) / span
            new_w = max(WEIGHT_MIN, min(WEIGHT_MAX, round(WEIGHT_MIN + normalized * (WEIGHT_MAX - WEIGHT_MIN))))

        pr = pass_rate.get(it.id)
        golden_tag = ""
        if it.golden_pass_rate is not None and it.golden_pass_rate < 0.5:
            golden_tag = f"_golden_fail({it.golden_pass_rate:.2f})"
        if pr is None:
            it.transformations.append(
                f"calibrate:no_pass_rate_data{golden_tag}_weight_{it.weight}->{new_w}"
            )
        else:
            it.transformations.append(
                f"calibrate:pass_rate={pr:.2f}{golden_tag}_weight_{it.weight}->{new_w}"
            )
        it.weight = new_w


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
) -> list[RubricItem]:
    """
    Iteratively drop items until BOTH:
      count in [TARGET_COUNT_LOW, TARGET_COUNT_HIGH]
      mean submission score in [SCORE_BAND_LOW, SCORE_BAND_HIGH]

    Drop rules per iteration (priority order):
      a) count > HIGH, drop lowest-weight item.
      b) mean > BAND_HIGH, drop item with highest pass-rate.
      c) mean < BAND_LOW, drop item with lowest pass-rate.
      d) never drop below TARGET_COUNT_LOW, stop with whatever state we have.
    """
    max_iter = max(50, 4 * len(items))
    for _ in range(max_iter):
        n = len(items)
        if n == 0:
            break

        mean = _mean_submission_score(items, per_sub_per_item, n_subs)
        in_count = TARGET_COUNT_LOW <= n <= TARGET_COUNT_HIGH
        in_band  = mean is not None and SCORE_BAND_LOW <= mean <= SCORE_BAND_HIGH
        if in_count and in_band:
            return items

        if n <= TARGET_COUNT_LOW:
            stats["count_floor_hit"] = True
            return items

        if n > TARGET_COUNT_HIGH:
            target = min(items, key=lambda it: (it.weight, it.id))
            stats["dropped_over_count"] = stats.get("dropped_over_count", 0) + 1

        elif mean is not None and mean > SCORE_BAND_HIGH:
            candidates = [it for it in items if pass_rate.get(it.id, 0.5) > 0.5]
            if not candidates:
                stats["band_unreachable"] = True
                return items
            target = max(candidates, key=lambda it: (pass_rate.get(it.id, 0.5), -it.weight))
            stats["dropped_score_above_band"] = stats.get("dropped_score_above_band", 0) + 1

        elif mean is not None and mean < SCORE_BAND_LOW:
            candidates = [it for it in items if pass_rate.get(it.id, 0.5) < 0.5]
            if not candidates:
                stats["band_unreachable"] = True
                return items
            target = min(candidates, key=lambda it: (pass_rate.get(it.id, 0.5), -it.weight))
            stats["dropped_score_below_band"] = stats.get("dropped_score_below_band", 0) + 1

        else:
            return items

        items = [it for it in items if it.id != target.id]

    stats["max_iter_hit"] = True
    return items


def run(items: list[RubricItem], task_dir: Path, out_dir: Path | None = None) -> tuple[list[RubricItem], dict]:
    stats = {
        "input": len(items), "output": 0,
        "submissions_found": 0, "submissions_scored": 0,
        "trimmed_to_target_count": 0,
        "rescale_mode": None,
        "mean_score": None, "in_band": None,
    }

    _prenormalize_weights_to_1_5(items)

    submissions = _find_submissions(task_dir)
    stats["submissions_found"] = len(submissions)
    judge = task_dir / "tests" / "llm_judge.py"

    if not submissions or not judge.exists():
        print(
            f"WARN [calibrate]: no submissions or judge missing, "
            f"normalizing importance-only weights to 1-5 (no discrimination signal).",
            flush=True,
        )
        _apply_adjusted_and_normalize(items, pass_rate={})
        stats["rescale_mode"] = "proportional"
        items, trimmed = _trim_to_target(items)
        stats["trimmed_to_target_count"] = trimmed
        stats["output"] = len(items)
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
                    f"normalizing importance-only weights.",
                    flush=True,
                )
                _apply_adjusted_and_normalize(items, pass_rate={})
                stats["rescale_mode"] = "proportional"
                items, trimmed = _trim_to_target(items)
                stats["trimmed_to_target_count"] = trimmed
                stats["output"] = len(items)
                return items, stats

            scored_count += 1
            for it in items:
                if it.id in per_item:
                    per_sub_per_item[it.id].append(per_item[it.id])

    stats["submissions_scored"] = scored_count

    if scored_count == 0:
        print("WARN [calibrate]: all judges failed, normalizing importance-only weights.", flush=True)
        _apply_adjusted_and_normalize(items, pass_rate={})
        stats["rescale_mode"] = "proportional"
        items, trimmed = _trim_to_target(items)
        stats["trimmed_to_target_count"] = trimmed
        stats["output"] = len(items)
        return items, stats

    pass_rate: dict[int, float] = {}
    for it in items:
        results = per_sub_per_item[it.id]
        if results:
            pass_rate[it.id] = sum(results) / len(results)

    _apply_adjusted_and_normalize(items, pass_rate)
    stats["rescale_mode"] = "discriminative"

    items = _drop_to_band(items, pass_rate, per_sub_per_item, scored_count, stats)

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
        (out_dir / "calibrate_analysis.json").write_text(json.dumps({
            "submissions": [str(s.relative_to(task_dir.parent)) for s in submissions],
            "submissions_scored": scored_count,
            "per_item_pass_rate": {str(k): v for k, v in pass_rate.items()},
            "mean_submission_score": stats["mean_score"],
            "in_band": stats["in_band"],
        }, indent=2))

    if len(items) < TARGET_COUNT_LOW:
        print(
            f"WARN [calibrate]: only {len(items)} items remain (target "
            f"{TARGET_COUNT_LOW}-{TARGET_COUNT_HIGH}).",
            flush=True,
        )

    stats["output"] = len(items)
    return items, stats
