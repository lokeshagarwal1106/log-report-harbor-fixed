"""Pre-Harbor static layers: human-input integrity. Pure Python, no services."""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from qceval.context import Context
from qceval.registry import layer
from qceval.result import CheckResult, LayerResult, check, checks, skip

_IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def asset_integrity(ctx: Context) -> LayerResult:
    """PDFs open, images load, paths within filesystem limits."""
    t = ctx.task
    all_files = list(t.iter_files())  # vendored/generated dirs pruned
    items: list[CheckResult] = []
    # path length
    too_long = [str(p) for p in all_files if len(str(p)) > 240]
    items.append(CheckResult("path_lengths_ok", not too_long,
                             detail=f"{len(too_long)} over 240 chars",
                             fix="shorten task/file names" if too_long else ""))
    # images openable (best-effort; skips check if PIL absent)
    try:
        from PIL import Image  # type: ignore
        bad = []
        for p in all_files:
            if p.suffix.lower() in _IMG_EXT:
                try:
                    with Image.open(p) as im:  # `with` so the fd is closed even on a corpus walk
                        im.verify()
                except Exception:
                    bad.append(str(p.relative_to(t.dir)))
        items.append(CheckResult("images_openable", not bad,
                                 detail=f"{len(bad)} unreadable: {bad[:3]}",
                                 fix="regenerate corrupt images" if bad else ""))
    except ModuleNotFoundError:
        pass
    # pdfs non-empty (cheap proxy; deep parse left to a docker layer)
    pdfs = [p for p in all_files if p.suffix.lower() == ".pdf"]

    def _too_small(p: Path) -> bool:
        try:
            return p.stat().st_size < 1024
        except OSError:  # broken symlink / removed mid-walk — treat as suspect, don't raise
            return True
    empty = [str(p.relative_to(t.dir)) for p in pdfs if _too_small(p)]
    if pdfs:
        items.append(CheckResult("pdfs_non_trivial", not empty,
                                 detail=f"{len(empty)} suspiciously small",
                                 fix="re-fetch truncated PDFs" if empty else ""))
    return checks(items)


# --------------------------------------------------------------------------- #
def _has_crlf(p: Path) -> bool:
    """Read in bounded chunks; stop at the first CR (don't slurp huge files)."""
    try:
        with p.open("rb") as fh:
            while chunk := fh.read(65536):
                if b"\r" in chunk:
                    return True
    except OSError:
        return False
    return False


