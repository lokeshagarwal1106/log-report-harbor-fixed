"""Drops rubric items the golden solution fails (broken items, not low-importance — drop rather than down-weight so failures surface)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from ..models import RubricItem, StageResult
from ..infra import docker_eval

GOLDEN_PASS_THRESHOLD = 0.5


def _write_temp_rubric(items: list[RubricItem], path: Path) -> None:
    """Strip our audit-trail fields, the verifier doesn't expect them."""
    payload = {
        "rubrics": [
            {
                "id": it.id,
                "category": it.category,
                "weight": it.weight,
                "criterion": it.criterion,
                "description": it.description,
                "source": it.source,
            }
            for it in items
        ]
    }
    path.write_text(json.dumps(payload, indent=2))


# Judge-explanation substrings indicating it lacked evidence (usually llm_judge.py truncating
# code/report text). Treating as FAIL would be a false-negative.
_INCONCLUSIVE_MARKERS = (
    "truncated",
    "not visible",
    "cuts off",
    "code shown is",
    "no visible",
    "code excerpt",
)


def _looks_inconclusive(explanation: str) -> bool:
    """True when the judge's reasoning suggests it lacked full evidence."""
    low = (explanation or "").lower()
    return any(m in low for m in _INCONCLUSIVE_MARKERS)


