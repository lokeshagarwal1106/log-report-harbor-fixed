"""Detect-only: regex-extract artifacts (paths, identifiers, constants, values) from each item and check they appear in the agent-visible haystack (instruction + data + environment + verifier files). Writes audit JSON; no drops."""
from __future__ import annotations

import re
from pathlib import Path

from ..models import RubricItem, StageResult

# Artifact extraction regexes
# Each entry is (compiled_regex, kind, take_group). When take_group=0 the
# full match is the artifact; otherwise the indicated capture group.
_ARTIFACT_REGEXES = [
    # Absolute paths with extension
    (re.compile(r"/[a-zA-Z0-9_.\-/]+\.[a-zA-Z]{1,8}\b"), "path", 0),
    # System dirs without extension
    (re.compile(r"/(?:etc|opt|usr|var|srv|run|boot|sys|home|tmp|app)/[a-zA-Z0-9_.\-/]+"),
     "path", 0),
    # Relative-looking paths (foo/bar.py, src/main.c)
    (re.compile(r"\b[a-zA-Z0-9_\-]+/[a-zA-Z0-9_.\-/]+\.[a-zA-Z]{1,8}\b"), "rel_path", 0),
    # URLs
    (re.compile(r"https?://[^\s,)'\"]+"), "url", 0),
    # ALL_CAPS identifiers (env vars / constants)
    (re.compile(r"\b[A-Z][A-Z0-9_]{3,}\b"), "const", 0),
    # Backtick-quoted identifiers (typical for code refs in markdown)
    (re.compile(r"`([^`\n]{2,})`"), "backtick", 1),
    # Single-quoted identifier-like strings (>= 3 chars, no spaces)
    (re.compile(r"'([A-Za-z0-9_.\-/]{3,})'"), "squoted", 1),
    # Double-quoted identifier-like strings
    (re.compile(r'"([A-Za-z0-9_.\-/]{3,})"'), "dquoted", 1),
    # Function calls (lowercased, with parens)
    (re.compile(r"\b([a-z_][a-z0-9_]{2,})\("), "fn_call", 1),
    # Specific decimal numbers that aren't a single digit
    # (catches things like 0.847, 1.96, 0.05/3 → 0.05 and 3)
    (re.compile(r"(?<!\w)(\d+\.\d+|\d{2,})(?!\w)"), "number", 1),
]

# Tokens we ignore as too generic to count as "specific artifacts".
_STOPWORDS = {
    # logic / format keywords
    "true", "false", "null", "none", "json", "yaml", "csv", "html", "xml",
    "http", "https", "post", "get", "put", "delete", "head",
    # rubric / framework boilerplate
    "rubric", "criterion", "check", "task", "model", "agent", "trajectory",
    "step", "steps", "pass", "fail", "result", "report",
    # file / dir generic
    "file", "files", "dir", "directory", "path", "data", "config",
    # generic English we sometimes extract
    "the", "and", "for", "with", "from", "this", "that", "must", "should",
    # python / common code symbols
    "true", "false", "self", "init", "main", "args", "kwargs",
}

# Numeric "stop list" — small integers and percentages that aren't task-specific.
_GENERIC_NUMBERS = {
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "100", "1000",
}

def _normalize(tok: str) -> str:
    return tok.strip().rstrip(".,;:)\"'").strip()

def _is_generic(tok: str, kind: str) -> bool:
    low = tok.lower()
    if low in _STOPWORDS:
        return True
    if kind == "number" and tok in _GENERIC_NUMBERS:
        return True
    if len(tok) < 3:
        return True
    return False

def _extract_artifacts(item: RubricItem) -> list[tuple[str, str]]:
    """Pull (artifact_text, kind) tuples from criterion + description.

    Duplicates within the same item are collapsed.
    """
    text = f"{item.criterion}\n{item.description}"
    seen: set[tuple[str, str]] = set()
    for rx, kind, take_group in _ARTIFACT_REGEXES:
        for m in rx.finditer(text):
            tok = m.group(take_group) if take_group else m.group(0)
            tok = _normalize(tok)
            if not tok or _is_generic(tok, kind):
                continue
            seen.add((tok, kind))
    return sorted(seen)

def _read_file_safe(p: Path, *, max_bytes: int = 200_000) -> str:
    try:
        data = p.read_bytes()
    except Exception:
        return ""
    if len(data) > max_bytes:
        data = data[:max_bytes]
    try:
        return data.decode("utf-8", errors="replace")
    except Exception:
        return ""

# Per-PDF cap. 500KB of extracted text covers a 100-150 page paper at
# typical density; longer PDFs get truncated. Adjust if a task has a
# multi-volume reference and tail content matters.
_PDF_MAX_CHARS = 500_000

def _read_pdf_safe(p: Path) -> str:
    """Extract text from a PDF using pymupdf (fitz). Returns empty string
    if pymupdf isn't installed or extraction fails. Caps output at
    _PDF_MAX_CHARS — the haystack only needs enough text for substring
    matching, not the full document fidelity."""
    try:
        import fitz  # pymupdf
    except ImportError:
        return ""
    try:
        doc = fitz.open(p)
    except Exception:
        return ""
    parts: list[str] = []
    total = 0
    for page in doc:
        try:
            t = page.get_text()
        except Exception:
            continue
        parts.append(t)
        total += len(t)
        if total >= _PDF_MAX_CHARS:
            break
    try:
        doc.close()
    except Exception:
        pass
    text = "\n".join(parts)
    if len(text) > _PDF_MAX_CHARS:
        text = text[:_PDF_MAX_CHARS]
    return text

