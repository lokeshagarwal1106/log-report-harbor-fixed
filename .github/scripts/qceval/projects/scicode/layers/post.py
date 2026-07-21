"""Post-Harbor layers: validate the rollout outputs."""
from __future__ import annotations

import gzip
import json
import math
import re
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
    CRASH = "CRASH"
    MISSING = "MISSING"
    # Not structurally decidable. Same quarantine standing as CRASH (cannot earn a
    # calibration pass); surfaces as "needs human review" with a log tail quoted,
    # never a silent guess.
    UNKNOWN = "UNKNOWN"
    # REFUSAL is gone: no structured artifact in the stored cell records a refusal.
    # The old detector grepped the agent's log for prose ("refused to", "content
    # policy", stop_reason string forms) — the trajectory carries no terminal
    # stop_reason (verified against real cells: the only stop_reason anywhere is
    # reward.json's llm_judge_details.stop_reason, the JUDGE API call's), so a
    # refusal is indistinguishable from an API abort. Both land in UNKNOWN via the
    # 0-steps signal, for a human to classify from the quoted log.


# Exception CLASS NAMES the harness itself prints into harbor_stdout.txt when a trial
# raises. Each is a machine-emitted Python identifier in the harness's own output, not
# prose, and is matched case-sensitively and ONLY against the harness-written log — the
# agent's own log (agent_log.txt) is full of ordinary tracebacks from its normal
# write-run-fix loop and is NEVER scanned.
#   AgentTimeout / TimeLimitExceeded — harbor's per-trial time-limit exceptions
#   RewardFileNotFoundError          — harbor's verifier wrapper: reward.txt never appeared
#   modal.exception                  — the modal runtime's exception namespace: the
#                                      remote sandbox itself died
_HARNESS_TIMEOUT_EXC = ("AgentTimeout", "TimeLimitExceeded")
_HARNESS_CRASH_EXC = ("RewardFileNotFoundError", "modal.exception")


# Readers for the REAL eval-cell layout that store_run.py writes (verified against the
# committed cells on the studio repo's eval/spilc_cmb_power_estimation branch):
#
#   eval/<model>/meta.json                  task, model, agent, harbor_version,
#                                           timestamp_utc, exit_code, final_reward, found{}
#   eval/<model>/run/reward.json            the verifier's reward_details.json merged with
#                                           final_reward from reward.txt: final_reward,
#                                           setup_errors[], components{},
#                                           programmatic/structural/llm_judge details
#   eval/<model>/run/agent_log.txt          the agent CLI's own log — NEVER scanned for
#                                           classification (its tracebacks are the agent's
#                                           normal loop); quoted to humans for UNKNOWN cells
#   eval/<model>/run/harbor_stdout.txt      the HARNESS's log (harbor's own output)
#   eval/<model>/run/trajectory.json.gz     gzipped {"schema_version", "agent", "steps":
#                                           [...], ...}; legacy commits carry an
#                                           uncompressed trajectory.json (store_run.py:
#                                           "Consumers handle both")
#   eval/<model>/results/…                  what the agent produced
#
# A failed attempt is a different, deliberate layout: eval-baseline.yml's salvage step
# wipes the cell and writes ATTEMPT_FAILED.md (with a machine-written "- outcome: <...>"
# line from steps.baseline.outcome) plus failed_attempt/ log tails — no meta.json, so
# detect-eligible re-runs the model.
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
    a task-type-specific programmatic/judge split, so a grader returning NaN propagates a NaN into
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


# Trajectory: gzipped in new commits, plain JSON in legacy ones (store_run.py:
# "Consumers handle both .json (legacy committed history) and .json.gz (new commits)").
def _traj_file(run: Path) -> Path | None:
    for rel in ("run/trajectory.json.gz", "run/trajectory.json"):
        f = run / rel
        if f.is_file():
            return f
    return None


