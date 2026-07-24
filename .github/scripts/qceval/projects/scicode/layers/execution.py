"""Pre-Harbor execution layers: build the image and prove behavior with docker.

These mirror the real workflows: docker build environment/, then docker run with
the prod bind-mounts and the canonical test.sh. They need docker, not Harbor;
Harbor is only for the agent rollout, and the verifier/golden/determinism path is
reproducible with docker alone.
"""
from __future__ import annotations

import json
import math
import os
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


def _get_in(d, *keys):
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _normalized_score(value: object) -> float | None:
    """Return a numeric score only when it obeys the verifier's [0, 1] contract.

    ``bool`` is deliberately excluded even though it is an ``int`` subclass, and
    numeric-looking strings are not coerced.  Accepting either would let malformed
    component JSON silently participate in reward arithmetic.  Non-finite values
    and values outside the unit interval are equally invalid.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    score = float(value)
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        return None
    return score


def _programmatic_score_check(_task_type: str | None, details: object) -> CheckResult:
    """Validate the golden component that enters aggregation.

    Every task type must expose a numeric, normalized programmatic component, and the
    reference solution must earn full deterministic credit. A partial golden is a broken
    acceptance contract even when the combined reward happens to clear its bar.
    """
    raw = _get_in(details, "components", "programmatic", "score")
    score = _normalized_score(raw)
    ok = score == 1.0
    if raw is None:
        failure = ("reward_details.json is missing components.programmatic.score; "
                   "every task must expose the deterministic score that "
                   "enters reward aggregation")
    elif score is None:
        failure = (f"check_programmatic.py emitted score={raw!r}, which is not a finite "
                   "JSON number in [0, 1]; malformed or unnormalized component scores "
                   "cannot enter reward aggregation")
    else:
        failure = (f"the golden solution earned programmatic score={score!r}; a valid "
                   "reference solution must pass every deterministic "
                   "check and earn exactly 1.0")
    return CheckResult(
        "programmatic_golden_full_credit",
        ok,
        severity="critical",
        detail=("golden programmatic score=1.0 (all deterministic checks pass)"
                if ok else failure),
        fix="" if ok else
            "make the golden satisfy every valid deterministic check, make "
            "check_programmatic.py emit a numeric score in [0, 1], and make test.sh "
            "record it at components.programmatic.score",
    )


def _setup_error_groups(errors: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Partition test.sh's label-prefixed setup diagnostics by component.

    ``run_substep`` prefixes every component error with its fixed label.  Older
    templates used ``programmatic:`` for the same component.  Anything without a
    recognized label stays generic rather than being guessed to be a judge error.
    """
    programmatic: list[str] = []
    judge: list[str] = []
    generic: list[str] = []
    for error in errors:
        normalized = error.lstrip().lower()
        if normalized.startswith(("check_programmatic:", "check_programmatic ",
                                  "programmatic:", "programmatic ")):
            programmatic.append(error)
        elif normalized.startswith(("llm_judge:", "llm_judge ")):
            judge.append(error)
        else:
            generic.append(error)
    return programmatic, judge, generic


def _verifier_env(task: TaskBundle) -> list[str]:
    """Production-equivalent verifier environment for docker QC."""
    env = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY"]
    verifier_env = (task.toml.get("verifier") or {}).get("env") or {}
    task_type = verifier_env.get("SCICODE_TASK_TYPE")
    if isinstance(task_type, str):
        env.append(f"SCICODE_TASK_TYPE={task_type}")
    return env


def _preserve_golden_verifier_artifacts(
    eval_dir: Path, logs_dir: Path, artifact_dir: Path,
) -> None:
    """Keep the golden component results and traces after verifier temp cleanup.

    The task's test.sh writes structured component results inside the disposable
    container and their stdout/stderr traces into the verifier log mount. Copy only
    those four component files; general verifier traces remain ephemeral. Artifact
    retention is diagnostic and must never change the QC verdict.
    """
    try:
        artifact_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    for source, name in (
        (eval_dir / "programmatic.json", "programmatic.json"),
        (logs_dir / "check_programmatic.log", "check_programmatic.log"),
        (eval_dir / "llm_judge.json", "llm_judge.json"),
        (logs_dir / "llm_judge.log", "llm_judge.log"),
    ):
        try:
            # Do not follow a task-created symlink out of the temporary mount.
            if source.is_symlink() or not source.is_file():
                continue
            (artifact_dir / name).write_bytes(source.read_bytes())
        except OSError:
            continue


