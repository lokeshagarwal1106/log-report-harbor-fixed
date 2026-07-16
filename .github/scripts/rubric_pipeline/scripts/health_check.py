"""Pre-flight health check: file presence -> docker build -> solve.sh -> output layout -> judge import. Stops at first failure per task."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


THIS = Path(__file__).resolve()
REPO_ROOT = THIS.parent.parent          # alibaba repo root
TASKS_DIR = REPO_ROOT / "tasks_0"

# Re-use docker_eval's helpers without importing the whole module — we want
# different caching behavior here (per-run, not the long-lived
# rubric_pipeline/runs/<task>/golden_results cache).
sys.path.insert(0, str(THIS.parent))
import docker_eval


REQUIRED_FILES = [
    "task.toml",
    "instruction.md",
    "golden_solution.md",
    "solution/solve.py",
    "solution/solve.sh",
    "environment/Dockerfile",
    "tests/rubric.json",
    "tests/llm_judge.py",
    "tests/test.sh",
]

# Optional but commonly expected.
RECOMMENDED_FILES = [
    "browsing_sources.md",
    "data",  # directory (may be empty)
]

# What a "canonical" agent results/ dir should contain.
CANONICAL_OUTPUTS = [
    "answer.json",
    "report.md",
    "code",       # directory
    "figures",    # directory
]

CHECK_NAMES = [
    "file_presence",
    "dockerfile_builds",
    "solve_runs",
    "output_layout",
    "judge_invokable",
]


def _check_file_presence(task_dir: Path) -> tuple[bool, dict]:
    """Return (ok, details)."""
    missing = [p for p in REQUIRED_FILES if not (task_dir / p).exists()]
    try:
        task_toml = (task_dir / "task.toml").read_text(encoding="utf-8")
    except OSError:
        task_toml = ""
    match = re.search(r'^\s*task_type\s*=\s*"([^"]+)"', task_toml, re.MULTILINE)
    task_type = match.group(1).replace("-", "_") if match else ""
    if task_type != "literature_synthesis" \
            and not (task_dir / "tests/check_programmatic.py").is_file():
        missing.append("tests/check_programmatic.py")
    missing_recommended = [p for p in RECOMMENDED_FILES if not (task_dir / p).exists()]
    ok = not missing
    return ok, {
        "ok": ok,
        "missing_required": missing,
        "missing_recommended": missing_recommended,
    }


# Per-step subprocess timeouts. We've seen real-world Dockerfiles take up to
# 30+ min on the first build (huge pip+apt installs). Picked deliberately
# generous so single-task slowness doesn't crash the whole pool.
BUILD_TIMEOUT_SECONDS = 40 * 60


def _check_dockerfile_builds(task_dir: Path, log_dir: Path) -> tuple[bool, dict]:
    dockerfile = task_dir / "environment" / "Dockerfile"
    if not dockerfile.is_file():
        return False, {"ok": False, "reason": "no Dockerfile"}
    if not docker_eval._have_docker():
        return False, {"ok": False, "reason": "docker daemon unreachable"}
    tag = docker_eval._image_tag(task_dir, dockerfile)
    if docker_eval._image_exists(tag):
        return True, {"ok": True, "tag": tag, "reused": True}
    # Capture build log.
    t0 = time.time()
    cmd = [
        "docker", "build",
        "-f", str(dockerfile),
        "-t", tag,
        str(task_dir / "environment"),
    ]
    # Catch TimeoutExpired locally so one slow build doesn't crash the
    # whole executor — return a FAIL with a clear reason instead.
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=BUILD_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.time() - t0, 1)
        (log_dir / f"{task_dir.name}.build_log.txt").write_text(
            (exc.stdout or "") + "\n--STDERR--\n" + (exc.stderr or "")
            + f"\n--TIMEOUT--\nKilled after {BUILD_TIMEOUT_SECONDS}s")
        return False, {
            "ok": False,
            "reason": f"docker build timeout after {BUILD_TIMEOUT_SECONDS}s",
            "build_seconds": elapsed,
        }
    elapsed = round(time.time() - t0, 1)
    (log_dir / f"{task_dir.name}.build_log.txt").write_text(
        (r.stdout or "") + "\n--STDERR--\n" + (r.stderr or ""))
    if r.returncode != 0:
        return False, {
            "ok": False,
            "reason": "docker build returncode " + str(r.returncode),
            "build_seconds": elapsed,
            "stderr_tail": (r.stderr or "")[-400:],
        }
    return True, {"ok": True, "tag": tag, "build_seconds": elapsed}


def _check_solve_runs(task_dir: Path, log_dir: Path) -> tuple[bool, dict]:
    """Run solve.sh in the container, capture into per-task results dir."""
    dockerfile = task_dir / "environment" / "Dockerfile"
    tag = docker_eval._image_tag(task_dir, dockerfile)

    # Use a per-health-check ephemeral results dir (not the long-lived
    # golden_results cache) so health checks don't write through stale state.
    results_dir = log_dir / f"{task_dir.name}.results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "code").mkdir(parents=True, exist_ok=True)
    (results_dir / "figures").mkdir(parents=True, exist_ok=True)

    data_dir = task_dir / "data"
    solution_dir = task_dir / "solution"
    # Mount solution at both conventional paths (see docker_eval._run_container
    # for the survey of conventions across tasks_0).
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{solution_dir.resolve()}:/home/agent/solution:ro",
        "-v", f"{solution_dir.resolve()}:/solution:ro",
    ]
    if data_dir.is_dir():
        cmd += [
            "-v", f"{data_dir.resolve()}:/home/agent/data:ro",
            "-v", f"{data_dir.resolve()}:/data:ro",
        ]
    cmd += [
        "-v", f"{results_dir.resolve()}:/home/agent/results:rw",
        "--user", f"{os.getuid()}:{os.getgid()}",
        # Redirect tool caches to /tmp (writable). Read-only solution/ mounts
        # break numba's @njit cache and matplotlib's font cache otherwise.
        "-e", "NUMBA_CACHE_DIR=/tmp/numba_cache",
        "-e", "MPLCONFIGDIR=/tmp/mpl_cache",
        "-e", "HOME=/tmp",
        tag,
        "bash", "-c", "cd /home/agent/solution && bash solve.sh",
    ]

    t0 = time.time()
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=docker_eval.SOLVE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, {
            "ok": False,
            "reason": f"timeout after {docker_eval.SOLVE_TIMEOUT_SECONDS}s",
            "elapsed_seconds": docker_eval.SOLVE_TIMEOUT_SECONDS,
        }
    elapsed = round(time.time() - t0, 1)

    log_path = log_dir / f"{task_dir.name}.solve_log.txt"
    log_path.write_text((r.stdout or "") + "\n--STDERR--\n" + (r.stderr or ""))

    if r.returncode != 0:
        return False, {
            "ok": False,
            "reason": "solve.sh returncode " + str(r.returncode),
            "elapsed_seconds": elapsed,
            "stderr_tail": (r.stderr or "")[-400:],
        }

    # Sanity: did anything end up in results?
    artifacts = [p for p in results_dir.rglob("*") if p.is_file()]
    if not artifacts:
        return False, {
            "ok": False,
            "reason": "solve.sh exited 0 but results dir is empty",
            "elapsed_seconds": elapsed,
        }

    return True, {
        "ok": True,
        "elapsed_seconds": elapsed,
        "artifact_count": len(artifacts),
        "results_dir": str(results_dir.relative_to(REPO_ROOT)),
    }


def _check_output_layout(task_dir: Path, log_dir: Path) -> tuple[bool, dict]:
    """Verify the canonical results/ layout."""
    results_dir = log_dir / f"{task_dir.name}.results"
    if not results_dir.is_dir():
        return False, {"ok": False, "reason": "results dir missing (solve_runs didn't run?)"}
    present: dict[str, bool] = {}
    for name in CANONICAL_OUTPUTS:
        p = results_dir / name
        present[name] = p.exists()
    missing = [k for k, v in present.items() if not v]
    return (not missing), {
        "ok": not missing,
        "present": present,
        "missing": missing,
    }


def _check_judge_invokable(task_dir: Path, log_dir: Path) -> tuple[bool, dict]:
    """Quick smoke check: invoke llm_judge.py with --help-equivalent. We just
    import it via python so a parse error or missing dep is surfaced.

    Skips the real LLM call (cost) — we only verify the script is structurally
    sane.
    """
    judge = task_dir / "tests" / "llm_judge.py"
    if not judge.is_file():
        return False, {"ok": False, "reason": "no tests/llm_judge.py"}

    # Try compile via py_compile to catch syntax errors without executing.
    t0 = time.time()
    r = subprocess.run(
        [sys.executable, "-m", "py_compile", str(judge)],
        capture_output=True, text=True, timeout=30,
    )
    elapsed = round(time.time() - t0, 2)
    if r.returncode != 0:
        return False, {
            "ok": False,
            "reason": "py_compile failed",
            "stderr_tail": (r.stderr or "")[-400:],
            "elapsed_seconds": elapsed,
        }
    return True, {"ok": True, "elapsed_seconds": elapsed}


def run_one_task(task_dir: Path, log_dir: Path, *,
                  skip_docker: bool = False) -> dict:
    """Run all checks for one task. Returns the per-task result dict.
    Stops at the first failure where later checks depend on earlier ones."""
    result: dict = {
        "task": task_dir.name,
        "started_at": dt.datetime.utcnow().isoformat() + "Z",
        "checks": {},
        "overall": "unknown",
        "first_failure": None,
    }

    # 1. file_presence
    ok, details = _check_file_presence(task_dir)
    result["checks"]["file_presence"] = details
    if not ok:
        result["overall"] = "FAIL"
        result["first_failure"] = "file_presence"
        result["finished_at"] = dt.datetime.utcnow().isoformat() + "Z"
        return result

    # 5. judge_invokable (cheap & independent — run before Docker)
    ok, details = _check_judge_invokable(task_dir, log_dir)
    result["checks"]["judge_invokable"] = details
    if not ok and result["first_failure"] is None:
        result["first_failure"] = "judge_invokable"

    if skip_docker:
        result["overall"] = "PASS" if result["first_failure"] is None else "FAIL"
        result["finished_at"] = dt.datetime.utcnow().isoformat() + "Z"
        return result

    # 2. dockerfile_builds
    ok, details = _check_dockerfile_builds(task_dir, log_dir)
    result["checks"]["dockerfile_builds"] = details
    if not ok:
        result["overall"] = "FAIL"
        if result["first_failure"] is None:
            result["first_failure"] = "dockerfile_builds"
        result["finished_at"] = dt.datetime.utcnow().isoformat() + "Z"
        return result

    # 3. solve_runs
    ok, details = _check_solve_runs(task_dir, log_dir)
    result["checks"]["solve_runs"] = details
    if not ok:
        result["overall"] = "FAIL"
        if result["first_failure"] is None:
            result["first_failure"] = "solve_runs"
        result["finished_at"] = dt.datetime.utcnow().isoformat() + "Z"
        return result

    # 4. output_layout
    ok, details = _check_output_layout(task_dir, log_dir)
    result["checks"]["output_layout"] = details
    if not ok and result["first_failure"] is None:
        result["first_failure"] = "output_layout"

    result["overall"] = "PASS" if result["first_failure"] is None else "FAIL"
    result["finished_at"] = dt.datetime.utcnow().isoformat() + "Z"
    return result


def render_report(all_results: list[dict], log_dir: Path) -> str:
    """Build a markdown summary."""
    n_total = len(all_results)
    n_pass = sum(1 for r in all_results if r["overall"] == "PASS")
    n_fail = n_total - n_pass

    lines: list[str] = []
    lines.append("# Rubric pipeline health check")
    lines.append("")
    lines.append(f"Generated: {dt.datetime.utcnow().isoformat()}Z")
    lines.append(f"Logs: `{log_dir}`")
    lines.append("")
    lines.append(f"**Overall: {n_pass}/{n_total} PASS, {n_fail} FAIL**")
    lines.append("")
    lines.append("## Summary by failure reason")
    failure_counts: dict[str, int] = {}
    for r in all_results:
        if r["overall"] == "FAIL":
            ff = r.get("first_failure") or "(unknown)"
            failure_counts[ff] = failure_counts.get(ff, 0) + 1
    if failure_counts:
        for k, v in sorted(failure_counts.items(), key=lambda kv: -kv[1]):
            lines.append(f"- **{k}**: {v} task(s)")
    else:
        lines.append("- (none — all tasks passed)")
    lines.append("")

    lines.append("## Per-task results")
    lines.append("")
    lines.append("| Task | Overall | First failure | Notes |")
    lines.append("|---|---|---|---|")
    for r in sorted(all_results, key=lambda x: (x["overall"] != "FAIL", x["task"])):
        notes = []
        ff = r.get("first_failure")
        if ff and ff in r.get("checks", {}):
            d = r["checks"][ff]
            reason = d.get("reason") or d.get("missing_required") or d.get("missing")
            if reason:
                notes.append(str(reason)[:120])
        notes_s = "; ".join(notes) if notes else ""
        lines.append(f"| `{r['task']}` | **{r['overall']}** | "
                     f"{ff or ''} | {notes_s} |")
    lines.append("")

    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task",
                    help="run only this task (e.g. T481__fast_monte_carlo)")
    ap.add_argument("--no-docker", action="store_true",
                    help="skip dockerfile_builds + solve_runs + output_layout")
    ap.add_argument("--concurrency", type=int, default=2,
                    help="parallel docker workers (default 2)")
    ap.add_argument("--limit", type=int,
                    help="test only first N tasks (alphabetical)")
    ap.add_argument("--resume-from",
                    help="reuse log_dir from a previous health run (UTC ts like "
                         "20260523T003906Z) and skip tasks that already have "
                         "a <task>.json there. Useful for restarting with "
                         "higher concurrency without re-doing finished tasks.")
    args = ap.parse_args()

    # Discover tasks.
    tasks: list[Path]
    if args.task:
        target = TASKS_DIR / args.task
        if not target.is_dir():
            # Try matching by prefix
            matches = sorted(TASKS_DIR.glob(args.task + "*"))
            if not matches:
                print(f"no task matching {args.task!r}", file=sys.stderr)
                return 1
            tasks = [matches[0]]
        else:
            tasks = [target]
    else:
        tasks = sorted(p for p in TASKS_DIR.iterdir()
                       if p.is_dir() and p.name.startswith("T"))
        if args.limit:
            tasks = tasks[:args.limit]

    if not tasks:
        print("no tasks discovered under tasks_0/", file=sys.stderr)
        return 1

    if args.resume_from:
        log_dir = REPO_ROOT / "qc-logs" / "health" / args.resume_from
        if not log_dir.is_dir():
            print(f"--resume-from {args.resume_from} but {log_dir} not found",
                  file=sys.stderr)
            return 1
        # Skip tasks that already have a JSON checkpoint.
        already_done = {p.stem for p in log_dir.glob("*.json")
                        if p.stem not in ("health_check_results",)}
        before = len(tasks)
        tasks = [t for t in tasks if t.name not in already_done]
        skipped = before - len(tasks)
        print(f"Health check resuming from {log_dir.name}: "
              f"{skipped} already done, {len(tasks)} to go",
              file=sys.stderr, flush=True)
    else:
        ts = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        log_dir = REPO_ROOT / "qc-logs" / "health" / ts
        log_dir.mkdir(parents=True, exist_ok=True)
        print(f"Health check on {len(tasks)} task(s)  logs={log_dir}",
              file=sys.stderr, flush=True)

    all_results: list[dict] = []

    if args.no_docker or len(tasks) == 1 or args.concurrency <= 1:
        # Serial path (avoid the executor overhead).
        for i, t in enumerate(tasks, 1):
            print(f"[{i}/{len(tasks)}] {t.name} ...", file=sys.stderr, flush=True)
            r = run_one_task(t, log_dir, skip_docker=args.no_docker)
            (log_dir / f"{t.name}.json").write_text(json.dumps(r, indent=2))
            all_results.append(r)
            print(f"[{i}/{len(tasks)}] {t.name} -> {r['overall']}"
                  + (f" (first failure: {r['first_failure']})"
                     if r['overall'] == 'FAIL' else ""),
                  file=sys.stderr, flush=True)
    else:
        # Parallel path — docker daemon parallelism.
        with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            futures = {ex.submit(run_one_task, t, log_dir): t for t in tasks}
            done = 0
            for fut in as_completed(futures):
                done += 1
                t = futures[fut]
                # Catch any unexpected exception per-task so one bad task
                # doesn't crash the executor loop. Synthesize a FAIL result
                # so the aggregate report still includes it.
                try:
                    r = fut.result()
                except Exception as exc:
                    r = {
                        "task": t.name,
                        "checks": {},
                        "overall": "FAIL",
                        "first_failure": "executor_exception",
                        "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                    }
                (log_dir / f"{r['task']}.json").write_text(json.dumps(r, indent=2))
                all_results.append(r)
                print(f"[{done}/{len(tasks)}] {r['task']} -> {r['overall']}"
                      + (f" (first failure: {r['first_failure']})"
                         if r['overall'] == 'FAIL' else ""),
                      file=sys.stderr, flush=True)

    # Aggregate outputs. When resuming, fold in any pre-existing JSONs so
    # the final report covers the full task set, not just the newly-run
    # subset.
    if args.resume_from:
        seen = {r["task"] for r in all_results}
        for p in sorted(log_dir.glob("*.json")):
            if p.stem in ("health_check_results",) or p.stem in seen:
                continue
            try:
                all_results.append(json.loads(p.read_text()))
            except Exception:
                pass
    (log_dir / "health_check_results.json").write_text(
        json.dumps(all_results, indent=2))
    md = render_report(all_results, log_dir)
    (log_dir / "health_check_report.md").write_text(md)
    print(md, flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