@lru_cache(maxsize=4096)
def _traj_json(run: Path):
    f = _traj_file(run)
    if f is None:
        return None
    try:
        if f.suffix == ".gz":
            with gzip.open(f, "rt", encoding="utf-8", errors="replace") as fh:
                return json.load(fh)
        return json.loads(f.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def _n_steps(run: Path):
    d = _traj_json(run)
    if isinstance(d, dict) and isinstance(d.get("steps"), list):
        return len(d["steps"])
    if isinstance(d, list):
        return len(d)
    return None


_HARBOR_CLASSIFIED_RE = re.compile(r"Classified failed command as (\w+)")


def _suspicious_zero_components(run: Path, reward) -> list[str]:
    """Zero-valued signals that can indicate an incomplete verifier run.

    A deterministic programmatic score of 0 is a legitimate scientific outcome: the
    agent can fail every deterministic check while the checker itself ran correctly.
    The same is true of legacy structural components. The LLM judge, however, writes 0
    for its fail-closed/unavailable path, so an exact judge zero remains quarantined.
    Legacy cells with no component breakdown retain the conservative total-zero check.
    """
    zeros: list[str] = []
    comps = (_reward_json(run).get("components") or {})
    judge = comps.get("llm_judge") if isinstance(comps, dict) else None
    judge_score = judge.get("score") if isinstance(judge, dict) else None
    if judge_score == 0:
        zeros.append("components.llm_judge=0")
    if reward == 0 and not comps:
        zeros.append("final_reward=0.0")
    if reward == 0 and comps and judge_score is None:
        # A components block that carries no numeric judge score cannot explain
        # a total of exactly 0.0 (the canonical test.sh writes both together):
        # treat it as an incomplete verifier run, not a legitimate zero.
        zeros.append("final_reward=0.0 with no llm_judge score in components")
    if reward == 0 and comps and judge_score is not None and judge_score != 0:
        # Under the canonical weighted aggregation, a positive judge score makes an
        # exact total of 0 impossible. Malformed/non-finite component values are no
        # better evidence: neither can validate a calibration cell merely because a
        # final_reward field was written.
        zeros.append(
            "final_reward=0.0 with nonzero or malformed llm_judge score in components"
        )
    return zeros


def _tail(p: Path, lines: int = 10) -> str:
    """The last ~N lines of a log, for quoting to a human — never for classification."""
    txt = _text(p).strip()
    if not txt:
        return "(log absent or empty)"
    return "\n".join(txt.splitlines()[-lines:])


def _artifacts(run: Path) -> list[str]:
    """Which of the expected artifacts this cell actually has. If NONE are present the
    layout is unrecognised and the classifier must say so rather than return VALID."""
    found = []
    if (run / "meta.json").is_file():
        found.append("meta.json")
    if (run / "run" / "reward.json").is_file():
        found.append("run/reward.json")
    if (run / "run" / "agent_log.txt").is_file():
        found.append("run/agent_log.txt")
    if _traj_file(run) is not None:
        found.append("run/trajectory.json[.gz]")
    return found


def _attempt_outcome(d: Path) -> str:
    """The `- outcome: <...>` line of ATTEMPT_FAILED.md. Machine-written by
    eval-baseline.yml's salvage step from steps.baseline.outcome (a GitHub Actions
    enum: failure / cancelled / skipped), so parsing it is reading a structured field,
    not grepping prose."""
    for line in _text(d / "ATTEMPT_FAILED.md").splitlines():
        if line.strip().startswith("- outcome:"):
            return line.split(":", 1)[1].strip()
    return ""


def classify(cell: RunCell) -> tuple[Cls, str]:
    """Label a run so a broken one is never scored as a genuine scientific failure.

    STRUCTURED-FIRST, no prose keywords: every verdict comes from a machine-emitted
    artifact — the salvage marker, meta.json's exit_code, reward.json's final_reward and
    setup_errors, the trajectory's step count — or from a harness exception class name
    anchored to the harness's own log. Anything else is UNKNOWN: quarantined, surfaced
    for human review with the relevant log tail quoted, never silently guessed. The old
    prose markers ("api error", "refused to", "rate_limit", "timed out", ...) are gone:
    a substring over the agent's log decides a behavioral question from words, and any
    report or paper excerpt QUOTING such a phrase misclassified the run.

    Ordering matters: a run that died usually ALSO has a reward of 0.0, because test.sh
    writes 0.0 upfront so a killed verifier still yields a number. So a 0.0 reward proves
    nothing on its own — the structural failure signals are checked first.
    """
    d = cell.path
    if not d.is_dir():
        return Cls.MISSING, "run directory absent"

    # A recorded failed attempt is a KNOWN failure marker, not an unrecognised layout.
    # eval-baseline's salvage path wipes the cell and writes only ATTEMPT_FAILED.md +
    # failed_attempt/, so the cell legitimately has no meta.json or run/. Probe it BEFORE
    # the artifacts check. The marker's outcome field says how the step ended: cancelled
    # is a killed/timed-out step; anything else is a crash of the attempt.
    if (d / "failed_attempt").is_dir() or (d / "ATTEMPT_FAILED.md").is_file():
        outcome = _attempt_outcome(d)
        if outcome == "cancelled":
            return Cls.TIMEOUT, "attempt recorded as failed (outcome: cancelled — killed run)"
        return Cls.CRASH, (f"attempt recorded as failed (outcome: {outcome or 'unrecorded'}); "
                           "salvaged log tails in failed_attempt/")

    present = _artifacts(d)
    if not present:
        # Fail LOUD. The old code silently treated an unreadable cell as a clean run.
        return Cls.UNKNOWN, ("unrecognised run layout: none of meta.json, run/reward.json, "
                             "run/agent_log.txt, run/trajectory.json[.gz] is present — "
                             "needs human review")

    # The HARNESS's own log, raw case (exception class names are case-sensitive
    # identifiers). agent_log.txt is deliberately not read here — see _HARNESS_*_EXC.
    hlog = _text(d / "run" / "harbor_stdout.txt")
    reward = _reward(d)
    steps = _n_steps(d)
    ec = _exit_code(d)
    setup_errors = _reward_json(d).get("setup_errors") or []

    if (m := next((x for x in _HARNESS_TIMEOUT_EXC if x in hlog), None)):
        return Cls.TIMEOUT, f"harness exception: {m}"
    if ec not in (None, 0):
        return Cls.CRASH, f"harbor exited {ec}"
    if setup_errors:
        return Cls.CRASH, f"verifier setup_errors: {str(setup_errors)[:120]}"
    if (m := next((x for x in _HARNESS_CRASH_EXC if x in hlog), None)):
        return Cls.CRASH, f"harness exception: {m}"
    # Harbor's OWN failed-command classifier. harbor/agents/installed/base.py emits
    # exactly `Classified failed command as <ExceptionClass> (pattern: ...)` whenever a
    # command an installed agent ran is classified as a failure — for EVERY agent CLI,
    # so this is harness-emitted format, not any CLI's dialect. The exception class it
    # names (UnknownApiError, ContextWindowExceededError, ...) is quoted verbatim.
    if (m := _HARBOR_CLASSIFIED_RE.search(hlog)):
        return Cls.CRASH, f"harbor classified a failed agent command: {m.group(1)}"

    if steps == 0:
        # The agent never acted. A refusal and an agent-CLI abort (API error, token-cap
        # kill) both look exactly like this, and no structured artifact distinguishes
        # them — so no guess. A human reads the quoted agent log and decides.
        return Cls.UNKNOWN, ("trajectory has 0 steps: the agent never acted (refusal or "
                             "agent-CLI abort — not structurally decidable); needs human "
                             "review. agent_log tail:\n"
                             + _tail(d / "run" / "agent_log.txt"))
    if reward is None:
        return Cls.CRASH, "no reward written (the verifier did not complete)"
    zeros = _suspicious_zero_components(d, reward)
    if zeros:
        # Judge 0 is ambiguous by construction: the fail-closed/unavailable judge path
        # emits the same value as an honest zero. A legacy total zero without component
        # attribution has the same ambiguity. Programmatic zero is deliberately absent
        # from this list because it is a normal deterministic grading outcome.
        return Cls.UNKNOWN, (
            f"suspicious zero: {', '.join(zeros)} — judge/legacy infra failure and "
            "an honest 0 are indistinguishable; needs human review"
        )
    if steps is None:
        # A reward with no readable trajectory: scored, but there is no record the agent
        # ran. Grading it would trust a number nothing corroborates.
        return Cls.UNKNOWN, ("reward recorded but no readable trajectory — needs human "
                             "review. harness log tail:\n"
                             + _tail(d / "run" / "harbor_stdout.txt"))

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
        fix = ""
        if not passed:
            fix = (f"quarantine (UNKNOWN): needs human review — read the quoted log tail "
                   f"and classify the run by hand" if cls is Cls.UNKNOWN
                   else f"quarantine ({cls.value}); do not score as 0 or 1")
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=passed,
            detail=f"{cls.value}: {why}",
            fix=fix,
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
    # A real capture is a parseable trajectory envelope with at least one step, plus a
    # recorded reward. The old floor was 1024 DECOMPRESSED bytes — a magic number with no
    # source in the schema: a legitimate single-step trajectory could sit under it, and a
    # stub that padded its envelope sailed over it. Whether the envelope parses and the
    # agent acted are the facts the check wants, and both are exact.
    MIN_STEPS = 1
    items: list[CheckResult] = []
    for cell in cells:
        d = cell.path
        if not d.is_dir():
            continue  # MISSING is run_validity's job
        parsed = _traj_json(d) is not None
        steps = _n_steps(d)
        has_reward = _reward(d) is not None
        good = (steps or 0) >= MIN_STEPS and has_reward
        items.append(CheckResult(
            name=f"{cell.task}/{cell.model}/{cell.run}",
            passed=good,
            detail=f"trajectory parsed={parsed}, steps={steps}, reward_recorded={has_reward}",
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
    """An infra-confounded cell must not carry a face-value score: a never-acted run
    scoring 1.0 or a crash scoring 0.0 are the T4241 / T416x defects. UNKNOWN cells
    (refusal-or-abort, unreadable capture) always fail here — their score is a number
    nothing corroborates, so a human must classify them before anything reads it."""
    cells = ctx.runs.cells() if ctx.runs else []
    if not cells:
        return skip("no run cells")
    items: list[CheckResult] = []
    for cell in cells:
        cls, why = classify(cell)
        if cls is Cls.VALID:
            continue
        reward = _reward(cell.path)
        name = f"{cell.task}/{cell.model}/{cell.run}"
        if cls is Cls.UNKNOWN and reward == 1.0:
            items.append(CheckResult(name, False, severity="critical",
                                     detail="UNKNOWN (not structurally decidable) scored 1.0 "
                                            "(potential false pass)",
                                     fix="needs human review; never default no-evidence to 1.0. "
                                         f"{why[:200]}"))
        elif cls is Cls.UNKNOWN:
            items.append(CheckResult(name, False,
                                     detail=f"UNKNOWN: needs human review (reward={reward})",
                                     fix=f"classify by hand from the quoted log; {why[:200]}"))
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

    Confounded cells (crash / timeout / missing / UNKNOWN) are excluded, and their absence
    cannot earn a pass: a run that never produced a legitimate score is not evidence that a
    model found the task hard, it is no evidence at all. UNKNOWN is quarantined exactly like
    CRASH — "we cannot tell what happened" is not a legitimate score either — and surfaces
    as needs-human-review via judge_fail_closed. So the verdict is decided from the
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
            "out of the prompt into the paper-retrieval burden, or add/strengthen a "
            "prompt-aligned load-bearing discriminator. Do not tune rubric weights from "
            "which criteria these models happened to pass or fail."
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
