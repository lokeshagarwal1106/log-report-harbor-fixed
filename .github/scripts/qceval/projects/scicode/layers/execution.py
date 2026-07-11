"""Pre-Harbor execution layers: build the image and prove behavior with docker.

These mirror the real workflows: docker build environment/, then docker run with
the prod bind-mounts and the canonical test.sh. They need docker, not Harbor;
Harbor is only for the agent rollout, and the verifier/golden/determinism path is
reproducible with docker alone.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from pathlib import Path

from qceval.context import Context, TaskBundle
from qceval.registry import layer
from qceval.result import CheckResult, LayerResult, check, checks, skip
from qceval.services.docker import safe_tag


def _ctx_dir(task: TaskBundle) -> Path:
    env = task.dir / "environment"
    return env if env.is_dir() else task.dir


def _image(ctx: Context, task: TaskBundle) -> str | None:
    """Build (once) the default image and cache the tag on ctx, keyed per task so a
    corpus run can't reuse task A's image for task B. Reuses an image already built
    by build_reproducible. Parallel-safe. Returns None if it won't build."""
    key = ("image", task.dir.name)
    with ctx.lock():
        if key in ctx.cache:
            return ctx.cache[key]
        cdir = _ctx_dir(task)
        if not (cdir / "Dockerfile").exists():
            ctx.cache[key] = None
            return None
        tag = safe_tag(f"qceval-{task.dir.name}")
        res = ctx.docker.build(cdir, tag=tag)
        ctx.cache[key] = tag if res.ok else None
        ctx.cache[("build_res", task.dir.name)] = res
        return ctx.cache[key]


def _run_verifier(ctx: Context, tag: str, task: TaskBundle, results_src: Path,
                  *, results_rw: bool = False) -> float | None:
    """Run the task's verifier in the image with prod-equivalent mounts and the
    canonical test.sh; return the reward, or None if none was written."""
    mp = ctx.manifest.mount_paths
    tests_c = mp.get("tests", "/tests")
    base = task.dir.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        logs = tmpd / "logs"
        logs.mkdir()
        tests_dir = tmpd / "tests"
        src_tests = base / "tests"
        if src_tests.is_dir():
            shutil.copytree(src_tests, tests_dir)
        else:
            tests_dir.mkdir()
        if ctx.manifest.canonical_test_sh:
            canon = Path(ctx.manifest.canonical_test_sh)
            if canon.exists():
                shutil.copy(canon, tests_dir / "test.sh")
        mounts = [
            f"{tests_dir}:{tests_c}:ro",
            f"{logs}:/logs/verifier:rw",
            f"{results_src.resolve()}:{mp.get('results', '/home/agent/results')}:{'rw' if results_rw else 'ro'}",
        ]
        data = base / "environment" / "data"
        if data.is_dir():
            mounts.append(f"{data}:{mp.get('data', '/home/agent/data')}:ro")
        # The canonical test.sh runs llm_judge.py in-container, which needs the keys.
        ctx.docker.run(tag, f"bash {tests_c}/test.sh", mounts=mounts,
                       env=["ANTHROPIC_API_KEY", "OPENAI_API_KEY"])
        rt = logs / "reward.txt"
        if rt.exists():
            try:
                return float(rt.read_text().strip())
            except ValueError:
                return None
        return None


def _build_failure_fix(err: str, task_dir: Path) -> str:
    """Turn a raw docker build error tail into one actionable line."""
    e = err.lower()
    if ("failed to compute cache key" in e or "failed to calculate checksum" in e
            or ("copy" in e and "not found" in e)):
        m = re.search(r">>>\s*(?:COPY|ADD)\s+(\S+)", err, re.IGNORECASE)
        src = m.group(1) if m else None
        if src:
            rel = src.lstrip("./")
            want = "environment/" + rel
            if (task_dir / rel).exists():
                return (f"environment/Dockerfile copies {src}, but the source is at the task "
                        f"root ({src}), not {want}. Move {src} into environment/ so it becomes "
                        f"{want} — Docker builds from environment/ and cannot see task-root "
                        "files. Do not delete the COPY line or the agent loses its inputs.")
            return (f"environment/Dockerfile copies {src}, which does not exist at {want}. "
                    f"Either create {want} (with the files the task needs) or delete that "
                    "COPY line. Docker copies from environment/, so a Dockerfile path like "
                    f"'{src}' means '{want}'.")
        return ("a COPY/ADD line points at a path that does not exist under environment/. "
                "Create the missing path under environment/, or delete the COPY line.")
    if ("no matching distribution" in e or "could not find a version" in e
            or "no such package" in e):
        return "a pip install failed; check the package name and version pinned in the Dockerfile"
    if ("failed to resolve" in e or "pull access denied" in e or "manifest unknown" in e
            or "not found: manifest" in e):
        return "the base image could not be pulled; check the FROM line in the Dockerfile"
    return "the image failed to build from environment/; see the error tail above"


