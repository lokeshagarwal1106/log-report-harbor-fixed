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
    # The runner's absolute checkout prefix is not archived. Measure the path that
    # actually ships: repository-relative when a checkout root is available, otherwise
    # task-relative for standalone task directories.
    task_dir = t.dir.absolute()
    root = next(
        (
            p for p in (task_dir, *task_dir.parents)
            if (p / ".git").exists()
            or ((p / ".github").is_dir() and (p / ".agents").exists())
        ),
        task_dir,
    )
    # Deliberately do not reuse TaskBundle.iter_files(): that walker prunes authored
    # dist/build/vendor trees for expensive content scans, but their archive paths
    # still count here. Only root eval/ is generated baseline state; nested eval/
    # directories may be authored inputs and remain visible. Include file, directory,
    # and broken symlinks because archive names count even when their targets do not.
    archive_entries = [
        p for p in sorted(task_dir.rglob("*"))
        if p.relative_to(task_dir).parts[:1] != ("eval",)
        and ".git" not in p.relative_to(task_dir).parts
        and (p.is_file() or p.is_symlink())
    ]
    relative_paths = [p.absolute().relative_to(root) for p in archive_entries]
    too_long = [str(p) for p in relative_paths if len(str(p)) > 240]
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
def environment_static(ctx: Context) -> LayerResult:
    """No COPY into a harness-managed bind-mount.

    Dockerfile presence and COPY-source resolution live in validate_task.py
    (ALWAYS_REQUIRED + check_dockerfile, both directions), which skill_validator
    re-runs in CI; they are not duplicated here.
    """
    t = ctx.task
    df = t.dockerfile
    if df is None:
        return skip("no Dockerfile (validate_task.py fails the task for that)")
    items: list[CheckResult] = []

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
# not evidence of the publication date anyway. Source suitability and recency are
# reviewer-owned decisions, not Auto QC gates.