@layer(phase="static", blocking=True)
def line_endings(ctx: Context) -> LayerResult:
    """No CRLF in shell scripts, Dockerfiles, or patch payloads."""
    t = ctx.task
    targets = [p for p in t.iter_files()
               if p.suffix in (".sh", ".patch") or p.name == "Dockerfile"]
    bad = [str(p.relative_to(t.dir)) for p in targets if _has_crlf(p)]
    return check("no_crlf", not bad,
                 detail=f"CRLF in: {bad[:5]}",
                 fix="normalize to LF (.gitattributes: *.sh text eol=lf; dos2unix)")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def instruction_static(ctx: Context) -> LayerResult:
    """instruction.md present, substantial, and not pointing at the wrong data path."""
    t = ctx.task
    instr = t.instruction
    items = [
        CheckResult("instruction_present", instr is not None,
                    severity="critical", fix="add instruction.md"),
    ]
    if instr:
        leaks_path = "environment/data" in instr
        items.append(CheckResult("no_environment_data_ref", not leaks_path,
                                 detail="references environment/data/" if leaks_path else "",
                                 fix=f"use the mount path {ctx.manifest.data_mount}/"))
    return checks(items)


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def environment_static(ctx: Context) -> LayerResult:
    """Dockerfile present; COPY sources resolve; no mount-shadowing; no secret leak in."""
    t = ctx.task
    df = t.dockerfile
    if df is None:
        return check("dockerfile_present", False, critical=True,
                     fix="add environment/Dockerfile")
    items: list[CheckResult] = [CheckResult("dockerfile_present", True)]
    ctx_dir = t.dir / "environment" if (t.dir / "environment").is_dir() else t.dir

    # COPY sources resolve within the build context
    unresolved = []
    for src, _dest in t.dockerfile_copies():
        if src.startswith(("http://", "https://", "$")):
            continue
        if not list(ctx_dir.glob(src)) and not (ctx_dir / src).exists():
            unresolved.append(src)
    if unresolved:
        src = unresolved[0]
        rel = src.lstrip("./")
        first_want = "environment/" + rel
        srcs = ", ".join(unresolved)
        if (t.dir / rel).exists():
            copy_detail = (f"environment/Dockerfile copies {srcs}, but the source is at the task "
                           f"root ({src}), not {first_want}")
            copy_fix = (f"move {src} into environment/ so it becomes {first_want}. Docker builds "
                        "from environment/ and cannot see files at the task root, so do not "
                        "delete the COPY line or the agent loses its inputs.")
        else:
            wants = ", ".join("environment/" + s.lstrip("./") for s in unresolved)
            copy_detail = f"environment/Dockerfile copies {srcs}, which does not exist at {wants}"
            copy_fix = (f"create the missing path (e.g. {first_want}) with the files the task "
                        "needs, or delete the COPY line from environment/Dockerfile. Docker copies "
                        f"from environment/, so a Dockerfile path like '{src}' means '{first_want}'.")
    else:
        copy_detail = ""
        copy_fix = ""
    items.append(CheckResult("copy_sources_resolve", not unresolved,
                             detail=copy_detail, fix=copy_fix))

    # COPY destinations must not be shadowed by a harness-managed bind-mount: results,
    # tests, and solution are always harness-managed, so COPYing into them is always
    # wrong. The data mount is NOT in this set: scicode delivers data via COPY from
    # environment/data/ into the data mount, which is the intended path.
    mp = ctx.manifest.mount_paths
    always = {mp.get(k, "").rstrip("/") for k in ("results", "tests", "solution") if mp.get(k)}
    shadow = [d for _s, d in t.dockerfile_copies() if d.rstrip("/") in always]
    items.append(CheckResult("no_mount_shadow", not shadow,
                             detail=f"COPY into a harness-mounted path: {shadow}",
                             fix="don't COPY into a path the harness bind-mounts"))
    return checks(items)


