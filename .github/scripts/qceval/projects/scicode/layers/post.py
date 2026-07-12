"""Post-Harbor layers: validate the rollout outputs."""
from __future__ import annotations

import gzip
import json
import math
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
# The agent's CLI died before it could attempt the task. Every one of these was observed
# entering the dataset as a legitimate 0.0 until it was investigated by hand.
_AGENT_ABORT = (
    "invalid stream",                       # gemini-cli: empty model response -> abort
    "exceeded the 32000 output token",      # claude-code: per-response output cap
    "output token maximum",
    "api error",
    "terminal_reason\": \"api_error",
    "401 unauthorized", "authentication_error", "invalid api key",
    "rate_limit", "429 too many requests",
)


# Readers for the REAL eval-cell layout that store_run.py writes:
#
#   eval/<model>/meta.json                  exit_code, final_reward, agent, model, found{}
#   eval/<model>/run/reward.json            final_reward, setup_errors, components{}
#   eval/<model>/run/agent_log.txt          the agent CLI's own log (refusals, API errors)
#   eval/<model>/run/harbor_stdout.txt      the harness log (timeouts, crashes)
#   eval/<model>/run/trajectory.json.gz     GZIPPED trajectory ({"steps": [...]})
#   eval/<model>/results/…                  what the agent produced
#
# The previous readers looked for result.json / trial.log / an UNCOMPRESSED
# trajectory.json — none of which Harbor writes. Every read missed, so no marker could
# ever fire and classify() fell through to VALID for every run: a timed-out, refused or
# crashed run was stamped VALID and averaged into the difficulty calibration. A validity
# classifier that cannot find its inputs must fail LOUD, not fail open — see _artifacts().
@lru_cache(maxsize=4096)
def _json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception:
        return None


@lru_cache(maxsize=4096)
def _text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    except Exception:
        return ""


def _get(d: Any, *path: str, default=None):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _meta(run: Path) -> dict:
    return _json(run / "meta.json") or {}


def _reward_json(run: Path) -> dict:
    return _json(run / "run" / "reward.json") or {}


def _reward(run: Path):
    """final_reward, from the structured artifacts (never scraped from a README).

    A non-finite reward is treated as ABSENT, not as a number. test.sh computes
    0.30*programmatic + 0.70*judge, so a grader returning NaN propagates a NaN into
    reward.txt and on into reward.json — and json round-trips it. Passing that through as
    a float made classify() call the cell VALID, and calibration_band then averaged NaN:
    every comparison against the ceiling is False, so the task was REJECTED as "too easy"
    on the strength of a verifier bug. Returning None instead lets classify() label the
    cell CRASH ("no reward written"), which quarantines it out of the calibration mean.
    """
    for src in (_reward_json(run), _meta(run)):
        v = src.get("final_reward")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            return float(v)
    return None


def _exit_code(run: Path):
    v = _meta(run).get("exit_code")
    return v if isinstance(v, int) else None


def _agent_log(run: Path) -> str:
    """The agent CLI's own log. NOTE: this is full of ordinary Python tracebacks and
    FileNotFoundErrors — the agent writes code, runs it, and fixes what breaks. Scanning
    it for crash markers like "traceback" classifies healthy runs as CRASH (verified: a
    perfectly good gpt-5.4 run was flagged on "notfounderror"). Only ever scan it for
    markers that mean the AGENT ITSELF died: an API abort or a refusal."""
    return _text(run / "run" / "agent_log.txt").lower()


def _harness_log(run: Path) -> str:
    """The harness's log. A traceback HERE means the harness broke — that is a real crash."""
    return _text(run / "run" / "harbor_stdout.txt").lower()


_TRAJ = "run/trajectory.json.gz"


@lru_cache(maxsize=4096)
def _traj_bytes(run: Path) -> int:
    """DECOMPRESSED trajectory size. Sizing the .gz would compare a compressed byte count
    against a threshold meant for JSON."""
    f = run / _TRAJ
    if not f.is_file():
        return 0
    try:
        with gzip.open(f, "rb") as fh:
            return len(fh.read())
    except Exception:
        return 0


