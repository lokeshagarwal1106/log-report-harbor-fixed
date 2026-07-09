"""Post-Harbor layers: validate the rollout outputs."""
from __future__ import annotations

import json
import re
from datetime import datetime
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from qceval.context import Context, RunCell, RunGrid
from qceval.registry import layer
from qceval.result import CheckResult, LayerResult, checks, skip


class Cls(str, Enum):
    VALID = "VALID"
    TIMEOUT = "TIMEOUT"
    REFUSAL = "REFUSAL"
    CRASH = "CRASH"
    MISSING = "MISSING"


_TIMEOUT = ("agenttimeout", "timed out", "timelimitexceeded", "deadlineexceeded")
_REFUSAL = ("stop_reason=refusal", '"stop_reason": "refusal"', "refused to",
            "content policy", "safety filter")
_CRASH = ("rewardfilenotfounderror", "modal.exception", "notfounderror",
          "already shut down", "traceback (most recent call last)")


# Cached so the several post layers don't each re-parse the same result.json /
# trajectory.json per cell.
@lru_cache(maxsize=4096)
def _json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


@lru_cache(maxsize=4096)
def _text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _get(d: Any, *path: str, default=None):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _reward(run: Path):
    # Tries the known Harbor eval layouts: explicit reward file, the result.json
    # verifier breakdown, a run/reward.json, and the per-run README scoreline.
    txt = _text(run / "verifier" / "reward.txt").strip()
    if txt:
        try:
            return float(txt)
        except ValueError:
            pass
    r = _get(_json(run / "result.json") or {}, "verifier_result", "rewards", "reward")
    if isinstance(r, (int, float)):
        return float(r)
    rj = _json(run / "run" / "reward.json") or {}
    for k in ("reward", "score", "final_reward"):
        if isinstance(rj.get(k), (int, float)):
            return float(rj[k])
    m = re.search(r"Final reward\s*\|\s*\*\*([\d.]+)\*\*", _text(run / "README.md"))
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            pass
    return None


_TRAJ_PATHS = ("trajectory.json", "agent/trajectory.json", "run/trajectory.json")


def _trajectory(run: Path) -> Path | None:
    return next((run / rel for rel in _TRAJ_PATHS if (run / rel).exists()), None)


def _n_steps(run: Path):
    for rel in _TRAJ_PATHS:
        t = _json(run / rel)
        if isinstance(t, dict) and isinstance(t.get("steps"), list):
            return len(t["steps"])
    return None


def _duration(res: dict):
    s, f = _get(res, "agent_execution", "started_at"), _get(res, "agent_execution", "finished_at")
    if not (s and f):
        return None
    try:
        fmt = lambda x: datetime.fromisoformat(x.replace("Z", "+00:00"))
        return (fmt(f) - fmt(s)).total_seconds()
    except Exception:
        return None


def classify(cell: RunCell, default_budget: float | None = None) -> tuple[Cls, str]:
    d = cell.path
    if not d.is_dir():
        return Cls.MISSING, "run directory absent"
    res = _json(d / "result.json") or _json(d / "run" / "result.json")
    log = (_text(d / "trial.log") or _text(d / "run" / "trial.log")).lower()
    reward, steps = _reward(d), _n_steps(d)
    if res is None and reward is None and steps is None:
        return Cls.MISSING, "no result/reward/trajectory"
    res = res or {}

    if (m := next((x for x in _TIMEOUT if x in log), None)):
        return Cls.TIMEOUT, f"log marker: {m}"
    # The run rarely echoes its budget, so fall back to the manifest default.
    dur = _duration(res)
    budget = _get(res, "config", "agent", "override_timeout_sec")
    if not isinstance(budget, (int, float)):
        budget = default_budget
    # Only no-reward-near-budget is a timeout: a run that wrote reward=0.0 completed
    # and was scored 0 (a valid hard failure), so it must not be quarantined as TIMEOUT.
    if dur and isinstance(budget, (int, float)) and dur >= budget * 0.985 and reward is None:
        return Cls.TIMEOUT, f"ran {dur:.0f}s vs budget {budget:.0f}s"

    if (m := next((x for x in _REFUSAL if x in log), None)):
        return Cls.REFUSAL, f"log marker: {m.strip()}"
    if steps == 0 or (steps is None and _get(res, "agent_result", "metadata", "n_episodes") == 0):
        return Cls.REFUSAL, "agent produced 0 steps"

    if _get(res, "exception_info") not in (None, {}, ""):
        return Cls.CRASH, f"exception_info: {str(_get(res, 'exception_info'))[:100]}"
    if (m := next((x for x in _CRASH if x in log), None)):
        return Cls.CRASH, f"log marker: {m}"
    if reward is None:
        return Cls.CRASH, "no reward written (verifier did not complete)"

    return Cls.VALID, f"steps={steps}, reward={reward}"