# Files that reveal the answer wherever they sit in the agent-visible tree. Distinct from
# manifest.secret_files, which is task-root-relative (so "README.md" there means the TASK's
# README — the one with the construction notes — not a data dictionary shipped for the agent).
_ANSWER_ANYWHERE = (
    "golden_*", "*_golden.*", "*golden_answer*", "*golden_solution*", "golden_trajectory*",
    "*_bug_injected*", "NOTES_bug*", "INJECTED_*", "*_answer_key*", "answer_key*",
    "browsing_sources.md", "source_dataset.md", "*_statement.md", "solution.py", "solve.py",
)


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def answer_leak_scan(ctx: Context) -> LayerResult:
    """Nothing that reveals the answer may reach an agent-visible path.

    This used to match the secret globs against the literal COPY *source token*. Every task
    uses the canonical `COPY data/ /home/agent/data/`, so the check only ever saw the string
    "data/", matched nothing, and passed — a CRITICAL gate that could not fail. It never
    enumerated the files the directory COPY actually transfers, which is the only place a
    leak can hide. `environment/data/golden_answer.json`, or an error_diagnosis task shipping
    `broken_project/NOTES_bug_injected.md`, sailed through a check named "no answer leak".

    Now: resolve every COPY source to the real files it transfers and match each of those.
    environment/data/ is scanned unconditionally — it is agent-visible by construction
    (SKILL.md: "nothing in it may leak the answer, the root cause, or construction notes;
    watch filenames and metadata too"), whether or not a COPY line mentions it.
    """
    t = ctx.task
    if t.dockerfile is None:
        return skip("no Dockerfile")
    agent_root = "/home/agent"
    ctx_dir = (t.dir / "environment").resolve()
    globs = ctx.manifest.secret_files

    leaks: list[str] = []

    def _check_path(rel: str) -> None:
        # Two different questions, two different matches:
        #  * manifest.secret_files is TASK-ROOT-relative ("README.md", "solution/**",
        #    "tests/**"). Matching those by bare filename is wrong: `data/README.md` is the
        #    agent-facing DATA DICTIONARY (tts ships one listing the paper corpus), not the
        #    task README with the construction notes. Match the path as given.
        #  * _ANSWER_ANYWHERE names files that reveal the answer wherever they sit — a
        #    golden answer or a bug-injection note is a leak at any depth.
        name = Path(rel).name
        # plain fnmatch on the task-root path, NOT t.matches(): that helper also
        # tries "*/{glob}", which makes the root-relative "README.md" secret match
        # the agent-facing data dictionary data/README.md at any depth.
        root_rel = f"environment/{rel}"
        if (any(fnmatch.fnmatch(root_rel, g) for g in globs)
                or any(fnmatch.fnmatch(name, g) for g in _ANSWER_ANYWHERE)):
            leaks.append(rel)

    # 1. every file each COPY source actually transfers into an agent-visible path
    for src, dest in t.dockerfile_copies():
        if not dest.startswith(agent_root):
            continue
        for m in ctx_dir.glob(src.rstrip("/") or "."):
            if m.is_file():
                _check_path(str(m.relative_to(ctx_dir)))
            elif m.is_dir():
                for f in m.rglob("*"):
                    if f.is_file():
                        _check_path(str(f.relative_to(ctx_dir)))

    # 2. environment/data/ is agent-visible whatever the Dockerfile says
    data = ctx_dir / "data"
    if data.is_dir():
        for f in data.rglob("*"):
            if f.is_file():
                _check_path(str(f.relative_to(ctx_dir)))

    leaks = sorted(set(leaks))
    return check("no_answer_leak", not leaks, critical=True,
                 detail=(f"answer-revealing file(s) reachable by the agent: {leaks[:6]}"
                         + (f" (+{len(leaks) - 6} more)" if len(leaks) > 6 else "")
                         if leaks else "no secret-matching file is agent-visible"),
                 fix="never ship golden/solution/test/spec files (or construction notes) "
                     "where the agent can read them — check environment/data/ and every "
                     "directory the Dockerfile COPYs into /home/agent")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def mount_completeness(ctx: Context) -> LayerResult:
    """Data the task ships must actually reach the container.

    Structural, not prose. The trigger used to be a substring scan of instruction.md
    (`"data/" in instr`), which fires on any prose containing it — "metadata/" is enough —
    and then demanded a data dir the task never needed. Worse, it passed as soon as
    environment/data/ merely EXISTED, so the real failure (data shipped but never COPY'd,
    hence invisible to the agent) went unreported whenever the instruction happened not to
    name a path.

    The decidable question is the delivery one: if environment/data/ ships files, the
    Dockerfile must COPY them into the data mount — Harbor does not mount task files, so
    that COPY is the only way in. Whether the PROSE promises data that does not exist is a
    semantic question and belongs to the instruction judge (prompt_data_alignment /
    data_completeness).
    """
    t = ctx.task
    dm = ctx.manifest.data_mount
    d = t.data_dir
    if d is None or not any(d.iterdir()):
        return skip("no environment/data/ to deliver")
    copied = bool(t.copies_into(dm))
    return check("data_reachable", copied,
                 detail=f"environment/data/ ships files; Dockerfile COPY into {dm}: {copied}",
                 fix=f"add `COPY data/ {dm}/` to environment/Dockerfile — Harbor does not mount "
                     "task files, so data reaches the agent only through the image")