@lru_cache(maxsize=4096)
def _n_steps(run: Path):
    f = run / _TRAJ
    if not f.is_file():
        return None
    try:
        with gzip.open(f, "rt", encoding="utf-8", errors="replace") as fh:
            d = json.load(fh)
    except Exception:
        return None
    if isinstance(d, dict) and isinstance(d.get("steps"), list):
        return len(d["steps"])
    if isinstance(d, list):
        return len(d)
    return None


def _artifacts(run: Path) -> list[str]:
    """Which of the expected artifacts this cell actually has. If NONE are present the
    layout is unrecognised and the classifier must ERROR rather than return VALID."""
    found = []
    if (run / "meta.json").is_file():
        found.append("meta.json")
    if (run / "run" / "reward.json").is_file():
        found.append("run/reward.json")
    if (run / "run" / "agent_log.txt").is_file():
        found.append("run/agent_log.txt")
    if (run / _TRAJ).is_file():
        found.append(_TRAJ)
    return found


def classify(cell: RunCell) -> tuple[Cls, str]:
    """Label a run so a broken one is never scored as a genuine scientific failure.

    Ordering matters: a run that died (timeout / refusal / crash) usually ALSO has a
    reward of 0.0, because test.sh writes 0.0 upfront so a killed verifier still yields a
    number. So a 0.0 reward proves nothing on its own — the log markers and the exit code
    are what separate "the model tried and failed" from "the run never happened".
    """
    d = cell.path
    if not d.is_dir():
        return Cls.MISSING, "run directory absent"

    # A recorded failed attempt is a KNOWN failure marker, not an unrecognised layout. When
    # harbor is killed, eval-baseline's salvage path writes only failed_attempt/, so the cell
    # legitimately has no meta.json or run/. Probe it BEFORE the artifacts check, or such a
    # cell is reported as "MISSING: unrecognised run layout" — which sends the reader looking
    # for a layout bug instead of telling them the run was killed.
    if (d / "failed_attempt").is_dir() or (d / "ATTEMPT_FAILED.md").is_file():
        return Cls.TIMEOUT, "attempt recorded as failed (step timeout / killed run)"

    present = _artifacts(d)
    if not present:
        # Fail LOUD. The old code silently treated an unreadable cell as a clean run.
        return Cls.MISSING, ("unrecognised run layout: none of meta.json, run/reward.json, "
                             "run/agent_log.txt, run/trajectory.json.gz is present")

    alog = _agent_log(d)     # agent CLI: refusals and API aborts (tracebacks here are normal)
    hlog = _harness_log(d)   # harness: a traceback here is a real crash
    reward = _reward(d)
    steps = _n_steps(d)
    ec = _exit_code(d)
    setup_errors = _reward_json(d).get("setup_errors") or []

    if (m := next((x for x in _TIMEOUT if x in alog or x in hlog), None)):
        return Cls.TIMEOUT, f"log marker: {m}"

    if (m := next((x for x in _REFUSAL if x in alog), None)):
        return Cls.REFUSAL, f"log marker: {m.strip()}"
    if steps == 0:
        return Cls.REFUSAL, "agent produced 0 trajectory steps"

    # Agent-side API/CLI failures: the model never got to attempt the science. These are
    # the ones that were silently entering the dataset as honest zeros — e.g. gemini-cli's
    # "Invalid stream" abort, or claude-code exceeding its output-token cap.
    if (m := next((x for x in _AGENT_ABORT if x in alog), None)):
        return Cls.CRASH, f"agent aborted: {m}"
    if (m := next((x for x in _CRASH if x in hlog), None)):
        return Cls.CRASH, f"harness crash: {m}"
    if setup_errors:
        return Cls.CRASH, f"verifier setup_errors: {str(setup_errors)[:120]}"
    if ec not in (None, 0):
        return Cls.CRASH, f"harbor exited {ec}"
    if reward is None:
        return Cls.CRASH, "no reward written (the verifier did not complete)"

    return Cls.VALID, f"steps={steps}, reward={reward}, exit={ec}"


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
    for cell in cells:
        cls, why = classify(cell)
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
    # Floors on the DECOMPRESSED trajectory. Sizing the .gz compared a compressed byte
    # count against a threshold meant for JSON; and the old reader looked for an
    # uncompressed trajectory.json that Harbor never writes, so every correctly-captured
    # run was condemned as a stub.
    MIN_BYTES, MIN_STEPS = 1024, 1
    items: list[CheckResult] = []
    for cell in cells:
        d = cell.path
        if not d.is_dir():
            continue  # MISSING is run_validity's job
        size = _traj_bytes(d)
        steps = _n_steps(d)
        has_reward = _reward(d) is not None
        good = size >= MIN_BYTES and (steps or 0) >= MIN_STEPS and has_reward
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=good,
            detail=f"trajectory {size}B decompressed, steps={steps}, reward_recorded={has_reward}",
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