@layer(phase="post", blocking=True)
def run_validity_classifier(ctx: Context) -> LayerResult:
    """Classify each (task, model, run) cell and quarantine the non-VALID ones so
    downstream scoring excludes them instead of coding them as 0 or 1."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    items: list[CheckResult] = []
    quarantine: list[dict] = []
    counts: dict[str, int] = {}
    budget = float(ctx.manifest.agent_timeout_sec) if ctx.manifest.agent_timeout_sec else None
    for cell in cells:
        cls, why = classify(cell, budget)
        counts[cls.value] = counts.get(cls.value, 0) + 1
        passed = cls is Cls.VALID
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=passed,
            detail=f"{cls.value}: {why}",
            fix="" if passed else f"quarantine ({cls.value}); do not score as 0 or 1",
        ))
        if not passed:
            quarantine.append({"task": cell.task, "model": cell.model,
                               "run": cell.run, "classification": cls.value, "why": why})
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    return checks(items, notes=f"{len(cells)} cells: {summary}",
                  extra={"quarantine": quarantine, "counts": counts})


@layer(phase="post", blocking=True)
def capture_integrity(ctx: Context) -> LayerResult:
    """Confirm each run's outputs were really captured: exfil ok, and the
    trajectory is real rather than a stub or reconstruction."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    MIN_BYTES, MIN_STEPS = 1024, 1
    items: list[CheckResult] = []
    for cell in cells:
        d = cell.path
        if not d.is_dir():
            continue  # MISSING is run_validity's job
        manifest = _json(d / "artifacts" / "manifest.json") or _json(d / "run" / "artifacts" / "manifest.json")
        exfil_ok = True
        if isinstance(manifest, list):
            exfil_ok = all(e.get("status") == "ok" for e in manifest if isinstance(e, dict))
        traj = _trajectory(d)
        size = traj.stat().st_size if traj else 0
        steps = _n_steps(d) or 0
        good = exfil_ok and traj is not None and size >= MIN_BYTES and steps >= MIN_STEPS
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=good,
            detail=f"exfil_ok={exfil_ok}, traj_bytes={size}, steps={steps}",
            fix="" if good else "re-run or quarantine; never grade a stub/partial capture",
        ))
    if not items:
        return skip("no present runs to check")
    return checks(items, notes=f"{len(items)} runs checked")


@layer(phase="post", blocking=True)
def completeness_gate(ctx: Context) -> LayerResult:
    """Every expected (task, model, run) cell must be present. Uses the manifest's
    target_models / runs_per_cell when set, else whatever models are on disk."""
    if not ctx.runs:
        return skip("no run grid")
    models = ctx.manifest.target_models or None
    grid = ctx.runs
    if models:
        runs = ctx.manifest.eval_run_subdirs or [
            f"run-{i+1}" for i in range(ctx.manifest.runs_per_cell)]
        grid = RunGrid(ctx.runs.root, expected_models=models, expected_runs=runs)
    items: list[CheckResult] = []
    for cell in grid.cells():
        present = cell.path.is_dir()
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=present, detail="present" if present else "absent",
            fix="" if present else "populate this cell before delivery",
        ))
    if not items:
        return skip("no cells")
    return checks(items, notes=f"{sum(c.passed for c in items)}/{len(items)} cells present")


