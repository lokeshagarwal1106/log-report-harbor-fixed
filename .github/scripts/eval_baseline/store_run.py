#!/usr/bin/env python3
"""Organize a harbor run's outputs into tasks/<task>/eval/<model>/.

Layout written:
    tasks/<task>/eval/<model>/
    ├── meta.json
    ├── results/        (the agent's produced files, mirrors /home/agent/results/)
    └── run/
        ├── instruction.md.snapshot
        ├── task.toml.snapshot
        ├── browsing_sources.md.snapshot
        ├── trajectory.json
        ├── reward.json
        └── agent_log.txt

Usage:
    store_run.py --task-dir <orig_task_dir> --model <model_slug>
                 --jobs-dir <harbor jobs dir>
                 [--agent <name>] [--harbor-stdout <path>]
                 [--exit-code <int>]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
import time
from pathlib import Path


# ---- helpers for locating harbor's outputs ----

def _find_first(root: Path, *patterns: str) -> Path | None:
    """Return the most-recently-modified file matching ANY of the patterns."""
    candidates: list[Path] = []
    for pat in patterns:
        candidates.extend(root.rglob(pat))
    candidates = [p for p in candidates if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _find_verifier_file(root: Path, name: str) -> Path | None:
    """Find the newest Harbor verifier-log file with the exact basename.

    Agent deliverables are mirrored below an artifacts/ directory and must never
    count as verifier lifecycle evidence, even if the agent happens to write a
    file named reward.json or reward_details.json.
    """
    candidates: list[Path] = []
    for path in root.rglob(name):
        if not path.is_file() or path.parent.name != "verifier":
            continue
        try:
            rel_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if "artifacts" not in rel_parts:
            candidates.append(path)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _find_results_dir(jobs_dir: Path) -> Path | None:
    """Locate harbor's capture of /home/agent/results/.

    Harbor's documented mechanism (see harbor-cookbook/recipes/multi-step) is
    the task.toml `artifacts = [...]` field. wrap_task.sh injects
    `artifacts = ["/home/agent/results"]` into the staged task.toml, so we
    look in the artifacts/ directory harbor creates. Layout observed on
    SciCode tasks:
        <jobs>/<timestamp>/<staging>/agent/...
        <jobs>/<timestamp>/<staging>/verifier/...
        <jobs>/<timestamp>/<staging>/artifacts/home/agent/results/...
    """
    # Preferred: an artifacts/ directory anywhere under jobs/, with
    # /home/agent/results mirrored inside.
    for art in jobs_dir.rglob("artifacts"):
        if not art.is_dir():
            continue
        # Harbor mirrors the absolute path inside artifacts/.
        for sub in (
            art / "home" / "agent" / "results",
            art / "results",
        ):
            if sub.is_dir() and any(sub.iterdir()):
                return sub
        # If artifacts/ contains exactly one populated subdir, take it.
        entries = [p for p in art.iterdir() if p.is_dir() and any(p.iterdir())]
        if len(entries) == 1:
            return entries[0]

    # Older guesses, kept as fallbacks.
    for cand in (
        jobs_dir / "results",
        jobs_dir / "agent-results",
        jobs_dir / "agent_results",
    ):
        if cand.is_dir() and any(cand.iterdir()):
            return cand
    for p in jobs_dir.rglob("results"):
        if p.is_dir() and any(p.iterdir()):
            return p
    return None


def _safe_load_json(path: Path | None) -> object | None:
    if path is None or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return None


def _parse_reward_txt(path: Path | None) -> float | None:
    if path is None or not path.is_file():
        return None
    try:
        return float(path.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


# ---- main ----

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--task-dir", type=Path, required=True,
                   help="Original tasks/<name>/ dir (NOT the staging copy).")
    p.add_argument("--model", required=True, help="Model slug used for the run.")
    p.add_argument("--agent", default="", help="Agent name (codex, claude-code, ...).")
    p.add_argument("--jobs-dir", type=Path, required=True,
                   help="Harbor jobs/ directory containing the run outputs.")
    p.add_argument("--harbor-stdout", type=Path,
                   help="Optional: captured stdout/stderr from `harbor run`.")
    p.add_argument("--exit-code", type=int, default=0,
                   help="Exit code reported by harbor / run_baseline.sh.")
    p.add_argument("--harbor-version", default="",
                   help="Harbor version string (best effort).")
    args = p.parse_args()

    task_dir: Path = args.task_dir.resolve()
    if not task_dir.is_dir():
        print(f"task_dir does not exist: {task_dir}", file=sys.stderr)
        return 2

    # Refuse to write if harbor produced nothing real. Without at least one of
    # trajectory / agent log / reward file, the run is an infrastructure
    # failure (harbor not installed, OOM, missing API key, etc) — we'd be
    # committing an empty placeholder. Bail with a clear error.
    jobs = args.jobs_dir.resolve()
    have_traj   = bool(list(jobs.rglob("trajectory*.json"))) if jobs.is_dir() else False
    have_reward = bool(
        _find_verifier_file(jobs, "reward_details.json")
        or _find_verifier_file(jobs, "reward.txt")
    ) if jobs.is_dir() else False
    have_agent  = (
        bool(list(jobs.rglob("claude-code.txt")) + list(jobs.rglob("codex.txt"))
             + list(jobs.rglob("gemini-cli.txt")) + list(jobs.rglob("kimi-cli.txt"))
             + list(jobs.rglob("opencode.txt"))
             + list(jobs.rglob("agent.txt")) + list(jobs.rglob("agent.log")))
        if jobs.is_dir() else False
    )
    if not (have_traj or have_reward or have_agent):
        print(
            f"store_run: no harbor outputs under {jobs} "
            f"(trajectory / reward / agent log all missing).",
            file=sys.stderr,
        )
        print(
            "  Refusing to write tasks/<task>/eval/<model>/ — that would commit "
            "an empty placeholder. Investigate the harbor failure and re-run.",
            file=sys.stderr,
        )
        return 3

    # A verifier that did not finish has NO SCORE, so reject the run before
    # touching any previously stored baseline.
    #
    # test.sh pre-writes reward.txt=0.0 so a killed verifier does not trip Harbor's
    # RewardFileNotFoundError, and only its final aggregation step writes the
    # verifier-scoped reward_details.json. The completion marker must therefore be
    # exact, valid, and paired with its sibling reward.txt. A recursive search for
    # generic reward.json files is unsafe: an agent deliverable can have that name.
    reward_details = _find_verifier_file(jobs, "reward_details.json")
    reward_payload_obj = _safe_load_json(reward_details)
    completion_error = ""
    if reward_details is None:
        completion_error = "verifier/reward_details.json is absent"
    elif not isinstance(reward_payload_obj, dict):
        completion_error = "verifier/reward_details.json is not valid JSON object"
    else:
        details_final = reward_payload_obj.get("final_reward")
        if (isinstance(details_final, bool)
                or not isinstance(details_final, (int, float))
                or not math.isfinite(float(details_final))):
            completion_error = "reward_details.json has no finite numeric final_reward"
        elif not isinstance(reward_payload_obj.get("components"), dict):
            completion_error = "reward_details.json has no components object"
        elif not isinstance(reward_payload_obj.get("setup_errors"), list):
            completion_error = "reward_details.json has no setup_errors array"

    reward_txt = reward_details.with_name("reward.txt") if reward_details else None
    final_reward = _parse_reward_txt(reward_txt)
    if not completion_error:
        if final_reward is None or not math.isfinite(final_reward):
            completion_error = "the verifier's sibling reward.txt is absent or invalid"
        elif not math.isclose(
            final_reward,
            float(reward_payload_obj["final_reward"]),
            rel_tol=0.0,
            abs_tol=5e-5,
        ):
            completion_error = (
                f"reward.txt ({final_reward}) disagrees with reward_details.json "
                f"({reward_payload_obj['final_reward']})"
            )

    if completion_error:
        print(
            f"store_run: refusing to record {task_dir.name} on {args.model}: "
            f"{completion_error}. The verifier did not leave a trustworthy completed "
            f"measurement; reward.txt may still be test.sh's upfront 0.0 placeholder.",
            file=sys.stderr,
        )
        return 5

    # Types are established by the validation above.
    assert reward_details is not None
    assert reward_txt is not None
    assert isinstance(reward_payload_obj, dict)
    reward_payload = dict(reward_payload_obj)

    model_safe = re.sub(r"[^a-zA-Z0-9._-]", "-", args.model)
    out_root = task_dir / "eval" / model_safe
    out_run = out_root / "run"
    out_results = out_root / "results"

    # Wipe prior baseline for this (task, model) so we don't accumulate stale files.
    if out_root.is_dir():
        shutil.rmtree(out_root)
    out_run.mkdir(parents=True, exist_ok=True)

    # ---- 1. Snapshot inputs (instruction.md, task.toml, browsing_sources.md) ----

    for fname in ("instruction.md", "task.toml", "browsing_sources.md"):
        src = task_dir / fname
        if src.is_file():
            shutil.copy2(src, out_run / f"{fname}.snapshot")

    # ---- 2. Capture trajectory / reward / agent log ----

    jobs = args.jobs_dir.resolve()
    found = {
        "reward_details": str(reward_details.relative_to(jobs)),
        "reward_txt": str(reward_txt.relative_to(jobs)),
    }

    traj = _find_first(jobs, "trajectory.json", "trajectory*.json")
    if traj:
        # gzip the trajectory before committing — uncompressed trajectories
        # routinely exceed GitHub's 100 MB push limit (typical ratio ~5-10x
        # for tool-call/observation text). Consumers handle both .json (legacy
        # committed history) and .json.gz (new commits).
        import gzip
        dst = out_run / "trajectory.json.gz"
        with open(traj, "rb") as fin, gzip.open(dst, "wb", compresslevel=6) as fout:
            shutil.copyfileobj(fin, fout)
        found["trajectory"] = str(traj.relative_to(jobs))

    (out_run / "reward.json").write_text(json.dumps(reward_payload, indent=2),
                                         encoding="utf-8")

    agent_log = _find_first(
        jobs,
        "claude-code.txt", "codex.txt", "gemini-cli.txt", "kimi-cli.txt",
        "opencode.txt", "agent.txt",
        "agent.log", "*-agent.txt", "*-agent.log",
    )
    if agent_log:
        # Cap at 5 MB to avoid committing absurdly large logs; tail the rest.
        max_bytes = 5 * 1024 * 1024
        data = agent_log.read_bytes()
        if len(data) > max_bytes:
            head = data[: max_bytes // 2]
            tail = data[-max_bytes // 2 :]
            data = head + b"\n\n... [truncated by store_run.py] ...\n\n" + tail
        (out_run / "agent_log.txt").write_bytes(data)
        found["agent_log"] = str(agent_log.relative_to(jobs))

    if args.harbor_stdout and args.harbor_stdout.is_file():
        shutil.copy2(args.harbor_stdout, out_run / "harbor_stdout.txt")
        found["harbor_stdout"] = str(args.harbor_stdout)

    # ---- 3. Mirror /home/agent/results/ ----

    results_src = _find_results_dir(jobs)
    if results_src:
        # Agents symlink helper modules into results/ whose targets aren't
        # reachable on the runner — preserve the link, skip dangling ones
        # instead of following them and crashing with [Errno 2].
        shutil.copytree(
            results_src,
            out_results,
            symlinks=True,
            ignore_dangling_symlinks=True,
        )
        found["results_src"] = str(results_src.relative_to(jobs))
    else:
        out_results.mkdir(exist_ok=True)
        (out_results / "MISSING.txt").write_text(
            "store_run.py could not locate the agent's /home/agent/results/ capture\n"
            "under the harbor jobs/ directory. Inspect the run artifacts manually.\n",
            encoding="utf-8",
        )

    # ---- 4. meta.json ----

    # Fingerprint of the grading-relevant task content AT RUN TIME. The report
    # renderer recomputes it; a mismatch marks this cell STALE (task changed since
    # the run) so it cannot certify the current task's difficulty.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from task_fingerprint import task_fingerprint

    meta = {
        "task": task_dir.name,
        "model": args.model,
        "agent": args.agent,
        "harbor_version": args.harbor_version,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "exit_code": args.exit_code,
        "final_reward": reward_payload.get("final_reward"),
        "task_fingerprint": task_fingerprint(task_dir),
        "found": found,
    }
    (out_root / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # ---- 5. README marker so the dir is self-explanatory ----

    (out_root / "README.md").write_text(
        f"# Baseline eval — `{task_dir.name}` on `{args.model}`\n\n"
        "**Output-only.** This directory is written by the eval-baseline workflow\n"
        "and must NOT be referenced from `instruction.md`, `task.toml`, `tests/`,\n"
        "`environment/`, `solution/`, or `data/`. Any pipeline that reads task content\n"
        "must exclude `eval/`. The web-search-blocked baseline that produced this\n"
        "directory was run via `.github/scripts/eval_baseline/run_baseline.sh`.\n",
        encoding="utf-8",
    )

    print(f"store_run: wrote {out_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