def _run_verifier(ctx: Context, tag: str, task: TaskBundle, results_src: Path,
                  *, results_rw: bool = False,
                  artifact_dir: Path | None = None) -> tuple[float | None, dict]:
    """Run the task's verifier in the image with prod-equivalent mounts.
    Returns (reward | None, details) where details is the verifier's own
    reward_details.json (setup_errors + component scores), {} if it wrote none."""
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
        eval_dir = tmpd / "eval"
        if artifact_dir is not None:
            eval_dir.mkdir()
            mounts.append(f"{eval_dir}:/tmp/eval:rw")
        data = base / "environment" / "data"
        if data.is_dir():
            mounts.append(f"{data}:{mp.get('data', '/home/agent/data')}:ro")
        # The canonical test.sh runs llm_judge.py in-container, which needs the keys.
        res = ctx.docker.run(
            tag, f"bash {tests_c}/test.sh", mounts=mounts, env=_verifier_env(task)
        )
        if artifact_dir is not None:
            _preserve_golden_verifier_artifacts(eval_dir, logs, artifact_dir)
        # Infra failure must NOT be reported as a science failure. Discarding this result
        # meant a docker timeout / OOM / image-start failure produced reward=None, which
        # the caller rendered as a CRITICAL "golden must pass its own verifier; check your
        # tolerances and rubric" — REJECTING a sound task and sending the author to audit
        # science that was never run. Exit codes: 124 timeout, 125 daemon, 126/127 exec,
        # 137 OOM-kill.
        if res.exit_code in _INFRA_EXIT_CODES:
            raise _InfraFailure(
                f"the verifier container failed to run (exit {res.exit_code}): "
                f"{(res.stderr or res.stdout or '').strip()[-300:]}")
        # test.sh writes reward_details.json next to reward.txt: it carries the verifier's
        # OWN setup_errors (e.g. "llm_judge: no API key", "ImportError: anthropic") and the
        # component split. Reading it lets the caller say WHY a golden scored low instead of
        # blaming the science — a missing package or key used to surface as "golden must
        # pass its own verifier; check your tolerances and rubric".
        details = {}
        dj = logs / "reward_details.json"
        if dj.exists():
            try:
                details = json.loads(dj.read_text())
            except (json.JSONDecodeError, ValueError):
                details = {}
        rt = logs / "reward.txt"
        reward = None
        if rt.exists():
            try:
                reward = _normalized_score(float(rt.read_text().strip()))
            except ValueError:
                reward = None
        return reward, details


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
def pdf_runtime_available(ctx: Context) -> LayerResult:
    """Every PDF-bearing task exposes one harness-independent reading stack.

    Provider CLIs differ: Gemini can forward a binary read natively, Claude Code
    shells out to pdftoppm, and Codex relies on local extraction.  Probe the built
    task image itself so a Dockerfile comment or misspelled package cannot pass.
    """
    t = ctx.task
    if not t.files("environment/data/**/*.pdf"):
        return skip("no mounted PDFs")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    command = (
        "command -v pdftotext >/dev/null && "
        "command -v pdftoppm >/dev/null && "
        "command -v pdfinfo >/dev/null && "
        "python -c 'import pdfplumber, pypdf'"
    )
    res = ctx.docker.run(tag, command)
    return check(
        "pdf_reading_stack", res.ok, critical=True,
        detail=(
            "pdftotext, pdftoppm, pdfinfo, pypdf, and pdfplumber are available"
            if res.ok else (res.stderr or res.stdout or "PDF runtime probe failed")[-400:]
        ),
        fix=(
            "retain the common task-image PDF stack: install poppler-utils with apt "
            "and pypdf plus pdfplumber with pip"
        ),
    )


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
    # This probe exists to catch missing PIP packages before the expensive oracle
    # run, so drop first-party modules: a module that ships as a FILE anywhere in the
    # solution tree cannot be missing from the image, and importing it bare would skip
    # whatever sys.path bootstrap solve.py does and false-fail (determinism executes
    # solve.sh for real and owns that path). Only the third-party/stdlib deps remain.
    local = {p.stem for p in t.files("solution/*.py", "solution/**/*.py")}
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
    rewards use the task type's fixed programmatic/judge split, so the combined golden need
    not hit exactly 1.0; its deterministic component must independently earn 1.0."""
    t = ctx.task
    if not (t.dir / "solution").is_dir():
        return skip("no solution/ to validate")
    # The judge runs INSIDE the container. With no key the judge scores 0, the golden lands
    # at only its type-specific programmatic share, and the task is
    # REJECTED for a missing credential. An unrunnable check must skip, not reject.
    if not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        return skip("no ANTHROPIC_API_KEY: the in-container judge cannot run, so the "
                    "golden's reward would be programmatic-only and meaningless")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    gmin = float(ctx.manifest.extra.get("golden_min_reward", 0.9))
    bmax = float(ctx.manifest.extra.get("broken_max_reward", 0.3))

    artifact_path = (os.environ.get("QCEVAL_GOLDEN_ARTIFACT_DIR") or "").strip()
    golden, gdetails = _run_verifier(
        ctx, tag, t, t.dir / "solution",
        artifact_dir=Path(artifact_path) if artifact_path else None,
    )

    # Validate the deterministic component even when test.sh also reports setup errors.
    # The old early return below hid a missing/malformed programmatic component and called
    # every setup failure a judge failure, including check_programmatic.py crashes.
    programmatic_check = _programmatic_score_check(t.task_type, gdetails)

    raw_setup_errors = _get_in(gdetails, "setup_errors")
    if isinstance(raw_setup_errors, list):
        setup_errors = [str(e) for e in raw_setup_errors]
    elif raw_setup_errors is None:
        setup_errors = []
    else:
        setup_errors = [f"malformed setup_errors field: {raw_setup_errors!r}"]
    if setup_errors:
        programmatic_errors, judge_errors, generic_errors = _setup_error_groups(setup_errors)
        items: list[CheckResult] = []

        if programmatic_errors:
            items.append(CheckResult(
                "check_programmatic_setup", False, severity="critical",
                detail=("the deterministic component did not complete cleanly: "
                        + "; ".join(programmatic_errors)[:280]),
                fix="fix tests/check_programmatic.py or its runtime dependencies; inspect "
                    "the check_programmatic verifier log named in the diagnostic",
            ))

        # WHO owns the fault decides the verdict:
        #
        #  * the IMAGE cannot run the judge (no anthropic / no module) -> the TASK is
        #    broken. llm_judge.py runs inside this image in production, so every model
        #    would be graded programmatic-only with the rubric silently scoring 0 — the
        #    exact defect that went unnoticed here for months. CRITICAL: this must block.
        #  * a TRANSIENT API failure (429/529/overloaded/timeout) -> nothing is wrong with
        #    the task; the check could not run. ERROR (re-run), never a rejection.
        #
        # (A missing key in the QC environment never reaches here — the layer skips above.)
        #
        # TODO(doctrine): this keyword branch over the JUDGE'S setup_errors text violates the
        # no-keyword-matching rule and is DEFERRED, not endorsed: the fix is structured
        # setup_errors (a machine-set transient/permanent field emitted by the hash-pinned
        # test.sh template), which is cross-cutting — it changes the template every task
        # vendors. Until that lands, inspect transient words only after the exact fixed
        # llm_judge label has attributed the component; programmatic and generic errors
        # never enter this heuristic.
        judge_blob = " ".join(judge_errors).lower()
        transient = bool(judge_errors) and any(k in judge_blob for k in (
            "429", "529", "rate limit", "rate_limit", "overloaded", "timed out",
            "timeout", "connection", "temporarily unavailable", "503", "502"))
        # A transient judge outage may ERROR the layer only when it is the sole fault.
        # If the deterministic component is also broken, raising here would hide that
        # task-owned critical failure. Preserve it and render the transient as advisory.
        if (transient and not programmatic_errors and not generic_errors
                and programmatic_check.passed):
            raise _InfraFailure(
                "the rubric judge could not reach the API while grading the golden "
                f"({'; '.join(judge_errors)[:200]}) — transient, re-run QC")
        if judge_errors:
            items.append(CheckResult(
                "llm_judge_setup", False,
                severity="major" if transient else "critical",
                detail=(("transient judge failure while another component also failed: "
                         if transient else "the rubric-judge component did not complete: ")
                        + "; ".join(judge_errors)[:280]),
                fix=("re-run QC after fixing the task-owned failures"
                     if transient else
                     "make llm_judge.py runnable inside the task image, including its "
                     "runtime dependencies and API-key wiring"),
            ))

        if generic_errors:
            items.append(CheckResult(
                "verifier_setup", False, severity="critical",
                detail=("the verifier reported an unclassified setup failure: "
                        + "; ".join(generic_errors)[:280]),
                fix="inspect the verifier trace and fix the failing aggregation/runtime step",
            ))

        items.append(programmatic_check)
        return checks(items, notes="verifier setup errors were attributed by component")

    gdetail = f"golden reward={golden} (need >= {gmin})"
    if _get_in(gdetails, "components", "llm_judge", "score") is not None:
        gdetail += f", judge={gdetails['components']['llm_judge']['score']}"
    # A sub-gmin golden is almost always specific rubric criteria failing, and the
    # per-criterion verdicts are already in hand (test.sh exports llm_judge_details).
    # Without naming them, the only visible fact is a scalar, and the author is sent
    # to "check tolerances and rubric" — an unactionable fix for a graded-artifact
    # problem. Name the failing criteria and their weights.
    scores = _get_in(gdetails, "llm_judge_details", "scores")
    if isinstance(scores, dict):
        # llm_judge.py aggregate(): {criterion_id: {"verdict", "weight", "pass"}}
        failing = [(k, v) for k, v in scores.items()
                   if isinstance(v, dict) and not v.get("pass")]
        failing.sort(key=lambda kv: -float(kv[1].get("weight") or 0))
        if failing:
            crit_text = {}
            rub = t.rubric
            for r in (rub.get("rubrics", []) if isinstance(rub, dict) else []):
                crit_text[str(r.get("id"))] = str(r.get("criterion") or "")
            lost = sum(float(v.get("weight") or 0) for _, v in failing)
            total = sum(float(v.get("weight") or 0) for v in scores.values()
                        if isinstance(v, dict))
            lines = []
            for k, v in failing[:10]:
                w = v.get("weight")
                w = int(w) if isinstance(w, float) and w.is_integer() else w
                text = crit_text.get(str(k), "")
                text = (text[:90] + "…") if len(text) > 90 else text
                # "criterion 3", never "#3" — GitHub autolinks #N to PRs in the QC comment
                lines.append(f'criterion {k} (w{w}) "{text}"')
            gdetail += (f". The golden failed criteria worth {int(lost)} of {int(total)}: "
                        + "; ".join(lines)
                        + (f" (+{len(failing) - 10} more)" if len(failing) > 10 else ""))
    items = [CheckResult("golden_passes", golden is not None and golden >= gmin,
                         severity="critical",
                         detail=gdetail,
                         fix="golden must pass its own verifier; check tolerances and rubric")]

    # The combined reward threshold cannot prove the deterministic grader is complete: a
    # golden earning partial programmatic credit can still clear gmin through its judge
    # component. This layer has the exact component result, so require the reference solution
    # to pass every deterministic check independently.
    items.append(programmatic_check)

    # broken direction needs a project adapter to make a no-op/reverted variant
    if ctx.adapter is not None and hasattr(ctx.adapter, "mutate_solution"):
        try:
            broken_dir = Path(ctx.adapter.mutate_solution(t.dir))
            broken, _ = _run_verifier(ctx, tag, t, broken_dir)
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

# Docker-level failures: the check could not RUN. These must never be scored as though
# the task were defective — an unrunnable check ERRORs or SKIPs, it does not REJECT.
_INFRA_EXIT_CODES = frozenset({124, 125, 126, 127, 137})


class _InfraFailure(RuntimeError):
    """The container could not run the check (timeout / OOM / exec failure)."""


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

    def nums_agree(x: float, y: float) -> bool:
        # NaN == NaN for this purpose: a legitimately-undefined statistic (an F-stat on a
        # degenerate cell) is reproducible, and math.isclose(nan, nan) is False — which
        # reported a perfectly deterministic golden as diverging.
        if math.isnan(x) and math.isnan(y):
            return True
        if math.isinf(x) or math.isinf(y):
            return x == y
        # RELATIVE only. A blanket abs_tol=1e-9 made every pair of values below 1e-9
        # compare equal, so a p-value swinging from 1.6e-83 to 1.2e-12 — 71 orders of
        # magnitude of RNG leakage — was certified deterministic. Exact 0.0 is the one
        # case needing an absolute floor (rel_tol is meaningless against zero).
        if x == 0.0 or y == 0.0:
            return abs(x - y) <= tol
        return math.isclose(x, y, rel_tol=tol, abs_tol=0.0)

    def walk(path: str, x: object, y: object) -> None:
        if is_num(x) and is_num(y):
            if not nums_agree(float(x), float(y)):
                # Report the ABSOLUTE delta alongside the relative one. A quantity whose
                # true value is zero (a constraint residual, an exact-recovery error) is
                # computed at ~1e-16 and never lands on exactly 0.0, so it takes the
                # relative branch and prints a terrifying "150% divergence" for an
                # absolute difference of 4e-16. That reads as a numerical bug in solve.py
                # and sends the author hunting for one. The absolute delta is what tells
                # them the truth: machine epsilon means the two files came from different
                # numerical environments, not that the maths is wrong.
                ad = abs(float(x) - float(y))
                rel = f"{ad / abs(float(y)):.1e}" if float(y) != 0.0 else "n/a"
                out.append(f"{path} = {x} vs {y} (Δ {ad:.1e} abs / {rel} rel; rel tol {tol})")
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
            # SKILL.md requires the oracle to be deterministic "(seeded, no wall clock,
            # no network)". Enforce it by RUNNING it that way: a solve.py that quietly
            # fetches a dataset or hits an API now fails here instead of in production.
            res = ctx.docker.run(tag, cmd, mounts=mounts, network=False)
            out = res.stdout or ""
            if sentinel not in out:
                return None
            payload = out.split(sentinel, 1)[1]
            # `cat` failing (no answer.json) still leaves the sentinel in stdout —
            # printf already succeeded — so the payload is "". Returning that would
            # reach json.loads("") below and surface a MISSING file as a MALFORMED
            # one ("Expecting value: line 1 column 1"), sending authors off to seed
            # their RNG. Empty payload == the file was never written.
            return payload or None

    a, b = one_run(), one_run()
    tol = _DETERMINISM_TOL
    if a is None or b is None:
        return check("deterministic", False, critical=True,
                     detail=("answer.json was not written to the results mount on at least one run: "
                             "solve.sh exited non-zero, or the answer was written somewhere else "
                             "(the harness invokes solve.sh with no arguments; the canonical runner "
                             "must pass /home/agent/results to solve.py)"),
                     fix="make solve.sh run cleanly and write answer.json into the results mount on every run")
    parsed_ok, divs = _answer_divergences(a, b, tol)
    if not parsed_ok:
        return check("deterministic", False, critical=True, detail=divs[0],
                     fix="answer.json must be valid JSON on every run")
    if divs:
        shown = "; ".join(divs[:6]) + (f" (+{len(divs) - 6} more)" if len(divs) > 6 else "")
        return check("deterministic", False, critical=True,
                     detail=f"answer.json diverged across 2 runs: {shown}",
                     fix="answer.json must reproduce exactly. Seed all randomness "
                         "(numpy/torch/random, PYTHONHASHSEED), and do NOT write "
                         "non-reproducible values into answer.json — wall-clock timings "
                         "(e.g. *_runtimes_ms), timestamps, or unsorted set/dict output. "
                         "Move incidental timings to the report, not the graded answer.")
    items = [CheckResult("deterministic", True,
                         detail=f"answer.json matches within tol {tol} across 2 runs")]

    # Flow edge solve.py -> committed golden. Reproducibility (above) is fresh-vs-fresh;
    # nothing yet asks whether the COMMITTED solution/answer.json is what solve.py
    # currently produces. Edit solve.py, forget to regenerate, and every downstream
    # check stays green while being wrong: check_programmatic's baked constants and the
    # rubric's quoted numbers all descend from the stale file. The fresh answer is
    # already in hand, so the comparison is free.
    #
    # Both sides of this comparison must come from THIS IMAGE. The fresh run does by
    # construction; the committed file does only if the author generated it in the image
    # too, which is what reference/local-testing.md prescribes (docker run ... solve.sh).
    # A golden produced on the author's host can differ from the image's BLAS/numpy by
    # more than the near-exact tolerance and fail here while solve.py is perfectly
    # deterministic — so every fix message below names the image explicitly.
    committed = t.text("solution/answer.json")
    if committed is None:
        items.append(CheckResult(
            "committed_golden_current", False, severity="critical",
            detail="solve.sh produces an answer.json but solution/answer.json is not committed",
            fix="commit the answer.json that solve.sh generates in the image"))
    else:
        c_ok, c_divs = _answer_divergences(committed, a, tol)
        if not c_ok:
            items.append(CheckResult(
                "committed_golden_current", False, severity="critical",
                detail=f"committed solution/answer.json does not parse: {c_divs[0]}",
                fix="regenerate answer.json by running solve.sh in the image"))
        elif c_divs:
            shown = "; ".join(c_divs[:6]) + (f" (+{len(c_divs) - 6} more)" if len(c_divs) > 6 else "")
            items.append(CheckResult(
                "committed_golden_current", False, severity="critical",
                detail=(f"committed solution/answer.json is not what solve.py produces in this "
                        f"image: {shown}"),
                # We only reach this branch after the two fresh in-image runs above agreed,
                # i.e. the image is already PROVEN bit-reproducible for this solve.py. So a
                # divergence here cannot be solve.py being non-deterministic — the committed
                # file simply was not produced by this image. Say that, instead of offering
                # the author a menu of maybes. Deltas at machine epsilon (see the abs Δ in
                # the detail) are the fingerprint of a different BLAS/numpy, i.e. the golden
                # was generated on the host.
                fix="solve.py IS deterministic here (two fresh runs in the image agreed), so "
                    "the committed answer.json was not produced by this image. Either it was "
                    "generated on your host — different BLAS/numpy rounds differently, and "
                    "machine-epsilon abs deltas above are the tell — or solve.py changed after "
                    "it was committed. Regenerate it in the image (reference/local-testing.md: "
                    "docker build environment/ && docker run ... solve.sh), then re-derive any "
                    "checker constants baked from the old values"))
        else:
            items.append(CheckResult(
                "committed_golden_current", True,
                detail=f"committed answer.json matches a fresh solve.sh run within tol {tol}"))
    return checks(items)


_GRADER_SENTINEL = "===QCEVAL_GRADER_JSON==="


def _grader_score(data: object) -> float | None:
    if not isinstance(data, dict):
        return None
    value = data.get("score", data.get("score_fraction"))
    return _normalized_score(value)


def _grader_breakdown(data: object) -> object:
    """Return the score-bearing detail when a grader exposes one.

    Output-path probes compare this as well as the headline score. Diagnostic fields
    outside these conventional keys may legitimately include paths or timestamps and
    are not part of the scoring contract.
    """
    if not isinstance(data, dict):
        return None
    for key in ("checks", "subscores", "components", "per_key", "breakdown"):
        if key in data:
            return data[key]
    return None


def _run_grader_probe(ctx: Context, tag: str, task: TaskBundle, grader: str, *,
                      output_dir: str, setup: str = ":",
                      extra_mounts: list[str] | None = None) -> tuple[int, object | None]:
    """Run one bespoke grader directly with the current two-flag contract."""
    tests_c = ctx.manifest.mount_paths.get("tests", "/tests")
    mounts = [f"{(task.dir / 'tests').resolve()}:{tests_c}:ro"]
    data = task.dir / "environment" / "data"
    if data.is_dir():
        data_c = ctx.manifest.mount_paths.get("data", "/home/agent/data")
        mounts.append(f"{data.resolve()}:{data_c}:ro")
    mounts.extend(extra_mounts or [])
    result_file = "/tmp/qceval-grader.json"
    cmd = (f"set -e; rm -rf {output_dir}; mkdir -p {output_dir}; {setup}; "
           f"set +e; python3 {tests_c}/{grader} --output {output_dir} "
           f"--result-file {result_file} >/tmp/grader.log 2>&1; ec=$?; "
           f"printf '%s' '{_GRADER_SENTINEL}'; cat {result_file} 2>/dev/null; exit $ec")
    res = ctx.docker.run(tag, cmd, mounts=mounts)
    out = res.stdout or ""
    payload = out.split(_GRADER_SENTINEL, 1)[1] if _GRADER_SENTINEL in out else ""
    try:
        parsed: object | None = json.loads(payload)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    return res.exit_code, parsed


def _mutate_numeric_json(value: object) -> tuple[object, int]:
    """Materially change every numeric/bool leaf while preserving its JSON type."""
    if isinstance(value, bool):
        return not value, 1
    if isinstance(value, int):
        return value * 10 + (1 if value >= 0 else -1), 1
    if isinstance(value, float):
        return value * 10.0 + (1.0 if value >= 0 else -1.0), 1
    if isinstance(value, list):
        out, count = [], 0
        for item in value:
            changed, n = _mutate_numeric_json(item)
            out.append(changed)
            count += n
        return out, count
    if isinstance(value, dict):
        out, count = {}, 0
        for key, item in value.items():
            changed, n = _mutate_numeric_json(item)
            out[key] = changed
            count += n
        return out, count
    return value, 0


@layer(phase="docker", blocking=True)
def grader_robustness(ctx: Context) -> LayerResult:
    """check_programmatic.py must handle degenerate input without crashing, behave
    identically at different output paths, and react to materially wrong golden values.
    Runs in the built image; never runs llm_judge.py, so no API keys are needed.
    This applies to every task type, including Literature Synthesis."""
    t = ctx.task
    graders = [g for g in ("check_programmatic.py",)
               if t.exists(f"tests/{g}")]
    if not graders:
        return check(
            "programmatic_grader_present", False, critical=True,
            detail=(f"task_type={t.task_type or 'unknown'} has no "
                    "tests/check_programmatic.py"),
            fix="every task type must ship tests/check_programmatic.py")
    tag = _image(ctx, t)
    if tag is None:
        return skip("image did not build")
    items: list[CheckResult] = []
    golden_results: dict[str, object] = {}
    for g in graders:
        name = f"{g.removesuffix('.py')}_handles_empty_output"
        exit_code, data = _run_grader_probe(
            ctx, tag, t, g, output_dir="/tmp/qceval-empty")
        fix = ("grader must score 0 without crashing on empty output; a crash is "
               "indistinguishable from a legitimate 0.0 under test.sh's fallback")
        if exit_code != 0:
            items.append(CheckResult(
                name, False, severity="critical",
                detail=f"tests/{g} exited {exit_code} on an empty results dir",
                fix=fix))
            continue
        if data is None:
            items.append(CheckResult(
                name, False, severity="critical",
                detail=f"tests/{g} wrote no parseable JSON result file on an empty results dir",
                fix=fix))
            continue
        score = _grader_score(data)
        ok = score is not None and 0.0 <= score <= 0.05
        items.append(CheckResult(
            name, ok, severity="critical",
            detail=f"tests/{g} on an empty results dir: exit 0, score={score!r} "
                   "(need a numeric score <= 0.05)",
            fix="" if ok else fix))

    # Malformed answer.json is a distinct failure mode from a missing file: parser
    # exceptions must become zero correctness credit, not a harness crash.
    if "check_programmatic.py" in graders:
        exit_code, data = _run_grader_probe(
            ctx, tag, t, "check_programmatic.py", output_dir="/tmp/qceval-malformed",
            setup="printf '%s' '{not valid json' > /tmp/qceval-malformed/answer.json")
        score = _grader_score(data)
        ok = exit_code == 0 and score is not None and 0.0 <= score <= 0.05
        items.append(CheckResult(
            "check_programmatic_handles_malformed_answer", ok, severity="critical",
            detail=f"malformed answer.json: exit={exit_code}, score={score!r} "
                   "(need exit 0 and numeric score <= 0.05)",
            fix="catch answer.json parse/type errors and write a zero-score result "
                "instead of crashing"))

    # The same bytes at two output paths must produce the same score and score-bearing
    # breakdown. This catches path/host fingerprinting without prescribing grader internals.
    solution = t.dir / "solution"
    if solution.is_dir():
        source_mount = f"{solution.resolve()}:/tmp/qceval-golden-src:ro"
        for g in graders:
            runs: list[tuple[int, object | None]] = []
            for suffix in ("alpha", "omega"):
                out_dir = f"/tmp/qceval-golden-{suffix}"
                runs.append(_run_grader_probe(
                    ctx, tag, t, g, output_dir=out_dir,
                    setup=f"cp -R /tmp/qceval-golden-src/. {out_dir}/",
                    extra_mounts=[source_mount]))
            (ec_a, a), (ec_b, b) = runs
            score_a, score_b = _grader_score(a), _grader_score(b)
            same = (ec_a == ec_b == 0 and score_a is not None and score_a == score_b
                    and _grader_breakdown(a) == _grader_breakdown(b))
            items.append(CheckResult(
                f"{g.removesuffix('.py')}_output_path_invariant", same,
                severity="critical",
                detail=f"same golden at two output paths: exits={ec_a}/{ec_b}, "
                       f"scores={score_a!r}/{score_b!r}, "
                       f"breakdown_equal={_grader_breakdown(a) == _grader_breakdown(b)}",
                fix="remove output-path, cwd, host, environment, or golden-marker branches; "
                    "grading must be a function of declared artifacts and input data only"))
            # The emitted score must be normalized to [0, 1]: it is multiplied straight into
            # the task type's programmatic share, so a raw count or an
            # undivided sum inflates every eval. Runs here in the docker phase, so it holds
            # even when oracle_bidirectional skips for want of an API key. The golden scores
            # ~1.0, so an unnormalized checker shows up as > 1 on this very run.
            norm_ok = score_a is not None and 0.0 <= score_a <= 1.0
            items.append(CheckResult(
                f"{g.removesuffix('.py')}_score_normalized", norm_ok, severity="critical",
                detail=f"tests/{g} on the golden emitted score={score_a!r} "
                       + ("within [0, 1]" if norm_ok else "OUTSIDE [0, 1]"),
                fix="" if norm_ok else
                    "return a score in [0, 1] — passed/total or a weighted pass fraction, "
                    "never a raw count or an undivided sum"))
            full_credit = ec_a == ec_b == 0 and score_a == score_b == 1.0
            items.append(CheckResult(
                f"{g.removesuffix('.py')}_golden_full_credit", full_credit,
                severity="critical",
                detail=(f"same golden at two output paths: exits={ec_a}/{ec_b}, "
                        f"scores={score_a!r}/{score_b!r} (both must equal 1.0)"),
                fix="" if full_credit else
                    "the reference solution must satisfy every valid deterministic check "
                    "and earn exactly 1.0 at every output path"))
            if a is not None:
                golden_results[g] = a

        # Mutate numeric/bool answer leaves by orders of magnitude, preserving JSON types.
        # Any required answer value is owned by check_programmatic.py, so at least one
        # score-bearing component must react when such leaves exist.
        answer_path = solution / "answer.json"
        if "check_programmatic.py" in graders and answer_path.is_file():
            try:
                original = json.loads(answer_path.read_text(encoding="utf-8"))
                mutated, changed = _mutate_numeric_json(original)
            except (OSError, json.JSONDecodeError, ValueError):
                changed = 0
                mutated = None
            if changed:
                with tempfile.TemporaryDirectory() as tmp:
                    staged = Path(tmp) / "mutated"
                    shutil.copytree(solution, staged)
                    (staged / "answer.json").write_text(
                        json.dumps(mutated, indent=2) + "\n", encoding="utf-8")
                    exit_code, data = _run_grader_probe(
                        ctx, tag, t, "check_programmatic.py",
                        output_dir="/tmp/qceval-mutated",
                        setup="cp -R /tmp/qceval-mutated-src/. /tmp/qceval-mutated/",
                        extra_mounts=[f"{staged.resolve()}:/tmp/qceval-mutated-src:ro"])
                golden_score = _grader_score(golden_results.get("check_programmatic.py"))
                mutated_score = _grader_score(data)
                ok = (exit_code == 0 and golden_score is not None and mutated_score is not None
                      and 0.0 <= mutated_score <= 1.0
                      and mutated_score <= golden_score - 0.01)
                items.append(CheckResult(
                    "check_programmatic_rejects_mutated_golden_values", ok,
                    severity="critical",
                    detail=f"mutated {changed} numeric/bool answer leaves: "
                           f"golden_score={golden_score!r}, mutated_score={mutated_score!r}, "
                           f"exit={exit_code} (need a score drop of at least 0.01)",
                    fix="every required answer.json value needs a real programmatic check; "
                        "remove vacuous presence-only checks and detached score paths"))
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