def _normalize_per_item(verdicts: dict) -> dict[int, float] | None:
    """
    Unify the per-item schemas different tasks use. Returns {id: pass_rate in [0, 1]}
    or None if no per-item structure is present.

    Recognised top-level keys (first non-empty wins):
      - "per_item"          (spin_mint style)
      - "rubric_scores"     (spilc style)
      - "criteria_results"  (magnetic_switchbacks style)
      - "items"             (fallback)

    Recognised per-row id keys:
      - "id" or "criterion_number"

    Recognised per-row outcome shapes:
      - {"awarded": bool}                      to 1.0 / 0.0
      - {"score": int, "weight": int}          to score / weight (clamped [0,1])
      - {"verdict": "PASS" | "FAIL" | ...}     to 1.0 / 0.0

    FAIL verdicts whose explanation looks like "judge couldn't see the code"
    (see `_INCONCLUSIVE_MARKERS`) are treated as 1.0 — the judge had no real
    signal, so we shouldn't drop the item on its word.
    """
    rows = None
    for key in ("per_item", "rubric_scores", "criteria_results", "items"):
        candidate = verdicts.get(key)
        if isinstance(candidate, list) and candidate:
            rows = candidate
            break
    if not rows:
        return None

    out: dict[int, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        iid = row.get("id", row.get("criterion_number"))
        if iid is None:
            continue

        # Pull the judge's reasoning if present — used to detect inconclusive FAILs.
        explanation = (row.get("explanation") or row.get("reasoning")
                       or row.get("reason") or "")
        inconclusive = _looks_inconclusive(explanation)

        if "awarded" in row:
            awarded = bool(row.get("awarded"))
            out[iid] = 1.0 if (awarded or inconclusive) else 0.0
            continue

        score = row.get("score")
        weight = row.get("weight")
        if isinstance(score, (int, float)) and isinstance(weight, (int, float)) and weight > 0:
            rate = max(0.0, min(1.0, score / weight))
            out[iid] = 1.0 if (rate < 0.5 and inconclusive) else rate
            continue

        verdict = row.get("verdict")
        if isinstance(verdict, str):
            is_pass = verdict.strip().upper() == "PASS"
            out[iid] = 1.0 if (is_pass or inconclusive) else 0.0
            continue

    return out or None

def _describe_schema(verdicts: dict) -> str:
    """One-line summary of what we saw at the top level + first row shape."""
    top_keys = sorted(verdicts.keys()) if isinstance(verdicts, dict) else []
    pieces = [f"top-level keys: {top_keys}"]
    for k, v in (verdicts.items() if isinstance(verdicts, dict) else []):
        if isinstance(v, list) and v and isinstance(v[0], dict):
            pieces.append(f"first list at {k!r} (len {len(v)}), row keys: {sorted(v[0].keys())}")
            break
    return ". ".join(pieces)

def _invoke_judge(
    judge_script: Path,
    rubric_path: Path,
    agent_output: Path,
    result_file: Path,
) -> tuple[int, str, str]:
    cmd = [
        sys.executable, str(judge_script),
        "--agent-output", str(agent_output),
        "--rubric", str(rubric_path),
        "--result-file", str(result_file),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return proc.returncode, proc.stdout, proc.stderr

def run(
    items: list[RubricItem],
    task_dir: Path,
    out_dir: Path | None = None,
) -> StageResult:
    """
    Non-destructive: tags items with `golden_pass_rate` instead of dropping.
    `out_dir` is where we save the verifier's full verdict JSON.
    """
    stats = {
        "input": len(items), "output": 0,
        "judge_unavailable": 0,
        "tagged": 0,
        "golden_fail_count": 0,
        "golden_fail_dropped": 0,
        "mean_golden_rate": None,
    }

    judge_script = task_dir / "tests" / "llm_judge.py"
    if not judge_script.exists():
        print(f"WARN [golden_prune]: {judge_script} missing, skipping (no tagging)",
              file=sys.stderr)
        stats["judge_unavailable"] = 1
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    solution_dir = task_dir / "solution"
    if not solution_dir.exists():
        print(f"WARN [golden_prune]: {solution_dir} missing, skipping (no tagging)",
              file=sys.stderr)
        stats["judge_unavailable"] = 1
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    # Resolve agent_output_dir: docker results -> solution/ (if it has report.md) -> skip judge.
    # Running judge on a solution/ that lacks report.md produces all-fail false positives.
    agent_output_dir: Path | None = None
    log = lambda s: print(s, file=sys.stderr, flush=True)
    if out_dir is not None:
        golden_results = docker_eval.ensure_golden_results(
            task_dir, out_dir, log=log)
    else:
        golden_results = None

    if golden_results is not None:
        agent_output_dir = golden_results
        stats["docker_eval"] = "used_golden_results"
    elif (solution_dir / "report.md").is_file():
        # Oracle author already laid out results-style; bare solution/ is fine.
        agent_output_dir = solution_dir
        stats["docker_eval"] = "fell_back_to_solution_with_report"
    else:
        # solution/ would yield empty report.md → false-positive drops.
        # Skip judge; keep all items untagged.
        print("WARN [golden_prune]: Docker exec failed AND solution/ has no "
              "report.md — skipping judge (would produce false positives). "
              "Keeping all items untagged.", file=sys.stderr)
        stats["judge_unavailable"] = 1
        stats["docker_eval"] = "skipped_no_runnable_results"
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    with tempfile.TemporaryDirectory(prefix="rubric_synth_golden_") as td:
        td_path = Path(td)
        temp_rubric = td_path / "rubric.json"
        result_file = td_path / "judge_out.json"
        _write_temp_rubric(items, temp_rubric)

        rc, stdout, stderr = _invoke_judge(judge_script, temp_rubric, agent_output_dir, result_file)
        if rc != 0:
            print(f"WARN [golden_prune]: llm_judge.py exit {rc}", file=sys.stderr)
            print(stderr[-400:], file=sys.stderr)
            stats["output"] = len(items)
            return StageResult(items=items, stats=stats)

        if not result_file.exists():
            print(f"WARN [golden_prune]: judge produced no result file", file=sys.stderr)
            stats["output"] = len(items)
            return StageResult(items=items, stats=stats)

        verdicts = json.loads(result_file.read_text())

    if out_dir is not None:
        (out_dir / "golden_prune_verdicts.json").write_text(json.dumps(verdicts, indent=2))

    per_item_rates = _normalize_per_item(verdicts)

    if per_item_rates is None:
        stats["schema"] = "unrecognized"
        stats["aggregate_score"] = verdicts.get("score_fraction")
        print(
            f"WARN [golden_prune]: could not parse per-item schema. "
            f"{_describe_schema(verdicts)}. "
            f"Keeping all items untagged (aggregate score_fraction="
            f"{verdicts.get('score_fraction')}).",
            file=sys.stderr,
        )
        if out_dir is not None:
            (out_dir / "golden_prune_unrecognized_schema.json").write_text(
                json.dumps(verdicts, indent=2)
            )
        stats["output"] = len(items)
        return StageResult(items=items, stats=stats)

    stats["schema"] = "per_item"

    tagged: list[RubricItem] = []
    rates_seen: list[float] = []
    dropped_ids: list[int] = []
    for it in items:
        rate = per_item_rates.get(it.id)
        if rate is None:
            tagged.append(it)
            continue
        rates_seen.append(rate)
        if rate < GOLDEN_PASS_THRESHOLD:
            stats["golden_fail_count"] += 1
            stats["golden_fail_dropped"] += 1
            dropped_ids.append(it.id)
            print(
                f"INFO [golden_prune]: dropping item {it.id} ({it.category}) "
                f"golden_pass_rate={rate:.2f}",
                file=sys.stderr,
            )
            continue
        new_item = RubricItem(**{
            **it.__dict__,
            "golden_pass_rate": rate,
            "transformations": it.transformations + [f"golden_prune:rate={rate:.2f}"],
        })
        tagged.append(new_item)
        stats["tagged"] += 1

    if rates_seen:
        stats["mean_golden_rate"] = round(sum(rates_seen) / len(rates_seen), 3)
    if dropped_ids:
        stats["golden_fail_dropped_ids"] = dropped_ids

    stats["output"] = len(tagged)
    return StageResult(items=tagged, stats=stats)
