"""Runs the oracle solve.sh in Docker to produce a real /home/agent/results/ dir for golden_prune; cached per-task. Returns None on any failure so callers can fall back to the bare solution/."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


# Per-task wall-time cap for solve.sh. Some scientific tasks run heavy
# simulations; 30 min is enough for most, big-data ones may need more.
SOLVE_TIMEOUT_SECONDS = 60 * 60

# Tag prefix for built images. Hashed Dockerfile contents go in the suffix
# so a Dockerfile edit forces a rebuild (instead of reusing a stale image).
IMAGE_PREFIX = "rubric_pipeline_oracle"


def _have_docker() -> bool:
    """True if `docker info` succeeds (daemon reachable)."""
    try:
        r = subprocess.run(
            ["docker", "info"],
            capture_output=True, text=True, timeout=10,
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _dockerfile_hash(dockerfile: Path) -> str:
    """8-char content hash so a Dockerfile edit triggers a rebuild."""
    h = hashlib.sha256(dockerfile.read_bytes()).hexdigest()
    return h[:8]


def _image_tag(task_dir: Path, dockerfile: Path) -> str:
    """Stable image tag per (task slug, dockerfile content)."""
    slug = task_dir.name.lower().replace("__", "-")
    return f"{IMAGE_PREFIX}:{slug}-{_dockerfile_hash(dockerfile)}"


def _image_exists(tag: str) -> bool:
    """`docker image inspect` returns 0 only if the image is locally present."""
    r = subprocess.run(
        ["docker", "image", "inspect", tag],
        capture_output=True, text=True,
    )
    return r.returncode == 0


def _build_image(task_dir: Path, tag: str, *, log) -> bool:
    """Build the image from environment/Dockerfile. Returns True on success."""
    env_dir = task_dir / "environment"
    dockerfile = env_dir / "Dockerfile"
    if not dockerfile.is_file():
        log(f"[docker_eval] no Dockerfile at {dockerfile}, skipping")
        return False

    log(f"[docker_eval] building image {tag} from {dockerfile} ...")
    cmd = [
        "docker", "build",
        "-f", str(dockerfile),
        "-t", tag,
        str(env_dir),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20 * 60)
    if r.returncode != 0:
        log(f"[docker_eval] build FAILED (rc={r.returncode}); stderr tail:")
        log(r.stderr[-1000:])
        return False
    return True


def _recover_outputs_from_solution_copy(solution_copy: Path,
                                        results_dir: Path, *, log) -> int:
    """If results/ is empty but the writable solution copy has output files
    (answer.json, report.md, figures/, code/), copy them into results/.

    Many solve.py scripts write output back to Path(__file__).parent (the
    solution dir) rather than /home/agent/results/. This mirrors what the
    agent would produce.

    Returns number of files recovered.
    """
    # Check if results/ already has real content.
    existing = [p for p in results_dir.rglob("*")
                if p.is_file() and not p.name.startswith("_container_")]
    if existing:
        return 0  # results/ already populated, nothing to recover

    # Look for output artifacts in the solution copy.
    # These are files that solve.py generates (not part of the original
    # source): answer.json, report.md, figures/*.png, code/*.py
    recovered = 0
    for name in ("answer.json", "report.md"):
        src = solution_copy / name
        if src.is_file():
            shutil.copy2(src, results_dir / name)
            recovered += 1
    for subdir in ("figures", "code"):
        src_dir = solution_copy / subdir
        if not src_dir.is_dir():
            continue
        dst_dir = results_dir / subdir
        dst_dir.mkdir(parents=True, exist_ok=True)
        for f in src_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, dst_dir / f.name)
                recovered += 1
    if recovered:
        log(f"[docker_eval] recovered {recovered} output files from "
            f"solution copy -> results/")
    return recovered


def _run_container(task_dir: Path, tag: str, results_dir: Path, *, log) -> bool:
    """Execute solve.sh inside the container. Capture stdout/stderr to log.

    Returns True iff the container exited 0 AND wrote at least one file
    to results_dir.
    """
    data_dir = task_dir / "data"
    solution_dir = task_dir / "solution"
    if not solution_dir.is_dir():
        log(f"[docker_eval] no solution/ at {solution_dir}")
        return False

    results_dir.mkdir(parents=True, exist_ok=True)
    # Pre-create the subdirs the Dockerfile expects (code/, figures/).
    # solve.sh may rely on them existing.
    (results_dir / "code").mkdir(parents=True, exist_ok=True)
    (results_dir / "figures").mkdir(parents=True, exist_ok=True)

    # Copy solution/ to a writable temp dir. Many solve.py scripts write
    # output back to Path(__file__).parent (the solution dir). Mounting
    # the original as :ro causes ~50 tasks to crash with EROFS. The temp
    # copy is ephemeral — original source files are never modified.
    with tempfile.TemporaryDirectory(prefix="docker_eval_sol_") as tmp:
        solution_copy = Path(tmp) / "solution"
        shutil.copytree(solution_dir, solution_copy)
        # Make everything writable (copytree preserves perms from source).
        for p in solution_copy.rglob("*"):
            if p.is_file():
                p.chmod(p.stat().st_mode | 0o644)
        # Pre-create output subdirs in the copy too (some solve.py scripts
        # write figures/ and code/ relative to __file__).
        (solution_copy / "code").mkdir(exist_ok=True)
        (solution_copy / "figures").mkdir(exist_ok=True)

        # Bind-mount at both /home/agent/solution and /solution; tasks use either path inconsistently.
        cmd = [
            "docker", "run", "--rm",
            "-v", f"{solution_copy.resolve()}:/home/agent/solution:rw",
            "-v", f"{solution_copy.resolve()}:/solution:rw",
        ]
        if data_dir.is_dir():
            cmd += [
                "-v", f"{data_dir.resolve()}:/home/agent/data:ro",
                "-v", f"{data_dir.resolve()}:/data:ro",
            ]
        cmd += [
            "-v", f"{results_dir.resolve()}:/home/agent/results:rw",
            # Run as the host user so written files aren't root-owned.
            "--user", f"{os.getuid()}:{os.getgid()}",
            # Redirect tool caches to /tmp (writable). Otherwise numba's
            # @njit cache and matplotlib's font cache try to write next to
            # the source files and fail.
            "-e", "NUMBA_CACHE_DIR=/tmp/numba_cache",
            "-e", "MPLCONFIGDIR=/tmp/mpl_cache",
            "-e", "HOME=/tmp",  # general fallback for tools that probe $HOME
            "-w", "/home/agent/solution",  # CWD = solution dir for bare `python solve.py`
            tag,
            # bash <path> (not bash -c) so $0 is the script path; many solve.sh use $(dirname "$0").
            "bash", "/home/agent/solution/solve.sh",
        ]

        log(f"[docker_eval] running container: image={tag}  results={results_dir}")
        try:
            r = subprocess.run(
                cmd, capture_output=True, text=True,
                timeout=SOLVE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            log(f"[docker_eval] TIMEOUT after {SOLVE_TIMEOUT_SECONDS}s")
            return False

        # Persist the container stdout/stderr next to the results for debugging.
        (results_dir / "_container_stdout.log").write_text(r.stdout or "")
        (results_dir / "_container_stderr.log").write_text(r.stderr or "")

        if r.returncode != 0:
            log(f"[docker_eval] solve.sh FAILED (rc={r.returncode}); stderr tail:")
            log((r.stderr or "")[-1000:])
            return False

        # If results/ is empty but solve.py wrote to the solution copy,
        # recover those outputs into results/.
        _recover_outputs_from_solution_copy(solution_copy, results_dir, log=log)

    # Sanity: did anything land in results?
    artifacts = [p for p in results_dir.rglob("*")
                  if p.is_file() and not p.name.startswith("_container_")]
    if not artifacts:
        log("[docker_eval] container exited 0 but results dir is empty")
        return False
    log(f"[docker_eval] success: {len(artifacts)} files in {results_dir}")
    return True


def ensure_golden_results(task_dir: Path, out_dir: Path, *,
                          log=None, force_rebuild: bool = False
                          ) -> Path | None:
    """Build image (if needed) + run solve.sh + return path to results/.

    Returns None on any failure — caller should fall back to `solution/`.
    Cached at `out_dir / "golden_results"`. Re-runs when the Dockerfile or
    solve.sh changes (sentinel file tracks the inputs' content hash).
    """
    if log is None:
        log = lambda s: print(s, file=sys.stderr, flush=True)

    if not _have_docker():
        log("[docker_eval] docker daemon not reachable, skipping")
        return None

    dockerfile = task_dir / "environment" / "Dockerfile"
    solve_sh = task_dir / "solution" / "solve.sh"
    if not dockerfile.is_file() or not solve_sh.is_file():
        log(f"[docker_eval] missing Dockerfile or solve.sh; skipping")
        return None

    # Sentinel for cache validity: hash of Dockerfile + solve.sh contents.
    sentinel_text = (
        _dockerfile_hash(dockerfile)
        + ":"
        + hashlib.sha256(solve_sh.read_bytes()).hexdigest()[:8]
    )
    results_dir = out_dir / "golden_results"
    sentinel_path = out_dir / "golden_results.sentinel"

    # Cache hit?
    if not force_rebuild and results_dir.is_dir() and sentinel_path.is_file():
        if sentinel_path.read_text().strip() == sentinel_text:
            log(f"[docker_eval] cache hit: {results_dir}")
            return results_dir
        log("[docker_eval] cache stale (Dockerfile or solve.sh changed)")

    # Rebuild image only when missing or forced. Image rebuilds are gated by
    # Dockerfile hash baked into the tag.
    tag = _image_tag(task_dir, dockerfile)
    if force_rebuild or not _image_exists(tag):
        if not _build_image(task_dir, tag, log=log):
            return None
    else:
        log(f"[docker_eval] image cached: {tag}")

    # Fresh results dir.
    if results_dir.exists():
        shutil.rmtree(results_dir)
    ok = _run_container(task_dir, tag, results_dir, log=log)
    if not ok:
        return None

    sentinel_path.write_text(sentinel_text + "\n")
    return results_dir
