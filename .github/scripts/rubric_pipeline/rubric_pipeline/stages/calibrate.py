"""Criticality calibration: LLM-score items on 3 axes -> weights, then (if grade_trajectories ran) iteratively prune until count + mean land in target bands."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..infra import adapter, llm
from ..rubric import renumber
from ..models import RubricItem, StageResult


# Constants
TARGET_COUNT_LOW  = 10
TARGET_COUNT_HIGH = 25

WEIGHT_MIN = 1
WEIGHT_MAX = 5

# z_score thresholds = inverse-normal CDF cut points; adapts to skew, unlike the rank-quota method below.
WEIGHT_ZSCORE_THRESHOLDS = [
    ( 1.25, 5),          # P(z >= 1.25) ~= 11%
    ( 0.50, 4),          # cumulative ~= 31%
    ( 0.10, 3),          # cumulative ~= 46%
    (-0.50, 2),          # cumulative ~= 69%
    (float("-inf"), 1),  # bottom ~31%
]

WEIGHT_QUOTA = [
    (0.10, 5),           # top 10% by composite
    (0.25, 4),           # next 15% (cumulative 25%)
    (0.45, 3),           # next 20% (cumulative 45%)
    (0.70, 2),           # next 25% (cumulative 70%)
    (1.00, 1),           # bottom 30% (cumulative 100%)
]

DEFAULT_WEIGHT_METHOD = "z_score"

# Target submission-score band (Phase 2 drop-to-band).
SCORE_BAND_LOW  = 0.35
SCORE_BAND_HIGH = 0.55

# Phase 2 needs enough submissions to extract real signal; below this the
# binary pass_rates are noise and we skip drop-to-band.
MIN_DISCRIMINATION_SUBMISSIONS = 5

CRITICALITY_PARALLEL_DEFAULT = 6

PROMPT_TMPL = (Path(__file__).resolve().parent.parent
               / "prompts" / "calibrate.md").read_text(encoding="utf-8")


# Grade-trajectories pass-through
def _load_graded_verdicts(out_dir: Path) -> dict | None:
    """Load rubric.graded.json (from grade_trajectories). None if absent."""
    p = out_dir / "rubric.graded.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(f"WARN [calibrate]: could not load {p}: {exc}", flush=True)
        return None


def _pass_data_from_graded(
    items: list[RubricItem],
    graded: dict,
) -> tuple[dict[int, float], dict[int, list[bool]], int]:
    """Convert grade_trajectories verdicts into (pass_rate, per_sub_per_item, n_subs).

    One combo = one submission. Combos are sorted by name for determinism.
    """
    evaluations = graded.get("evaluations", {})
    combos = sorted(evaluations.keys())
    n_subs = len(combos)
    per_sub_per_item: dict[int, list[bool]] = {it.id: [] for it in items}
    pass_rate: dict[int, float] = {}

    for it in items:
        cid = str(it.id)
        passes = 0
        results: list[bool] = []
        for combo in combos:
            verdict = evaluations.get(combo, {}).get(cid, {})
            passed = bool(verdict.get("pass"))
            results.append(passed)
            if passed:
                passes += 1
        per_sub_per_item[it.id] = results
        if n_subs > 0:
            pass_rate[it.id] = passes / n_subs

    return pass_rate, per_sub_per_item, n_subs


# Criticality scoring (Phase 1, LLM-driven)
def _load_task_metadata(task_dir: Path) -> dict[str, str]:
    """Read task.toml [metadata]; substitute `(unspecified)` for any missing field."""
    out = {
        "domain":    "(unspecified)",
        "subdomain": "(unspecified)",
        "task_type": "(unspecified)",
        "level":     "(unspecified)",
    }
    toml_path = task_dir / "task.toml"
    if toml_path.is_file():
        try:
            try:
                import tomllib            # stdlib, Python 3.11+
            except ImportError:
                import tomli as tomllib   # PyPI fallback for 3.9 / 3.10
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"WARN [calibrate]: could not parse {toml_path}: {exc}", flush=True)
            data = {}
        meta = data.get("metadata", {}) if isinstance(data, dict) else {}
        for k in out:
            v = meta.get(k)
            if v is not None:
                out[k] = str(v)
    return out


CACHE_SPLIT_MARKER = "<!-- CACHE_SPLIT"  # everything below is per-criterion (variable)


def _build_cached_prefix(instruction: str, golden_ctx: str,
                         task_meta: dict[str, str]) -> str:
    """Build the per-task cached portion of the prompt — substituted once per
    task, shared across all per-item calls."""
    header, _, _tail = PROMPT_TMPL.partition(CACHE_SPLIT_MARKER)
    return (header
            .replace("{domain}",         task_meta["domain"])
            .replace("{subdomain}",      task_meta["subdomain"])
            .replace("{task_type}",      task_meta["task_type"])
            .replace("{level}",          task_meta["level"])
            .replace("{instruction}",    instruction)
            .replace("{golden_context}", golden_ctx))


def _build_per_item_suffix(item: RubricItem) -> str:
    """Build the per-criterion variable portion — different for every call."""
    _, _, tail = PROMPT_TMPL.partition(CACHE_SPLIT_MARKER)
    # Drop the marker comment's closing line, keep everything after.
    _, _, body = tail.partition("-->\n")
    return (body
            .replace("{id}",          str(item.id))
            .replace("{category}",    item.category or "")
            .replace("{criterion}",   item.criterion)
            .replace("{description}", item.description or ""))


def _score_criticality_one(item: RubricItem, *,
                           cached_prefix: str,
                           ) -> tuple[dict, object]:
    """Single per-item LLM call. Cached prefix carries instruction + golden + scoring rules; per-criterion suffix varies."""
    resp = llm.call_with_cache(
        system="You score rubric items on criticality and fit. Output JSON only.",
        trajectory=cached_prefix,
        batch=_build_per_item_suffix(item),
        max_tokens=1024,
        thinking_budget=0,
    )
    try:
        obj = llm.parse_json(resp.text)
        if not isinstance(obj, dict):
            obj = {"parse_error": "non-dict", "raw": resp.text[:400]}
    except Exception as exc:
        obj = {"parse_error": str(exc)[:200], "raw": resp.text[:400]}
    obj["_id"] = str(item.id)
    return obj, resp


def _score_criticality_all(items: list[RubricItem], task_dir: Path,
                           *, max_parallel: int
                           ) -> tuple[dict[int, dict], dict]:
    """Score every item. First call sequential to warm the prompt cache, then
    fire the rest in parallel."""
    stats = {
        "items": len(items),
        "calls": 0,
        "input_tokens": 0, "output_tokens": 0,
        "cache_creation_tokens": 0, "cache_read_tokens": 0,
        "parse_errors": 0,
    }
    if not items:
        return {}, stats

    instr_path = task_dir / "instruction.md"
    instruction = (instr_path.read_text(encoding="utf-8")
                   if instr_path.is_file() else "(no instruction)")
    golden_ctx = adapter.golden_context(
        task_dir,
        include_solution_code=True,
        include_verifier=False,
        include_structural_check=False,
        include_browsing_sources=False,
    )
    task_meta = _load_task_metadata(task_dir)
    cached_prefix = _build_cached_prefix(instruction, golden_ctx, task_meta)

    def _accumulate(verdict: dict, resp) -> None:
        stats["calls"] += 1
        stats["input_tokens"]          += resp.input_tokens
        stats["output_tokens"]         += resp.output_tokens
        stats["cache_creation_tokens"] += resp.cache_creation_tokens
        stats["cache_read_tokens"]     += resp.cache_read_tokens
        if "parse_error" in verdict:
            stats["parse_errors"] += 1

    first_v, first_r = _score_criticality_one(items[0], cached_prefix=cached_prefix)
    _accumulate(first_v, first_r)
    verdicts = [first_v]

    if len(items) > 1:
        with ThreadPoolExecutor(max_workers=max_parallel) as ex:
            results = list(ex.map(
                lambda it: _score_criticality_one(it, cached_prefix=cached_prefix),
                items[1:]))
        for v, r in results:
            _accumulate(v, r)
            verdicts.append(v)

    return {it.id: v for it, v in zip(items, verdicts)}, stats


# Composite + weight assignment
def _clamp_score(v) -> int:
    """Map an LLM-returned score to an int in [1, 10]. Junk -> 5 (neutral)."""
    try:
        x = int(round(float(v)))
    except (TypeError, ValueError):
        return 5
    return max(1, min(10, x))


def _composite(s: dict) -> float:
    """(criticality * subdomain_fit * task_type_fit) / 1000 ∈ [0.001, 1.0]."""
    c  = _clamp_score(s.get("criticality"))
    sf = _clamp_score(s.get("subdomain_fit"))
    tf = _clamp_score(s.get("task_type_fit"))
    return (c * sf * tf) / 1000.0


def _zscore(values: list[float]) -> tuple[float, float, list[float]]:
    """(mean, std, z_scores). std defaults to 1.0 on zero-variance input."""
    if not values:
        return 0.0, 1.0, []
    mu = sum(values) / len(values)
    var = sum((v - mu) ** 2 for v in values) / len(values)
    sigma = var ** 0.5 if var > 0 else 1.0
    return mu, sigma, [(v - mu) / sigma for v in values]


def _weight_from_zscore(z: float) -> int:
    for threshold, w in WEIGHT_ZSCORE_THRESHOLDS:
        if z >= threshold:
            return w
    return WEIGHT_MIN  # unreachable given the -inf sentinel


def _weight_from_rank(rank: int, n: int) -> int:
    """Rank-quota assignment: 1-based rank vs cumulative-fraction thresholds."""
    frac = (rank + 1) / n
    for threshold, w in WEIGHT_QUOTA:
        if frac <= threshold + 1e-9:
            return w
    return WEIGHT_MIN


def _assign_weights(items: list[RubricItem],
                    scores_by_id: dict[int, dict],
                    *, method: str) -> list[dict]:
    """Sort by composite desc, assign weights via `method`, mutate items, return audit.

    method='z_score' — bucket by composite's z-score against the rubric distribution.
    method='quota'   — bucket by rank-fraction (top X% → weight Y).

    Side effects: writes `item.weight`, appends to `item.transformations`,
    monkey-patches `item._audit_row` so the caller can rebuild audit after a
    later sort/renumber.
    """
    if not items:
        return []

    composites = [_composite(scores_by_id.get(it.id, {})) for it in items]
    mu, sigma, z_scores = _zscore(composites)

    enriched = []
    for i, it in enumerate(items):
        s = scores_by_id.get(it.id, {})
        enriched.append({
            "item":          it,
            "criticality":   _clamp_score(s.get("criticality")),
            "subdomain_fit": _clamp_score(s.get("subdomain_fit")),
            "task_type_fit": _clamp_score(s.get("task_type_fit")),
            "composite":     composites[i],
            "z_score":       z_scores[i],
            "reasoning": {
                "criticality":   (s.get("criticality_reason")   or "")[:300],
                "subdomain_fit": (s.get("subdomain_fit_reason") or "")[:300],
                "task_type_fit": (s.get("task_type_fit_reason") or "")[:300],
            },
            "parse_error": s.get("parse_error"),
        })

    enriched.sort(key=lambda e: (-e["composite"], e["item"].id))
    n = len(items)

    audit: list[dict] = []
    for rank, e in enumerate(enriched):
        weight = (_weight_from_zscore(e["z_score"]) if method == "z_score"
                  else _weight_from_rank(rank, n))
        old_w = e["item"].weight
        e["item"].weight = weight
        e["item"].transformations.append(
            f"calibrate:criticality={e['criticality']} "
            f"subdomain_fit={e['subdomain_fit']} "
            f"task_type_fit={e['task_type_fit']} "
            f"composite={e['composite']:.3f} "
            f"z={e['z_score']:.2f} rank={rank+1}/{n} "
            f"weight_{old_w}->{weight}"
        )
        row = {
            "id":            e["item"].id,
            "category":      e["item"].category,
            "title":         e["item"].criterion[:160],
            "rank":          rank + 1,
            "total":         n,
            "criticality":   e["criticality"],
            "subdomain_fit": e["subdomain_fit"],
            "task_type_fit": e["task_type_fit"],
            "composite":     round(e["composite"], 4),
            "z_score":       round(e["z_score"], 3),
            "weight_pre":    old_w,
            "weight_final": weight,
            "reasoning":     e["reasoning"],
            "parse_error":   e["parse_error"],
            "_dist_mean":    round(mu, 4),
            "_dist_std":     round(sigma, 4),
        }
        e["item"]._audit_row = row
        audit.append(row)

    return audit


# Drop-to-band (Phase 2)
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
    """Drop items until count ∈ [LOW, HIGH] AND mean ∈ [BAND_LOW, BAND_HIGH].

    Priority each iteration:
      - count > HIGH: drop the lowest-weight item.
      - mean  > HIGH: drop a "least-important easy" item (pass_rate>0.5, low weight).
      - mean  < LOW:  drop a "least-important hard" item (pass_rate<0.5, low weight).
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