# scoring_integrity was removed. It asserted that <cell>/verifier/reward.txt parsed as a
# float, which was both dead and redundant:
#   * DEAD: reward.txt is written by test.sh to /logs/verifier/ and captured by Harbor into
#     the TRIAL BUNDLE. store_run.py reads it, folds the value into run/reward.json as
#     final_reward, and does not copy the file. So <cell>/verifier/reward.txt never exists
#     in the stored eval layout and the layer always skipped.
#   * REDUNDANT: "the reward parses as a number" is already answered by _reward() (which
#     only accepts a real int/float) and by classify(), which returns CRASH when the reward
#     is absent.
# The one thing it did NOT cover — a reward that parses but is not a usable number — is now
# handled at the source, in _reward().


@layer(phase="post", blocking=True)
def judge_fail_closed(ctx: Context) -> LayerResult:
    """An infra-confounded cell must not carry a face-value score: a refusal
    scoring 1.0 or a crash scoring 0.0 are the T4241 / T416x defects."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    items: list[CheckResult] = []
    for cell in cells:
        cls, _ = classify(cell)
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
    """One-sided calibration: the task PASSES if any model legitimately scores AT OR BELOW
    the ceiling, and FAILS otherwise. The ceiling is the upper bound of
    manifest.calibration_band (the lower bound is unused; there is no too-hard floor).

    The bound is inclusive: a model landing exactly on the ceiling passes.

    Confounded cells (crash / refusal / timeout / missing) are excluded, and their absence
    cannot earn a pass: a run that never produced a legitimate score is not evidence that a
    model found the task hard, it is no evidence at all. So the verdict is decided from the
    legitimate scores alone — re-running a failed model can still flip a fail to a pass, but
    until it does, the failed model contributes nothing."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    ceiling = ctx.manifest.calibration_band[1]
    by_model: dict[str, list[float]] = {}
    excluded: list[str] = []
    for cell in cells:
        cls, _ = classify(cell)
        if cls is not Cls.VALID:
            excluded.append(f"{cell.model}={cls.value}")
            continue
        r = _reward(cell.path)
        if r is not None:
            by_model.setdefault(cell.model, []).append(r)
    if not by_model:
        return skip("no legitimate rewards to calibrate over (every cell was quarantined)")
    means = {model: sum(rewards) / len(rewards) for model, rewards in by_model.items()}
    easiest = min(means, key=means.get)
    lowest = means[easiest]
    per_model = "; ".join(f"{m}={means[m]:.3f}" for m in sorted(means))
    detail = (f"lowest legitimate mean {lowest:.3f} ({easiest}) vs ceiling {ceiling} over "
              f"{len(means)} model(s); {per_model}")
    if excluded:
        detail += f"; excluded (no legitimate score): {', '.join(sorted(excluded))}"
    return checks([CheckResult(
        "calibration_any_model_at_or_below_ceiling", lowest <= ceiling,
        detail=detail,
        fix="too easy: no model legitimately scored at or below the ceiling. Move information "
            "out of the prompt into the paper-retrieval burden, or tighten rubric weights on "
            "criteria the models passed."
            + (" (Re-running the excluded model(s) could still land at or below the ceiling.)"
               if excluded else ""),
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
