"""Pre-Harbor static layers: human-input integrity. Pure Python, no services."""
from __future__ import annotations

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
        words = len(instr.split())
        items.append(CheckResult("instruction_min_words", words >= 50,
                                 detail=f"{words} words",
                                 fix="expand the instruction (≥50 words)"))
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


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def answer_leak_scan(ctx: Context) -> LayerResult:
    """No secret/answer/spec/test file COPY'd into an agent-visible path."""
    t = ctx.task
    if t.dockerfile is None:
        return skip("no Dockerfile")
    agent_root = "/home/agent"
    copied = t.copies_into(agent_root)
    leaks = [c for c in copied if t.matches(c, ctx.manifest.secret_files)]
    return check("no_answer_leak", not leaks, critical=True,
                 detail=f"leaked into {agent_root}: {leaks}",
                 fix="never COPY golden/solution/test/spec files into the agent image")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True)
def mount_completeness(ctx: Context) -> LayerResult:
    """If the instruction tells the agent to read data, the data must actually be there
    to reach the container (present in environment/data/, or COPY'd into the data mount)."""
    t = ctx.task
    dm = ctx.manifest.data_mount
    instr = t.instruction or ""
    refs_data = dm in instr or "/data" in instr or "data/" in instr
    if not refs_data:
        return skip("instruction does not reference a data path")
    has_data = t.data_dir is not None and any(t.data_dir.iterdir())
    copied = bool(t.copies_into(dm))
    ok = has_data or copied
    return check("data_reachable", ok,
                 detail=f"instruction references {dm}; environment/data/ "
                        f"{'present' if has_data else 'missing/empty'}, "
                        f"dockerfile_copy={copied}",
                 fix="put the agent-visible inputs in environment/data/ or COPY them into the data mount")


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
    body = (t.text("solution/solve.py") or "") + (t.text("solution/solve.sh") or "")
    items.append(CheckResult("no_environment_data_ref", "environment/data" not in body,
                             fix=f"read from {ctx.manifest.data_mount}/, not environment/data/"))
    wt = _write_targets(body)
    writes_data = ctx.manifest.data_mount in wt
    items.append(CheckResult("no_write_to_data_mount",
                             not writes_data,
                             detail="writes under the read-only data mount" if writes_data else "",
                             fix="write outputs to the results dir, not the data mount"))
    return checks(items)


def _write_targets(code: str) -> str:
    # cheap heuristic: capture obvious write targets
    hits = re.findall(r"(?:open|to_csv|savefig|np\.save\w*|write_text|write_bytes)\([^)]*", code)
    return " ".join(hits)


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
# arXiv-style filename: YYMM.NNNNN (2602.10629 = 2026-02). Anchored at the start
# of the filename; prefixed names (P01_2602.01842.pdf) are not confidently datable.
_ARXIV_NAME_RE = re.compile(r"^(\d{2})(\d{2})\.\d{4,5}")

# SKILL.md recency policy: primary anchor published after 2025-08-31; supporting
# papers after 2025-03-31. Encoded as (year, month) floors on the arXiv YYMM date.
_PRIMARY_FLOOR = (2025, 9)     # newest datable paper must be >= 2025-09
_SUPPORTING_FLOOR = (2025, 4)  # every datable paper must be >= 2025-04


@layer(phase="static", blocking=True)
def paper_recency(ctx: Context) -> LayerResult:
    """Deterministic recency gate for paper-sourced tasks, from arXiv-style
    filenames under environment/data. The NEWEST datable paper must postdate
    2025-08-31 (the primary-anchor rule) and ALL datable papers must postdate
    2025-03-31 (the supporting-paper rule). Non-arXiv filenames are noted, not
    failed; with zero datable files recency is statically unverifiable."""
    t = ctx.task
    d = t.data_dir
    pdfs = sorted(p for p in d.rglob("*.pdf")) if d is not None else []
    if not pdfs:
        return skip("no PDFs under environment/data; recency gate not applicable")

    datable: list[tuple[str, int, int]] = []
    undatable: list[str] = []
    for p in pdfs:
        m = _ARXIV_NAME_RE.match(p.name)
        if m and 1 <= int(m.group(2)) <= 12:
            datable.append((p.name, 2000 + int(m.group(1)), int(m.group(2))))
        else:
            undatable.append(p.name)
    notes = ("not arXiv-datable from filename: " + ", ".join(undatable)) if undatable else ""

    if not datable:
        return checks([CheckResult(
            "paper_recency_verifiable", True,
            detail="no arXiv-dated filenames; recency unverifiable statically "
                   "(the source_suitability judge screens it from the papers)")],
            notes=notes)

    items: list[CheckResult] = []
    newest = max(datable, key=lambda x: (x[1], x[2]))
    newest_ok = (newest[1], newest[2]) >= _PRIMARY_FLOOR
    items.append(CheckResult(
        "primary_anchor_recent", newest_ok,
        severity="critical" if not newest_ok else "major",
        detail=f"newest datable paper {newest[0]} = {newest[1]}-{newest[2]:02d} "
               f"(primary anchor must postdate 2025-08-31)",
        fix="" if newest_ok else "re-anchor the task on a paper published after 2025-08-31"))
    stale = [(n, y, m) for n, y, m in datable if (y, m) < _SUPPORTING_FLOOR]
    items.append(CheckResult(
        "supporting_papers_recent", not stale,
        severity="critical" if stale else "major",
        detail=("; ".join(f"{n} = {y}-{m:02d}" for n, y, m in stale)
                + " predate the 2025-03-31 supporting-paper cutoff") if stale
               else f"all {len(datable)} datable paper(s) postdate 2025-03-31",
        fix="" if not stale else "replace papers dated on or before 2025-03 with in-policy sources"))
    return checks(items, notes=notes)


# rubric_structure was removed: rubric.json is generator-owned, so its schema is
# generator-assurance (validated once), not per-task QC.