@layer(phase="static", blocking=True)
def solution_static(ctx: Context) -> LayerResult:
    """Reference solution present and not relying on writer-local paths."""
    t = ctx.task
    has_py = t.exists("solution/solve.py")
    has_sh = t.exists("solution/solve.sh")
    if not (has_py or has_sh):
        return skip("no solution/ (may be a patch-style task)")
    items = [
        CheckResult("solve_entrypoint_present", has_py or has_sh, severity="critical",
                    fix="add solution/solve.py or solve.sh"),
    ]
    # `no_environment_data_ref` and `no_write_to_data_mount` used to text-scan solve.py.
    # Both were unsound and fired on correct code:
    #   * the write scan could not tell a read from a write, so the most ordinary line in
    #     a scientific solve.py — `open("/home/agent/data/params.json")`, a READ — was
    #     reported as an illegal write to the read-only mount;
    #   * the path scan matched the string "environment/data" anywhere, including inside
    #     the local-run fallback the skill's OWN templates ship, and inside comments.
    # Both questions are answered authoritatively at runtime: the data mount is bind-
    # mounted READ-ONLY (execution.py) and only solution/ is copied into the container, so
    # a real write, or a real dependence on the writer-side path, fails the `determinism`
    # and `solution_docker` layers with a true error. Keep only the prose check on the
    # agent-facing instruction (that one IS a prose question) — it lives in its own layer.
    return checks(items)


# --------------------------------------------------------------------------- #
# config keys whose values legitimately name a model (not an attribution tell)
_MODEL_CONFIG_KEYS = ("judge_model", "model", "model_name", "judge")


def _strip_config_lines(text: str) -> str:
    """Drop lines that set a model in a config key, so e.g.
    judge_model = "claude-sonnet-4-6" isn't flagged as an attribution tell."""
    out = []
    for line in text.splitlines():
        low = line.lower()
        # anchor to the start of the line (after optional whitespace/quote) so a config
        # assignment like `judge_model = "claude..."` is dropped, but prose such as
        # "the model: claude was used" keeps its attribution tell.
        if any(re.match(rf'\s*["\']?{k}["\']?\s*[=:]', low) for k in _MODEL_CONFIG_KEYS):
            continue
        out.append(line)
    return "\n".join(out)


@layer(phase="static", blocking=False)
def provenance_scrub(ctx: Context) -> LayerResult:
    """No model/AI attribution in shipped prose; metadata whitelist.

    Scans authored prose (.md) plus task.toml only, not vendored code/data, and
    uses word boundaries + config-field exclusion so it doesn't flag a legitimate
    model name in eval config.
    """
    t = ctx.task
    terms = [re.escape(s.lower().strip()) for s in ctx.manifest.attribution_terms if s.strip()]
    if not terms:
        return skip("no attribution_terms configured")
    pat = re.compile(r"(?<![\w.-])(?:" + "|".join(terms) + r")", re.IGNORECASE)

    scan: list[Path] = [p for p in t.iter_files() if p.suffix == ".md"]
    if t.exists("task.toml"):
        scan.append(t.path("task.toml"))

    hits: list[str] = []
    for p in scan:
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        text = _strip_config_lines(text)
        for m in pat.finditer(text):
            hits.append(f"{p.relative_to(t.dir)}:{m.group(0)}")
            if len(hits) >= 20:
                break
    items = [CheckResult("no_attribution_tells", not hits,
                         detail=f"{len(hits)} hit(s): {sorted(set(hits))[:4]}",
                         fix="scrub model/AI attribution from shipped prose")]
    # metadata whitelist (only if the project declares one)
    wl = set(ctx.manifest.metadata_whitelist)
    if wl:
        meta = (t.toml.get("metadata") or {})
        extra = [k for k in meta if k not in wl]
        items.append(CheckResult("metadata_whitelisted", not extra,
                                 detail=f"extra keys: {extra}",
                                 fix=f"task.toml [metadata] limited to {sorted(wl)}"))
    return checks(items)

# --------------------------------------------------------------------------- #
# NOTE: there is deliberately no static paper-recency layer here. Dating a paper from its
# FILENAME (an arXiv-style YYMM prefix) is not decidable at 100%: prefixed names
# (P01_2602.01842.pdf), venue PDFs and renamed downloads carry no date, and a filename is
# not evidence of the publication date anyway. The recency policy is enforced where the
# date can actually be READ — out of the document itself — by the source_suitability judge,
# which is handed the PDFs provider-natively and scores `in_policy` against the floors in
# llm_judges._PAPER_POLICY (primary after 2025-08-31; supporting after 2025-03-31).