@layer(phase="post", blocking=False)
def scoring_integrity(ctx: Context) -> LayerResult:
    """Sanity-check the scoring artifacts in each run dir (reward parses)."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    items: list[CheckResult] = []
    for cell in cells:
        rt = cell.path / "verifier" / "reward.txt"
        if not rt.exists():
            continue
        txt = _text(rt).strip()
        try:
            float(txt)
            parses = True
        except ValueError:
            parses = False
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}:reward_parses",
            passed=parses, detail=f"reward.txt={txt!r}",
            fix="" if parses else "reward.txt must be a float",
        ))
    if not items:
        return skip("no scoring artifacts present")
    return checks(items)


@layer(phase="post", blocking=True)
def judge_fail_closed(ctx: Context) -> LayerResult:
    """An infra-confounded cell must not carry a face-value score: a refusal
    scoring 1.0 or a crash scoring 0.0 are the T4241 / T416x defects."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    budget = float(ctx.manifest.agent_timeout_sec) if ctx.manifest.agent_timeout_sec else None
    items: list[CheckResult] = []
    for cell in cells:
        cls, _ = classify(cell, budget)
        if cls is Cls.VALID:
            continue
        reward = _reward(cell.path)
        name = f"{cell.task}/{cell.model}/{cell.run}"
        if cls is Cls.REFUSAL and reward == 1.0:
            items.append(CheckResult(name, False, severity="critical",
                                     detail="REFUSAL scored 1.0 (false pass)",
                                     fix="quarantine refusals; never default no-data to 1.0"))
        elif cls is Cls.CRASH and reward == 0.0:
            items.append(CheckResult(name, False,
                                     detail="CRASH scored 0.0 (false miss)",
                                     fix="treat a crashed verifier as ERROR, not 0"))
        else:
            items.append(CheckResult(name, True, detail=f"{cls.value} not face-valued (reward={reward})"))
    if not items:
        return skip("all cells valid")
    return checks(items, notes=f"{sum(c.passed for c in items)}/{len(items)} confounded cells handled safely")


@layer(phase="post", blocking=True)
def calibration_band(ctx: Context) -> LayerResult:
    """One-sided calibration: the task is a keeper if AT LEAST ONE model's mean
    reward over VALID cells is below the ceiling. It's rejected as too easy only
    when every model scores at or above the ceiling. The ceiling is the upper
    bound of manifest.calibration_band (the lower bound is unused). Confounded
    cells are excluded."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    ceiling = ctx.manifest.calibration_band[1]
    budget = float(ctx.manifest.agent_timeout_sec) if ctx.manifest.agent_timeout_sec else None
    by_model: dict[str, list[float]] = {}
    for cell in cells:
        cls, _ = classify(cell, budget)
        if cls is not Cls.VALID:
            continue
        r = _reward(cell.path)
        if r is not None:
            by_model.setdefault(cell.model, []).append(r)
    if not by_model:
        return skip("no VALID rewards to calibrate over")
    means = {model: sum(rewards) / len(rewards) for model, rewards in by_model.items()}
    easiest = min(means, key=means.get)
    lowest = means[easiest]
    per_model = "; ".join(f"{m}={means[m]:.3f}" for m in sorted(means))
    return checks([CheckResult(
        "calibration_any_model_below_ceiling", lowest < ceiling,
        detail=f"lowest mean {lowest:.3f} ({easiest}) vs ceiling {ceiling} over {len(means)} model(s); {per_model}",
        fix="too easy: every model scored at or above the ceiling; add difficulty or hidden cases",
    )])


@layer(phase="post", blocking=True)
def cross_model_parity(ctx: Context) -> LayerResult:
    """For each task, the instruction snapshot each model saw must be byte-identical.
    Catches the contract/prompt asymmetry from RW retro #7."""
    import hashlib
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    by_task: dict[str, dict[str, str]] = {}
    found_any = False
    for cell in cells:
        # Pick the snapshot deterministically: prefer an exact instruction.md, else the
        # lexicographically-first match — otherwise different models could hash
        # differently-named files and the comparison would be meaningless.
        snaps = sorted(c for c in cell.path.glob("**/*instruction*") if c.is_file())
        snap = next((c for c in snaps if c.name == "instruction.md"), snaps[0] if snaps else None)
        if snap is None:
            continue
        try:
            raw = snap.read_bytes()
        except OSError:
            continue  # removed mid-walk; don't crash the layer
        found_any = True
        h = hashlib.sha256(raw).hexdigest()[:12]
        by_task.setdefault(cell.task, {})[cell.model] = h
    if not found_any:
        return skip("no instruction snapshots in runs (nothing to compare)")
    items: list[CheckResult] = []
    for task, model_hashes in sorted(by_task.items()):
        distinct = set(model_hashes.values())
        items.append(CheckResult(
            f"parity_{task}", len(distinct) == 1,
            detail=f"{len(distinct)} distinct instruction(s) across {len(model_hashes)} models",
            fix="seed identical task context to every model (mount the contract for all)",
        ))
    return checks(items)