# --------------------------------------------------------------------------- #
@layer(phase="docker", blocking=True)
def build_reproducible(ctx: Context) -> LayerResult:
    """The task image builds from environment/. SciCode Dockerfiles pip-install at
    build time, so the build needs network; we build on the host arch by default.
    Set manifest extra.build_archs to a list to force specific platforms (needs buildx)."""
    t = ctx.task
    cdir = _ctx_dir(t)
    if not (cdir / "Dockerfile").exists():
        return skip("no Dockerfile")
    archs = ctx.manifest.extra.get("build_archs") or [None]  # None = host platform
    items: list[CheckResult] = []
    last_ok_tag = None
    for arch in archs:
        suffix = arch.split("/")[-1] if arch else "host"
        tag = safe_tag(f"qceval-{t.dir.name}-{suffix}")
        res = ctx.docker.build(cdir, tag=tag, platform=arch)
        if res.ok:
            last_ok_tag = tag
        items.append(CheckResult(
            f"builds_{suffix}", res.ok, severity="critical",
            detail=(res.stderr or res.stdout)[-400:] if not res.ok else "ok",
            fix=("image builds from environment/ on this platform" if res.ok
                 else _build_failure_fix(res.stderr or res.stdout, t.dir)),
        ))
    # share a built image with the downstream docker layers (avoids rebuild)
    if last_ok_tag is not None:
        ctx.cache[("image", t.dir.name)] = last_ok_tag
    return checks(items)


@layer(phase="docker", blocking=True)
def solution_docker(ctx: Context) -> LayerResult:
    """The reference solution's top-level imports succeed inside the built image."""
    t = ctx.task
    if not t.exists("solution/solve.py"):
        return skip("no solution/solve.py")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    # extract solve.py's top-level imports and try them inside the image
    import ast
    mods = set()
    try:
        tree = ast.parse(t.text("solution/solve.py") or "")
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods.add(node.module.split(".")[0])
    except SyntaxError as e:
        return check("solve_parses", False, critical=True, detail=str(e),
                     fix="solve.py must parse")
    # Drop first-party modules (a sibling .py in solution/): importing them bare in the
    # image without the solution dir on sys.path would false-fail. We only probe that
    # the image supplies the third-party/stdlib deps.
    local = {p.stem for p in (t.dir / "solution").glob("*.py")}
    mods -= local
    if not mods:
        return skip("no third-party top-level imports to check")
    pyimports = "; ".join(f"import {m}" for m in sorted(mods))
    res = ctx.docker.run(tag, f"python -c '{pyimports}' && echo OK")
    return check("solve_imports_in_image", res.ok,
                 detail=(res.stderr or "")[-300:] if not res.ok else f"imported {sorted(mods)}",
                 fix="solve.py top-level imports must succeed in the image")


@layer(phase="docker", blocking=True)
def oracle_bidirectional(ctx: Context) -> LayerResult:
    """The golden scores high (>= golden_min) AND a no-op scores low (<= broken_max),
    run in the image with prod-equivalent mounts and the canonical test.sh. SciCode
    rewards are weighted (0.30 programmatic + 0.70 judge), so the golden is not expected
    to hit exactly 1.0; the bar is the same >= 0.9 the old golden self-test used."""
    t = ctx.task
    if not (t.dir / "solution").is_dir():
        return skip("no solution/ to validate")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    gmin = float(ctx.manifest.extra.get("golden_min_reward", 0.9))
    bmax = float(ctx.manifest.extra.get("broken_max_reward", 0.3))

    golden = _run_verifier(ctx, tag, t, t.dir / "solution")
    items = [CheckResult("golden_passes", golden is not None and golden >= gmin,
                         severity="critical",
                         detail=f"golden reward={golden} (need >= {gmin})",
                         fix="golden must pass its own verifier; check tolerances, rubric, and that the in-container judge keys are set")]

    # broken direction needs a project adapter to make a no-op/reverted variant
    if ctx.adapter is not None and hasattr(ctx.adapter, "mutate_solution"):
        try:
            broken_dir = Path(ctx.adapter.mutate_solution(t.dir))
            broken = _run_verifier(ctx, tag, t, broken_dir)
            items.append(CheckResult("broken_fails", broken is not None and broken <= bmax,
                                     severity="critical",
                                     detail=f"broken reward={broken} (need <= {bmax})",
                                     fix="a no-op solution must score low (verifier must discriminate)"))
        except Exception as e:
            items.append(CheckResult("broken_fails", False,
                                     detail=f"mutate_solution failed: {e}",
                                     fix="adapter.mutate_solution must yield a broken variant dir"))
    else:
        items.append(CheckResult("broken_direction_available", False, severity="minor",
                                 detail="no adapter.mutate_solution; only the golden direction ran",
                                 fix="add a project adapter so the no-op-must-fail direction is checked"))
    return checks(items)