# Stage entry point
def run(items: list[RubricItem], task_dir: Path, out_dir: Path | None = None,
        *, max_parallel: int = CRITICALITY_PARALLEL_DEFAULT,
        weight_method: str = DEFAULT_WEIGHT_METHOD,
        ) -> StageResult:
    """Phase 1 (criticality scoring + weight assignment) then Phase 2 (drop-to-band)
    when rubric.graded.json is available. Writes calibrate_analysis.json."""
    if weight_method not in ("z_score", "quota"):
        print(f"WARN [calibrate]: unknown weight_method={weight_method!r}, "
              f"using {DEFAULT_WEIGHT_METHOD!r}", flush=True)
        weight_method = DEFAULT_WEIGHT_METHOD

    stats: dict = {
        "input": len(items), "output": 0,
        "mode": "criticality_" + weight_method,
        "weight_assignment": weight_method,
        "criticality_calls": 0,
        "criticality_parse_errors": 0,
        "submissions_found": 0,
        "submissions_scored": 0,
        "mean_score": None,
        "in_band": None,
    }
    if not items:
        return StageResult(items=items, stats=stats)

    # Phase 1: criticality scoring + weight assignment
    scores_by_id, scoring_stats = _score_criticality_all(
        items, task_dir, max_parallel=max_parallel)
    stats["criticality_calls"]              = scoring_stats["calls"]
    stats["criticality_parse_errors"]       = scoring_stats["parse_errors"]
    stats["criticality_input_tokens"]       = scoring_stats["input_tokens"]
    stats["criticality_output_tokens"]      = scoring_stats["output_tokens"]
    stats["criticality_cache_read_tokens"]  = scoring_stats["cache_read_tokens"]

    all_audit_rows = _assign_weights(items, scores_by_id, method=weight_method)

    # Phase 2: optional drop-to-band when graded.json is present
    pass_rate: dict[int, float] = {}
    per_sub_per_item: dict[int, list[bool]] = {}
    n_subs = 0
    drop_log: list[dict] = []
    combos_list: list[str] = []

    graded = _load_graded_verdicts(out_dir) if out_dir is not None else None
    if graded is not None:
        pass_rate, per_sub_per_item, n_subs = _pass_data_from_graded(items, graded)
        combos_list = sorted(graded.get("evaluations", {}).keys())
        stats["submissions_found"]  = n_subs
        stats["submissions_scored"] = n_subs

        if n_subs >= MIN_DISCRIMINATION_SUBMISSIONS:
            print(f"[calibrate] drop-to-band on {n_subs} combos", flush=True)
            items, drop_log = _drop_to_band(
                items, pass_rate, per_sub_per_item, n_subs, stats)
            mean = _mean_submission_score(items, per_sub_per_item, n_subs)
            if mean is not None:
                stats["mean_score"] = round(mean, 4)
                stats["in_band"] = SCORE_BAND_LOW <= mean <= SCORE_BAND_HIGH
                if not stats["in_band"]:
                    print(
                        f"WARN [calibrate]: mean {mean:.2f} outside band "
                        f"[{SCORE_BAND_LOW:.0%}, {SCORE_BAND_HIGH:.0%}] "
                        f"(count_floor={stats.get('count_floor_hit', False)}, "
                        f"band_unreachable={stats.get('band_unreachable', False)}).",
                        flush=True,
                    )
        else:
            # Still compute mean as informational signal at low N.
            mean = _mean_submission_score(items, per_sub_per_item, n_subs) if n_subs else None
            if mean is not None:
                stats["mean_score"] = round(mean, 4)
                stats["in_band"]    = SCORE_BAND_LOW <= mean <= SCORE_BAND_HIGH
            print(f"[calibrate] only {n_subs} combo(s) — skipping drop-to-band "
                  f"(need >= {MIN_DISCRIMINATION_SUBMISSIONS}); criticality weights stand",
                  flush=True)
    elif out_dir is not None:
        print("[calibrate] no rubric.graded.json — phase 2 skipped; "
              "criticality weights stand", flush=True)

    if len(items) < TARGET_COUNT_LOW:
        print(f"WARN [calibrate]: only {len(items)} items remain "
              f"(target {TARGET_COUNT_LOW}-{TARGET_COUNT_HIGH}).", flush=True)

    # Sort survivors by weight desc + renumber so id=1 is highest-weight
    def _sort_key(it):
        row = getattr(it, "_audit_row", None)
        composite = row["composite"] if row else 0.0
        return (-it.weight, -composite, it.id)
    items.sort(key=_sort_key)
    survivor_rows_before = {id(getattr(it, "_audit_row", None)) for it in items}
    renumber(items)
    for it in items:
        row = getattr(it, "_audit_row", None)
        if row is not None:
            row["id"] = it.id

    # Reorder audit: survivors first (in new weight-desc order), dropped last.
    survivor_audit = [it._audit_row for it in items
                      if getattr(it, "_audit_row", None) is not None]
    dropped_audit = [r for r in all_audit_rows if id(r) not in survivor_rows_before]
    for r in survivor_audit: r["dropped"] = False
    for r in dropped_audit:  r["dropped"] = True
    criticality_audit = survivor_audit + dropped_audit

    # Write the audit JSON
    if out_dir is not None:
        analysis = {
            "mode":                  stats["mode"],
            "weight_method":         weight_method,
            "submissions_found":     n_subs,
            "submissions_scored":    n_subs,
            "mean_submission_score": stats["mean_score"],
            "in_band":               stats["in_band"],
            "weight_thresholds": (
                [{"z_min": (None if t == float("-inf") else t), "weight": w}
                 for t, w in WEIGHT_ZSCORE_THRESHOLDS]
                if weight_method == "z_score"
                else [{"cumulative_fraction": f, "weight": w} for f, w in WEIGHT_QUOTA]
            ),
            "criticality_scores":  criticality_audit,
            "per_item_pass_rate":  {str(iid): rate for iid, rate in pass_rate.items()},
            "drop_log":            drop_log,
            "submissions":         combos_list,
        }
        (out_dir / "calibrate_analysis.json").write_text(json.dumps(analysis, indent=2))

    stats["output"] = len(items)
    return StageResult(items=items, stats=stats)