def _build_haystack(task_dir: Path, expert_rubric_path: Path | None) -> tuple[str, list[str]]:
    """Concatenate everything the agent will see at runtime plus the expert
    rubric (so artifacts traceable back to the rubric source aren't flagged).
    Returns (text, list_of_sources).
    """
    parts: list[str] = []
    sources: list[str] = []

    # instruction.md
    instr = task_dir / "instruction.md"
    if instr.is_file():
        parts.append(_read_file_safe(instr))
        sources.append("instruction.md")

    # data/ recursive. Text files: read directly. PDFs: extract text via
    # pymupdf (these are source papers / references the agent will read).
    # Other binaries: name-only so artifacts can match the filename itself.
    data_dir = task_dir / "data"
    if data_dir.is_dir():
        for f in sorted(data_dir.rglob("*")):
            if not f.is_file():
                continue
            suffix = f.suffix.lower()
            rel = f.relative_to(data_dir)
            if suffix == ".pdf":
                txt = _read_pdf_safe(f)
                parts.append(txt or str(f.name))
                if txt:
                    sources.append(f"data/{rel} (PDF text, {len(txt)} chars)")
                else:
                    sources.append(f"data/{rel} (PDF, text extract failed)")
                continue
            if suffix in (".png", ".jpg", ".jpeg", ".npy", ".npz",
                          ".pkl", ".h5", ".hdf5", ".db", ".sqlite", ".zip",
                          ".tar", ".gz", ".bz2"):
                sources.append(f"data/{rel} (binary, name-only)")
                parts.append(str(f.name))
                continue
            parts.append(_read_file_safe(f))
            sources.append(f"data/{rel}")

    # environment/ files
    env_dir = task_dir / "environment"
    if env_dir.is_dir():
        for f in sorted(env_dir.iterdir()):
            if not f.is_file():
                continue
            parts.append(_read_file_safe(f))
            sources.append(f"environment/{f.name}")

    # tests/ — verifier + judges + rubric input
    tests_dir = task_dir / "tests"
    if tests_dir.is_dir():
        for name in ("check_programmatic.py", "check_structural.py",
                     "llm_judge.py", "test.sh"):
            f = tests_dir / name
            if f.is_file():
                parts.append(_read_file_safe(f))
                sources.append(f"tests/{name}")

    # Expert rubric: the source of all our criteria. Artifacts that
    # round-trip back to the expert rubric are NOT "hidden" — they came
    # from a human author. So we include it in the haystack.
    if expert_rubric_path is not None and expert_rubric_path.is_file():
        parts.append(_read_file_safe(expert_rubric_path))
        sources.append("tests/rubric.json (expert input)")

    return "\n\n".join(parts), sources

def _build_haystack_index(haystack: str) -> str:
    """Lowercase for case-insensitive containment checks. We don't need a
    tokenizer because all our artifact extractions are token-ish already."""
    return haystack.lower()

def _is_grounded(artifact: str, haystack_lower: str) -> bool:
    return artifact.lower() in haystack_lower

def run(items: list[RubricItem], task_dir: Path
        ) -> StageResult:
    """Detect-only artifact grounding check.

    Returns (items_unchanged, stats, audit). The audit dict is serialized
    to artifact_grounding_audit.json by the caller.
    """
    stats: dict = {
        "input": len(items), "output": len(items),
        "haystack_sources": 0,
        "haystack_chars": 0,
        "items_with_artifacts": 0,
        "items_no_artifacts": 0,
        "items_all_grounded": 0,
        "items_some_ungrounded": 0,
        "items_all_ungrounded": 0,
        "total_artifacts": 0,
        "grounded_artifacts": 0,
        "ungrounded_artifacts": 0,
    }
    audit: dict = {"items": []}

    expert_rubric = task_dir / "tests" / "rubric.json"
    haystack, sources = _build_haystack(task_dir, expert_rubric)
    haystack_lower = _build_haystack_index(haystack)
    stats["haystack_sources"] = len(sources)
    stats["haystack_chars"] = len(haystack)
    audit["haystack_sources"] = sources

    for it in items:
        artifacts = _extract_artifacts(it)
        if not artifacts:
            stats["items_no_artifacts"] += 1
            audit["items"].append({
                "id": it.id,
                "title": it.criterion[:160],
                "artifacts_total": 0,
                "grounded": [], "ungrounded": [],
                "grounded_count": 0, "ungrounded_count": 0,
                "all_grounded": True,
            })
            continue

        stats["items_with_artifacts"] += 1
        grounded: list[dict] = []
        ungrounded: list[dict] = []
        for tok, kind in artifacts:
            if _is_grounded(tok, haystack_lower):
                grounded.append({"text": tok, "kind": kind})
            else:
                ungrounded.append({"text": tok, "kind": kind})

        stats["total_artifacts"] += len(artifacts)
        stats["grounded_artifacts"] += len(grounded)
        stats["ungrounded_artifacts"] += len(ungrounded)

        all_grounded = len(ungrounded) == 0
        all_ungrounded = len(grounded) == 0
        if all_grounded:
            stats["items_all_grounded"] += 1
        elif all_ungrounded:
            stats["items_all_ungrounded"] += 1
        else:
            stats["items_some_ungrounded"] += 1

        audit["items"].append({
            "id": it.id,
            "title": it.criterion[:160],
            "artifacts_total": len(artifacts),
            "grounded": grounded,
            "ungrounded": ungrounded,
            "grounded_count": len(grounded),
            "ungrounded_count": len(ungrounded),
            "all_grounded": all_grounded,
            "all_ungrounded": all_ungrounded,
        })

        # Tag the item's transformations only when there's a concern.
        if ungrounded:
            tag = (f"artifact_grounding:ungrounded={len(ungrounded)}/{len(artifacts)} "
                   f"({','.join(a['text'][:30] for a in ungrounded[:5])})")
            it.transformations.append(tag)

    return StageResult(items=items, stats=stats, audit=audit)