# Determinism is near-exact, NOT the (loose) grading tolerance: a deterministic
# solution reproduces answer.json bit-for-bit. This tiny rel tolerance only absorbs
# float non-associativity from BLAS threading; it still catches timings/RNG.
_DETERMINISM_TOL = 1e-9


def _answer_divergences(a_text: str, b_text: str, tol: float) -> tuple[bool, list[str]]:
    """Compare two answer.json texts field-by-field. Returns (parsed_ok, divergences).
    Numbers must agree within tol (relative or absolute); everything else exactly.
    Each divergence names the JSON path and the two values (and the delta for numbers)."""
    try:
        a = json.loads(a_text)
        b = json.loads(b_text)
    except (json.JSONDecodeError, ValueError) as exc:
        return False, [f"answer.json did not parse as JSON on a run: {exc}"]

    out: list[str] = []

    def is_num(x: object) -> bool:
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    def walk(path: str, x: object, y: object) -> None:
        if is_num(x) and is_num(y):
            if not math.isclose(float(x), float(y), rel_tol=tol, abs_tol=tol):
                out.append(f"{path} = {x} vs {y} (Δ={abs(float(x) - float(y)):.4g} > tol {tol})")
        elif isinstance(x, dict) and isinstance(y, dict):
            for k in dict.fromkeys([*x, *y]):
                if k not in x or k not in y:
                    out.append(f"{path}.{k} present in only one run")
                else:
                    walk(f"{path}.{k}", x[k], y[k])
        elif isinstance(x, list) and isinstance(y, list):
            if len(x) != len(y):
                out.append(f"{path} list length {len(x)} vs {len(y)}")
            else:
                for i, (xi, yi) in enumerate(zip(x, y)):
                    walk(f"{path}[{i}]", xi, yi)
        elif x != y:
            out.append(f"{path} = {x!r} vs {y!r}")

    walk("answer", a, b)
    return True, out


@layer(phase="docker", blocking=True)
def determinism(ctx: Context) -> LayerResult:
    """Running the solution twice yields answer.json within tolerance. A field
    diverging beyond tolerance is a critical FAIL — non-determinism makes the
    tolerance-based grading unreliable."""
    t = ctx.task
    if not t.exists("solution/solve.sh"):
        return skip("no solution/solve.sh")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")

    def one_run() -> str | None:
        mp = ctx.manifest.mount_paths
        results_c = mp.get("results", "/home/agent/results")
        solution_c = mp.get("solution", "/home/agent/solution")
        stage = "/tmp/qceval-solution-src"
        sentinel = "===QCEVAL_ANSWER_JSON==="
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "solution"
            shutil.copytree(t.dir / "solution", src)
            # Run solve.py on the container's OWN writable fs, never a bind mount:
            # writes to a bind mount (results/, or __pycache__ / numba cache under
            # solution/) fail with EPERM through this Docker file-sharing layer.
            # Stage the solution via a read-only mount (reads are fine), copy it
            # into the container, run there, and read answer.json back over stdout.
            mounts = [f"{src}:{stage}:ro"]
            data = (t.dir / "environment" / "data").resolve()
            if data.is_dir():
                mounts.append(f"{data}:{mp.get('data', '/home/agent/data')}:ro")
            cmd = (f"rm -rf {solution_c} && cp -r {stage} {solution_c} && cd /home/agent && "
                   f"bash {solution_c}/solve.sh >/tmp/solve.log 2>&1 && "
                   f"printf '%s' '{sentinel}' && cat {results_c}/answer.json")
            res = ctx.docker.run(tag, cmd, mounts=mounts)
            out = res.stdout or ""
            return out.split(sentinel, 1)[1] if sentinel in out else None

    a, b = one_run(), one_run()
    tol = _DETERMINISM_TOL
    if a is None or b is None:
        return check("deterministic", False, critical=True,
                     detail="answer.json missing from at least one run (solve.sh failed or wrote nothing)",
                     fix="make solve.sh run cleanly and write answer.json on every run")
    parsed_ok, divs = _answer_divergences(a, b, tol)
    if not parsed_ok:
        return check("deterministic", False, critical=True, detail=divs[0],
                     fix="answer.json must be valid JSON on every run")
    if not divs:
        return check("deterministic", True,
                     detail=f"answer.json matches within tol {tol} across 2 runs")
    shown = "; ".join(divs[:6]) + (f" (+{len(divs) - 6} more)" if len(divs) > 6 else "")
    return check("deterministic", False, critical=True,
                 detail=f"answer.json diverged across 2 runs: {shown}",
                 fix="answer.json must reproduce exactly. Seed all randomness "
                     "(numpy/torch/random, PYTHONHASHSEED), and do NOT write "
                     "non-reproducible values into answer.json — wall-clock timings "
                     "(e.g. *_runtimes_ms), timestamps, or unsorted set/dict output. "
                     "Move incidental timings to the report, not the graded answer.")


_GRADER_SENTINEL = "===QCEVAL_GRADER_JSON==="


@layer(phase="docker", blocking=True)
def grader_robustness(ctx: Context) -> LayerResult:
    """Each shipped grader (check_programmatic.py / check_structural.py) must handle
    a degenerate results dir: run against an EMPTY output dir it must exit 0 and
    write parseable JSON scoring 0.0. A grader that crashes on missing output is
    indistinguishable from a legitimate 0.0 under test.sh's fallback, so a crash is
    a critical defect. Runs in the built image with tests/ mounted ro; never runs
    llm_judge.py, so no API keys are needed."""
    t = ctx.task
    graders = [g for g in ("check_programmatic.py", "check_structural.py")
               if t.exists(f"tests/{g}")]
    if not graders:
        return skip("no programmatic/structural graders shipped")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    tests_c = ctx.manifest.mount_paths.get("tests", "/tests")
    mounts = [f"{(t.dir / 'tests').resolve()}:{tests_c}:ro"]
    items: list[CheckResult] = []
    for g in graders:
        name = f"{g.removesuffix('.py')}_handles_empty_output"
        cmd = (f"mkdir -p /tmp/qceval-empty && "
               f"python3 {tests_c}/{g} --output /tmp/qceval-empty "
               f"--result-file /tmp/g.json >/tmp/grader.log 2>&1; ec=$?; "
               f"printf '%s' '{_GRADER_SENTINEL}'; cat /tmp/g.json 2>/dev/null; exit $ec")
        res = ctx.docker.run(tag, cmd, mounts=mounts)
        out = res.stdout or ""
        payload = out.split(_GRADER_SENTINEL, 1)[1] if _GRADER_SENTINEL in out else ""
        fix = ("grader must score 0 without crashing on empty output; a crash is "
               "indistinguishable from a legitimate 0.0 under test.sh's fallback")
        if res.exit_code != 0:
            items.append(CheckResult(
                name, False, severity="critical",
                detail=f"tests/{g} exited {res.exit_code} on an empty results dir",
                fix=fix))
            continue
        try:
            data = json.loads(payload)
        except (json.JSONDecodeError, ValueError):
            items.append(CheckResult(
                name, False, severity="critical",
                detail=f"tests/{g} wrote no parseable JSON result file on an empty results dir",
                fix=fix))
            continue
        score = data.get("score", data.get("score_fraction")) if isinstance(data, dict) else None
        ok = isinstance(score, (int, float)) and not isinstance(score, bool) and 0.0 <= score <= 0.05
        items.append(CheckResult(
            name, ok, severity="critical",
            detail=f"tests/{g} on an empty results dir: exit 0, score={score!r} "
                   "(need a numeric score <= 0.05)",
            fix="" if ok else fix))
    return checks(items)


@layer(phase="harness", blocking=False)
def refusal_probe(ctx: Context) -> LayerResult:
    """Probe each target model for a refusal on this instruction (advisory)."""
    if not hasattr(ctx.harness, "refusal_probe"):
        return skip("harness has no refusal_probe")
    items: list[CheckResult] = []
    for model in (ctx.manifest.target_models or []):
        refused = ctx.harness.refusal_probe(ctx.task.dir, model)
        items.append(CheckResult(f"no_refusal_{model}", not refused,
                                 fix="document a fallback model or drop the task"))
    if not items:
        return skip("no target_models in manifest")
    return checks(items)
