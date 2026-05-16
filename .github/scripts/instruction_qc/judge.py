#!/usr/bin/env python3
"""instruction_qc — SciCode task-instruction QC.

Two LLM calls per task: a grader (20 rubrics, ±1 defenses) and a feedback
synthesizer. See README.md for usage / env vars; rubric.md for the rubric
set; feedback.md for the synthesizer prompt.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).parent
PROJECT_ROOT = THIS_DIR.parents[2]  # .github/scripts/instruction_qc -> repo root


def _load_dotenv() -> None:
    """Minimal .env loader. CWD then project root. Does not override env."""
    for candidate in (Path.cwd() / ".env", PROJECT_ROOT / ".env"):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if (len(value) >= 2) and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
        return


_load_dotenv()


# --- Constants ----------------------------------------------------------

MODEL = os.environ.get("QJ_MODEL", "gpt-5.5")
GRADER_EFFORT = os.environ.get("QJ_EFFORT", "high")          # low | medium | high
FEEDBACK_EFFORT = os.environ.get("QJ_FEEDBACK_EFFORT", "high")
LLM_TIMEOUT_SEC = 300.0

RUBRIC_PROMPT_PATH = THIS_DIR / "rubric.md"
FEEDBACK_PROMPT_PATH = THIS_DIR / "feedback.md"
TASKS_ROOT = Path("tasks")

RUBRIC_IDS: tuple[str, ...] = (
    "SC1_prompt_data_alignment",
    "SC2_data_integrity",
    "SC3_data_completeness",
    "SC4_task_type_fit",
    "SC5_scientific_framing",
    "SC6_input_visibility",
    "SC7_execution_feasibility",
    "SC8_deliverable_specifications",
    "SC9_prompt_grader_alignment",
    "SC10_determinism",
    "SC11_has_scientific_work",
    "SC12_no_information_leakage",
    "SC13_internal_consistency",
    "SC14_offline_self_containment",
    "SC15_scientific_novelty",
    "SC16_deliverable_completeness",
    "SC17_source_accessibility",
    "SC19_science_dominates_compliance",
    "SC20_figure_vs_image_consistency",
    "SC21_scope_vs_requirements",
)

# Failure on a critical rubric (score == 1 or <= 5) triggers REJECT.
CRITICAL_RUBRICS: frozenset[str] = frozenset({
    "SC1_prompt_data_alignment", "SC2_data_integrity", "SC3_data_completeness",
    "SC5_scientific_framing", "SC6_input_visibility", "SC7_execution_feasibility",
    "SC8_deliverable_specifications", "SC10_determinism",
    "SC13_internal_consistency", "SC14_offline_self_containment",
    "SC17_source_accessibility",
    "SC20_figure_vs_image_consistency", "SC21_scope_vs_requirements",
})

MAX_GRADER_ATTEMPTS = 3
MAX_FEEDBACK_ATTEMPTS = 3

# Inventory budgets. Defaults assume full-PDF extraction; override via env if
# a task bundles huge PDFs that would otherwise blow context.
#   QJ_PDF_PAGES         max pages per PDF (0 = all)        default 0
#   QJ_PDF_TEXT_CAP      max chars per PDF after extraction default 200 000
#   QJ_TEXT_CAP          max chars per textual file          default 50 000
#   QJ_INVENTORY_CAP     hard cap on the inventory section   default 600 000
PDF_PAGES = int(os.environ.get("QJ_PDF_PAGES", "0"))
PDF_TEXT_CAP_CHARS = int(os.environ.get("QJ_PDF_TEXT_CAP", "200000"))
TEXT_FILE_CAP_CHARS = int(os.environ.get("QJ_TEXT_CAP", "50000"))
TOTAL_INVENTORY_CAP_CHARS = int(os.environ.get("QJ_INVENTORY_CAP", "600000"))

# Vision input.
#   QJ_INSPECT_IMAGES    1/0 enable vision                   default 1
#   QJ_IMAGE_DETAIL      low | high | auto                   default high
#   QJ_IMAGE_MAX_BYTES   skip images larger than this        default 10 MB
#   QJ_IMAGE_MAX_COUNT   cap on total images per task        default 12
QJ_INSPECT_IMAGES = os.environ.get("QJ_INSPECT_IMAGES", "1") not in ("0", "false", "False", "")
QJ_IMAGE_DETAIL = os.environ.get("QJ_IMAGE_DETAIL", "high")
QJ_IMAGE_MAX_BYTES = int(os.environ.get("QJ_IMAGE_MAX_BYTES", str(10 * 1024 * 1024)))
QJ_IMAGE_MAX_COUNT = int(os.environ.get("QJ_IMAGE_MAX_COUNT", "12"))

TEXTUAL_SUFFIXES = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".tsv", ".log", ".rst"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"}

# OpenAI vision accepts these; .bmp and .svg are rejected.
VISION_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MIME_BY_SUFFIX = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp",
}

# data/ = agent inputs; solution/ = golden references (used for SC20 checks).
IMAGE_SCAN_SUBDIRS = ("data", "solution")


# --- OpenAI client ------------------------------------------------------

_VALID_REASONING_EFFORTS = frozenset({"low", "medium", "high"})


def complete(model_id: str, system: str, user: str, *,
             max_tokens: int = 8192, reasoning_effort: str | None = None,
             images: list[dict] | None = None) -> str:
    """One chat completion. Reasoning models reject `temperature` overrides,
    so we don't pass it. `images` (list of {"label", "url"} dicts) flips the
    user message to multimodal; each image is preceded by a text marker
    naming its label so the model can correlate."""
    from openai import OpenAI

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    client = OpenAI(api_key=api_key, timeout=LLM_TIMEOUT_SEC)

    if images:
        user_content: list[dict] = [{"type": "text", "text": user}]
        for img in images:
            user_content.append({
                "type": "text",
                "text": f"\n=== IMAGE: {img['label']} ===",
            })
            user_content.append({
                "type": "image_url",
                "image_url": {"url": img["url"], "detail": QJ_IMAGE_DETAIL},
            })
        user_msg: str | list[dict] = user_content
    else:
        user_msg = user

    kwargs: dict = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ],
        "max_completion_tokens": max_tokens,
    }
    if reasoning_effort is not None:
        if reasoning_effort not in _VALID_REASONING_EFFORTS:
            raise ValueError(f"unknown reasoning_effort {reasoning_effort!r}; "
                             f"choose one of {sorted(_VALID_REASONING_EFFORTS)}")
        kwargs["reasoning_effort"] = reasoning_effort

    resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


# --- Input resolution + data inventory ----------------------------------

def resolve_task(task_arg: str) -> Path:
    """Resolve a task arg (name or path) to an absolute task directory."""
    p = Path(task_arg)
    if p.is_dir():
        return p.resolve()
    candidate = TASKS_ROOT / task_arg
    if candidate.is_dir():
        return candidate.resolve()
    raise SystemExit(f"could not resolve task: {task_arg!r} (tried {p} and {candidate})")


def _safe_decode(path: Path, limit: int) -> str:
    try:
        raw = path.read_bytes()[: limit * 4]
    except Exception as exc:  # noqa: BLE001
        return f"<read error: {exc!r}>"
    text = raw.decode("utf-8", errors="replace")
    return text[:limit]


def _extract_pdf_text(path: Path, pages: int, char_cap: int) -> tuple[str, str, dict]:
    """Returns (text, status, stats) where status ∈ {ok, empty, error:..., pymupdf-not-installed}
    and stats has total_pages / pages_extracted / chars_before_cap / page_errors.
    `pages == 0` means all pages. Per-page extract errors are caught and recorded
    in stats[page_errors] so the grader can use them as SC2 evidence."""
    stats: dict = {"total_pages": 0, "pages_extracted": 0, "chars_before_cap": 0, "page_errors": []}
    try:
        import pymupdf  # type: ignore
    except ImportError:
        return "", "pymupdf-not-installed", stats
    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # noqa: BLE001
        return "", f"error: open failed: {exc!r}", stats
    chunks: list[str] = []
    try:
        total_pages = len(doc)
        stats["total_pages"] = total_pages
        limit = total_pages if pages == 0 else min(pages, total_pages)
        stats["pages_extracted"] = limit
        for i in range(limit):
            try:
                chunks.append(doc.load_page(i).get_text())
            except Exception as exc:  # noqa: BLE001
                chunks.append(f"<page {i + 1} extract error: {exc!r}>")
                stats["page_errors"].append(i + 1)
    finally:
        doc.close()
    full = "\n".join(chunks)
    stats["chars_before_cap"] = len(full)
    text = full[:char_cap]
    if not text.strip():
        return "", "empty", stats
    return text, "ok", stats


def _file_meta(path: Path, base: Path) -> dict:
    rel = path.relative_to(base)
    try:
        size = path.stat().st_size
    except OSError:
        size = -1
    return {"path": str(rel), "size": size, "suffix": path.suffix.lower()}


def _image_to_data_url(path: Path, suffix: str) -> str:
    import base64
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    mime = MIME_BY_SUFFIX[suffix]
    return f"data:{mime};base64,{b64}"


def collect_vision_inputs(task_dir: Path) -> tuple[list[dict], list[dict]]:
    """Returns (images_for_api, meta_records). The first is ready for complete()'s
    `images` arg; the second describes every image considered (sent or skipped,
    with reason) and is JSON-safe for logging."""
    images_for_api: list[dict] = []
    meta_records: list[dict] = []
    candidates: list[Path] = []
    for sub in IMAGE_SCAN_SUBDIRS:
        sub_dir = task_dir / sub
        if sub_dir.is_dir():
            candidates.extend(p for p in sorted(sub_dir.rglob("*"))
                              if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)

    for path in candidates:
        rel = path.relative_to(task_dir)
        suffix = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        rec: dict = {"label": str(rel), "size": size, "suffix": suffix}

        if not QJ_INSPECT_IMAGES:
            rec.update(sent=False, reason="QJ_INSPECT_IMAGES=0")
        elif suffix not in VISION_SUFFIXES:
            rec.update(sent=False, reason=f"format {suffix} not supported by OpenAI vision")
        elif size > QJ_IMAGE_MAX_BYTES:
            rec.update(sent=False, reason=f"size {size} exceeds QJ_IMAGE_MAX_BYTES={QJ_IMAGE_MAX_BYTES}")
        elif len(images_for_api) >= QJ_IMAGE_MAX_COUNT:
            rec.update(sent=False, reason=f"QJ_IMAGE_MAX_COUNT={QJ_IMAGE_MAX_COUNT} already reached")
        else:
            try:
                url = _image_to_data_url(path, suffix)
                images_for_api.append({"label": str(rel), "url": url})
                rec.update(sent=True, detail=QJ_IMAGE_DETAIL)
            except Exception as exc:  # noqa: BLE001
                rec.update(sent=False, reason=f"read error: {exc!r}")
        meta_records.append(rec)
    return images_for_api, meta_records


def _dockerfile_data_mounts(task_dir: Path) -> list[tuple[Path, str]]:
    """Parse environment/Dockerfile for `COPY <src> <dst>` directives whose
    destination lands under /home/agent/data. Returns the list of resolved
    source paths and their runtime labels (relative to /home/agent/), e.g.
    [(Path('environment/broken_project'), 'data/broken_project'),
     (Path('environment/data/mp_curated.json'), 'data/mp_curated.json')].

    Sources already inside the canonical top-level `data/` dir are excluded —
    those are inventoried by the normal data/ walker. The point of this
    helper is to surface files that the agent will see at /home/agent/data/
    *only because* a Dockerfile COPY puts them there (e.g. broken_project/
    trees, environment-side mirrors).
    """
    env_dir = task_dir / "environment"
    dockerfile = env_dir / "Dockerfile"
    canonical_data = (task_dir / "data").resolve()
    if not dockerfile.is_file():
        return []
    try:
        lines = dockerfile.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []

    out: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for raw in lines:
        line = raw.strip()
        # Skip comments and blanks
        if not line or line.startswith("#"):
            continue
        if not line.upper().startswith("COPY"):
            continue
        # Strip the COPY token and any --flags
        toks = [t for t in line.split()[1:] if not t.startswith("--")]
        if len(toks) < 2:
            continue
        dst_raw = toks[-1]
        srcs = toks[:-1]
        # We only care about destinations under /home/agent/data
        dst = dst_raw.rstrip("/")
        if not (dst == "/home/agent/data" or dst.startswith("/home/agent/data/")):
            continue
        # Compute the runtime label as the path beneath /home/agent/
        runtime_root = dst[len("/home/agent/"):].rstrip("/") or "data"

        for src in srcs:
            src_clean = src.rstrip("/")
            # Resolve source against environment/ (Dockerfile build context)
            # first, then against task root (for wrap_task.sh mirror layouts).
            for candidate in (env_dir / src_clean, task_dir / src_clean):
                if not candidate.exists():
                    continue
                resolved = candidate.resolve()
                # Skip if the source is already inside the canonical data/ dir
                # — those files are already surfaced by the data/ walk.
                try:
                    resolved.relative_to(canonical_data)
                    break  # inside data/, skip
                except ValueError:
                    pass
                if resolved in seen:
                    break
                seen.add(resolved)
                # Compute the runtime label for this source. If it's a file,
                # the label is `runtime_root` (when dst names a file) or
                # `runtime_root/<basename>` (when dst is a directory). For
                # simplicity, if dst names a file (has a "." in the basename
                # AND the source is a single file with the same basename),
                # use runtime_root verbatim; otherwise treat dst as a dir.
                if candidate.is_file():
                    # If dst ends with a slash or has no extension, treat as dir.
                    if dst_raw.endswith("/") or "." not in Path(dst).name:
                        label = f"{runtime_root}/{candidate.name}"
                    else:
                        label = runtime_root
                else:
                    label = runtime_root
                out.append((candidate, label))
                break
    return out


def build_data_inventory(task_dir: Path, total_cap: int) -> tuple[str, dict]:
    """Build the grader-facing data inventory. Includes both top-level data/
    and any files that arrive at /home/agent/data/ via environment/Dockerfile
    COPY directives (e.g. broken_project/ trees baked into the image)."""
    data_dir = task_dir / "data"
    rendered: list[str] = []
    summary: list[dict] = []
    used = 0

    def _file_block(file_path: Path, label: str) -> tuple[str, dict] | None:
        """Render a single file's inventory block. Label is the runtime-relative
        display path (e.g. 'data/foo.pdf' or 'data/broken_project/pipeline.py').
        Returns None if the chunk would exceed the cap; caller handles that.
        """
        try:
            size = file_path.stat().st_size
        except OSError:
            size = -1
        suffix = file_path.suffix.lower()
        meta = {"path": label, "size": size, "suffix": suffix}
        block_lines: list[str] = [f"--- {label}  (size={size} bytes) ---"]

        if suffix == ".pdf":
            text, status, stats = _extract_pdf_text(file_path, PDF_PAGES, PDF_TEXT_CAP_CHARS)
            meta["pdf_status"] = status
            meta["pdf_stats"] = stats
            total = stats["total_pages"]
            extracted = stats["pages_extracted"]
            truncated = stats["chars_before_cap"] > PDF_TEXT_CAP_CHARS
            page_desc = (
                f"all {total} page(s)" if extracted == total and total > 0
                else f"{extracted} of {total} page(s)"
            )
            errs = f", {len(stats['page_errors'])} page extract error(s) on pages {stats['page_errors']}" if stats["page_errors"] else ""
            trunc = f"; TEXT TRUNCATED at {PDF_TEXT_CAP_CHARS} chars (full text was {stats['chars_before_cap']} chars)" if truncated else ""
            block_lines.append(f"[PDF, {page_desc} extracted; status={status}{errs}{trunc}]")
            if text:
                block_lines.append(text.rstrip())
        elif suffix in TEXTUAL_SUFFIXES:
            text = _safe_decode(file_path, TEXT_FILE_CAP_CHARS)
            meta["text_chars"] = len(text)
            block_lines.append(f"[textual file, first {len(text)} chars]")
            if text:
                block_lines.append(text.rstrip())
        elif suffix in IMAGE_SUFFIXES:
            block_lines.append("[image — actual image content is appended below the package text as a vision input (if enabled and supported)]")
        else:
            block_lines.append(f"[binary or unknown type ({suffix or 'no-ext'}) — not extracted]")

        return "\n".join(block_lines) + "\n", meta

    # ---- 1. Walk the canonical data/ directory ----
    if data_dir.is_dir():
        data_files = sorted(p for p in data_dir.rglob("*") if p.is_file())
    else:
        data_files = []

    for f in data_files:
        rel = f.relative_to(data_dir)
        chunk, meta = _file_block(f, f"data/{rel}")
        if used + len(chunk) > total_cap:
            rendered.append(f"--- (inventory truncated at {total_cap} chars; {len(data_files) - len(summary)} files not shown) ---\n")
            return "\n".join(rendered), {"present": True, "files": summary, "truncated": True}
        rendered.append(chunk)
        summary.append(meta)
        used += len(chunk)

    # ---- 2. Walk Dockerfile-COPY mounts that land under /home/agent/data ----
    extra_mounts = _dockerfile_data_mounts(task_dir)
    if extra_mounts:
        header = (
            "\n--- additional files mounted via environment/Dockerfile COPY ---\n"
            "(these arrive in /home/agent/data/ when the eval container is built;\n"
            "they are AGENT-VISIBLE at runtime even though absent from data/)\n"
        )
        rendered.append(header)
        used += len(header)

    for src_path, runtime_label in extra_mounts:
        if src_path.is_file():
            iter_files: list[tuple[Path, str]] = [(src_path, runtime_label)]
        else:
            iter_files = []
            for sub in sorted(src_path.rglob("*")):
                if sub.is_file():
                    rel = sub.relative_to(src_path)
                    iter_files.append((sub, f"{runtime_label}/{rel}"))
        for f, label in iter_files:
            chunk, meta = _file_block(f, label)
            meta["_via_dockerfile"] = True
            if used + len(chunk) > total_cap:
                rendered.append(f"--- (Dockerfile-mount inventory truncated at {total_cap} chars) ---\n")
                return "\n".join(rendered), {"present": True, "files": summary, "truncated": True}
            rendered.append(chunk)
            summary.append(meta)
            used += len(chunk)

    # If neither data/ nor any Dockerfile mounts produced anything, still surface
    # that explicitly for the grader.
    if not summary:
        text = "(no data/ directory found and no environment/Dockerfile COPY mounts to /home/agent/data/)\n"
        return text, {"present": False, "files": []}

    return "\n".join(rendered), {"present": True, "files": summary, "truncated": False}


def build_feedback_message(task_dir: Path) -> str:
    """Slim package for the feedback call: instruction.md + task.toml +
    file-list-only inventory + browsing_sources. PDF text is omitted (the
    grader has already digested it and quoted what it needed)."""
    instruction = task_dir / "instruction.md"
    task_toml = task_dir / "task.toml"
    browsing = task_dir / "browsing_sources.md"
    data_dir = task_dir / "data"

    if not instruction.is_file():
        raise SystemExit(f"missing required {instruction}")

    instruction_text = instruction.read_text(encoding="utf-8", errors="replace")
    task_toml_text = (
        task_toml.read_text(encoding="utf-8", errors="replace")
        if task_toml.is_file() else "(no task.toml present)"
    )
    browsing_text = (
        browsing.read_text(encoding="utf-8", errors="replace")
        if browsing.is_file() else "(no browsing_sources.md present — no off-mount browsing allowed)"
    )

    inv_lines: list[str] = []

    def _slim_line(path: Path, label: str) -> str:
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            try:
                import pymupdf  # type: ignore
                doc = pymupdf.open(path)
                total_pages = len(doc)
                doc.close()
                return f"  - {label}  ({size} bytes, PDF, {total_pages} pages)"
            except Exception as exc:  # noqa: BLE001
                return f"  - {label}  ({size} bytes, PDF, status=error: {exc!r})"
        return f"  - {label}  ({size} bytes, {suffix or 'no-ext'})"

    if data_dir.is_dir():
        files = sorted(p for p in data_dir.rglob("*") if p.is_file())
        if not files:
            inv_lines.append("(data/ exists but is empty)")
        else:
            for p in files:
                inv_lines.append(_slim_line(p, f"data/{p.relative_to(data_dir)}"))
    else:
        inv_lines.append("(no data/ directory found)")

    # Surface Dockerfile-mounted files that land under /home/agent/data/
    extra_mounts = _dockerfile_data_mounts(task_dir)
    if extra_mounts:
        inv_lines.append("")
        inv_lines.append("# Additional files mounted via environment/Dockerfile COPY")
        inv_lines.append("# (agent-visible at /home/agent/data/ even though absent from data/):")
        for src_path, runtime_label in extra_mounts:
            if src_path.is_file():
                inv_lines.append(_slim_line(src_path, runtime_label))
            else:
                for sub in sorted(src_path.rglob("*")):
                    if sub.is_file():
                        rel = sub.relative_to(src_path)
                        inv_lines.append(_slim_line(sub, f"{runtime_label}/{rel}"))

    inventory_text = "\n".join(inv_lines)

    return (
        f"=== instruction.md ===\n{instruction_text}\n\n"
        f"=== task.toml ===\n{task_toml_text}\n\n"
        f"=== data/ inventory (file list only — PDF text omitted; grader has already digested it) ===\n{inventory_text}\n\n"
        f"=== browsing_sources.md (if present) ===\n{browsing_text}\n"
    )


def build_user_message(task_dir: Path) -> tuple[str, dict, list[dict]]:
    """Returns (text, meta, images). `meta` is JSON-safe (no base64);
    `images` is ready to pass to complete()'s `images` arg."""
    instruction = task_dir / "instruction.md"
    task_toml = task_dir / "task.toml"
    browsing = task_dir / "browsing_sources.md"
    data_dir = task_dir / "data"

    if not instruction.is_file():
        raise SystemExit(f"missing required {instruction}")

    instruction_text = instruction.read_text(encoding="utf-8", errors="replace")
    task_toml_text = (
        task_toml.read_text(encoding="utf-8", errors="replace")
        if task_toml.is_file() else "(no task.toml present)"
    )
    inventory_text, inventory_meta = build_data_inventory(task_dir, TOTAL_INVENTORY_CAP_CHARS)
    browsing_text = (
        browsing.read_text(encoding="utf-8", errors="replace")
        if browsing.is_file() else "(no browsing_sources.md present — no off-mount browsing allowed)"
    )

    images, image_meta = collect_vision_inputs(task_dir)

    if images:
        sent_lines = [f"  - {img['label']}" for img in images]
        skipped = [r for r in image_meta if not r.get("sent")]
        skip_lines = [f"  - {r['label']} (skipped: {r.get('reason', '?')})" for r in skipped]
        image_section = (
            "=== images appended below as vision input ===\n"
            "The following images are attached to this message AFTER the text "
            f"sections. Each is preceded by an `=== IMAGE: <path> ===` text "
            f"marker. Detail level: {QJ_IMAGE_DETAIL}. Labels are task-relative; "
            "images from `data/` are agent inputs, images from `solution/` are "
            "golden references for figures the agent must produce.\n\n"
            "Attached:\n" + "\n".join(sent_lines)
        )
        if skip_lines:
            image_section += "\n\nNot attached:\n" + "\n".join(skip_lines)
    elif image_meta:
        image_section = (
            "=== images (none attached) ===\n"
            "Image files were found but none were sent as vision input. "
            "Reasons per file:\n"
            + "\n".join(f"  - {r['label']}: {r.get('reason', '?')}" for r in image_meta)
        )
    else:
        image_section = "=== images (none found) ===\nNo image files under data/ or solution/."

    msg = (
        f"=== instruction.md ===\n{instruction_text}\n\n"
        f"=== task.toml ===\n{task_toml_text}\n\n"
        f"=== data/ inventory ===\n{inventory_text}\n\n"
        f"=== browsing_sources.md (if present) ===\n{browsing_text}\n\n"
        f"{image_section}\n"
    )
    meta = {
        "task_dir": str(task_dir),
        "instruction_chars": len(instruction_text),
        "task_toml_present": task_toml.is_file(),
        "browsing_sources_present": browsing.is_file(),
        "data_inventory": inventory_meta,
        "images": image_meta,
        "images_sent": sum(1 for r in image_meta if r.get("sent")),
        "user_message_chars": len(msg),
    }
    return msg, meta, images


# --- Per-rubric validation + targeted retries ---------------------------

def _parse_json_response(raw: str) -> dict | None:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
    if not text:
        return None
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        return None
    return result if isinstance(result, dict) else None


def _block_valid(block, rubric_id: str = "") -> bool:
    """Valid block: integer score in 1-10 + non-empty defense_lower + defense_higher."""
    if not isinstance(block, dict):
        return False
    s = block.get("score")
    if isinstance(s, bool) or not isinstance(s, (int, float)):
        return False
    if not (1 <= int(s) <= 10):
        return False
    dl = block.get("defense_lower")
    if not isinstance(dl, str) or not dl.strip():
        return False
    dh = block.get("defense_higher")
    if not isinstance(dh, str) or not dh.strip():
        return False
    return True


def _missing_rubrics(parsed: dict) -> list[str]:
    rubrics = parsed.get("rubrics", {}) or {}
    return [rid for rid in RUBRIC_IDS if not _block_valid(rubrics.get(rid), rid)]


def _retry_nudge_for(missing: list[str], attempt: int, total: int) -> str:
    return (
        f"\n\n[RETRY {attempt}/{total - 1}] Your previous reply did not include "
        "valid blocks for these rubrics: " + ", ".join(missing) + ". "
        "Each rubric block must be shaped "
        "{\"feedback\": <string>, \"defense_lower\": <≤35-word string defending "
        "why score-1 is too low>, \"defense_higher\": <≤35-word string defending "
        "why score+1 is too high>, \"score\": <int 1-10>}. "
        "At score=1 use defense_lower=\"Floor — no lower integer to defend against.\"; "
        "at score=10 use defense_higher=\"Ceiling — no higher integer to defend against.\". "
        "Reply with EXACTLY one JSON object on one line. Begin with { and end with }."
    )


# --- Stage 1: grader ----------------------------------------------------

def run_grader(system_prompt: str, user_msg: str, images: list[dict] | None = None) -> dict:
    """Grader call with per-rubric targeted retries: each retry asks only
    for the rubrics whose previous block was invalid; valid blocks from
    earlier attempts are preserved."""
    accumulated: dict = {"rubrics": {}}
    raw_history: list[str] = []
    nudge = ""
    last_call_error: str | None = None

    for attempt in range(MAX_GRADER_ATTEMPTS):
        t0 = time.time()
        try:
            raw = complete(
                MODEL, system_prompt + nudge, user_msg,
                max_tokens=49152, reasoning_effort=GRADER_EFFORT,
                images=images,
            )
        except Exception as exc:  # noqa: BLE001
            last_call_error = repr(exc)
            print(
                f"  grader attempt {attempt + 1}/{MAX_GRADER_ATTEMPTS} call failed "
                f"in {time.time() - t0:.1f}s: {exc}",
                file=sys.stderr, flush=True,
            )
            still_missing = _missing_rubrics(accumulated) or list(RUBRIC_IDS)
            nudge = _retry_nudge_for(still_missing, attempt + 1, MAX_GRADER_ATTEMPTS)
            continue

        raw_history.append(raw)
        parsed = _parse_json_response(raw) or {}

        if attempt == 0:
            # First attempt: carry over top-level fields (summary, recommendation, ...).
            for k, v in parsed.items():
                if k != "rubrics":
                    accumulated[k] = v
            accumulated["rubrics"] = parsed.get("rubrics", {}) or {}
        else:
            # Retries: adopt only newly-resolved rubric blocks; don't overwrite valid ones.
            new_rubrics = parsed.get("rubrics", {}) or {}
            for rid in RUBRIC_IDS:
                if _block_valid(accumulated["rubrics"].get(rid), rid):
                    continue
                if _block_valid(new_rubrics.get(rid), rid):
                    accumulated["rubrics"][rid] = new_rubrics[rid]

        missing = _missing_rubrics(accumulated)
        print(
            f"  grader attempt {attempt + 1}/{MAX_GRADER_ATTEMPTS} done in "
            f"{time.time() - t0:.1f}s ({len(missing)} rubrics still missing)",
            file=sys.stderr, flush=True,
        )
        if not missing:
            return accumulated

        nudge = _retry_nudge_for(missing, attempt + 1, MAX_GRADER_ATTEMPTS)

    out: dict = {
        **accumulated,
        "_parse_error": True,
        "_missing_rubrics": _missing_rubrics(accumulated),
        "_raw_heads": [r[:200] for r in raw_history],
    }
    if not raw_history and last_call_error:
        out["_call_error"] = last_call_error
    return out


# --- Stage 2: feedback synthesis ----------------------------------------

def run_feedback(slim_package: str, grader_output: dict,
                 images: list[dict] | None = None) -> dict:
    """Feedback call: produces a quality summary + Issues bullets from the
    grader output and a slim package (no PDF text, no rubric prompt — the
    grader already digested those). Skipped if the grader failed."""
    if grader_output.get("_call_error") or grader_output.get("_parse_error"):
        return {"_skipped": True, "reason": "grader failed; nothing coherent to synthesize"}

    system_prompt = FEEDBACK_PROMPT_PATH.read_text(encoding="utf-8")
    user_msg = (
        "=== package under review (slim — instruction.md + task.toml + data/ "
        "inventory + browsing_sources only; PDF text omitted because the grader "
        "has already digested it and quoted in evidence/feedback) ===\n"
        f"{slim_package}\n\n"
        f"=== grader output ===\n{json.dumps(grader_output, indent=2)}\n"
    )

    last_err: str | None = None
    for attempt in range(MAX_FEEDBACK_ATTEMPTS):
        t0 = time.time()
        print(
            f"  feedback attempt {attempt + 1}/{MAX_FEEDBACK_ATTEMPTS} "
            f"(effort={FEEDBACK_EFFORT})",
            file=sys.stderr, flush=True,
        )
        try:
            text = complete(
                MODEL, system_prompt, user_msg,
                max_tokens=20480, reasoning_effort=FEEDBACK_EFFORT,
                images=images,
            )
        except Exception as exc:  # noqa: BLE001
            last_err = repr(exc)
            print(f"  feedback attempt {attempt + 1} FAILED in {time.time() - t0:.1f}s: {exc}",
                  file=sys.stderr, flush=True)
            continue

        text = (text or "").strip()
        if text:
            print(f"  feedback done in {time.time() - t0:.1f}s", file=sys.stderr, flush=True)
            return {"text": text}

        last_err = "empty response from feedback model"
        print(f"  feedback attempt {attempt + 1} returned empty in {time.time() - t0:.1f}s",
              file=sys.stderr, flush=True)

    return {"_call_error": last_err or "feedback failed after retries"}


# --- Verdict ------------------------------------------------------------

def _score_of(rubrics: dict, rubric_id: str) -> int | None:
    block = rubrics.get(rubric_id, {}) or {}
    s = block.get("score")
    if isinstance(s, bool) or not isinstance(s, (int, float)):
        return None
    return int(s)


def compute_verdict(rubrics: dict) -> tuple[str, str, int | None, int]:
    """Apply the decision ladder. Returns (recommendation, trigger, score_sum,
    max_score). score_sum is None if any rubric score is missing."""
    max_score = 10 * len(RUBRIC_IDS)

    raw = {rid: _score_of(rubrics, rid) for rid in RUBRIC_IDS}
    if any(s is None for s in raw.values()):
        return "REJECT", "missing_results", None, max_score

    scores: dict[str, int] = {rid: int(s) for rid, s in raw.items()}  # type: ignore[arg-type]
    score_sum = sum(scores.values())

    # 1: any critical rubric == 1 → REJECT
    for rid in sorted(CRITICAL_RUBRICS):
        if scores[rid] == 1:
            return "REJECT", "critical_factual_failure", score_sum, max_score

    # 2: any rubric == 1 → REJECT
    if min(scores.values()) == 1:
        return "REJECT", "severe_quality_failure", score_sum, max_score

    # 3: any critical rubric <= 5 → REJECT
    for rid in sorted(CRITICAL_RUBRICS):
        if scores[rid] <= 5:
            return "REJECT", "critical_borderline", score_sum, max_score

    # 4: any rubric <= 6 → NEEDS_REVISION
    if min(scores.values()) <= 6:
        return "NEEDS_REVISION", "below_tasker_bar", score_sum, max_score

    # 5-6: tasker / reviewer
    if min(scores.values()) == 7:
        return "PASS_TASKER", "tasker_acceptable", score_sum, max_score
    return "PASS_REVIEWER", "reviewer_quality", score_sum, max_score


# --- Orchestrator -------------------------------------------------------

def judge_task(task_arg: str, log_path: Path | None) -> dict:
    task_dir = resolve_task(task_arg)
    print(f"# judging: {task_dir}", file=sys.stderr)

    rubric_prompt = RUBRIC_PROMPT_PATH.read_text(encoding="utf-8")
    package, package_meta, images = build_user_message(task_dir)
    print(
        f"  package: instruction={package_meta['instruction_chars']} chars, "
        f"task.toml={'yes' if package_meta['task_toml_present'] else 'no'}, "
        f"browsing_sources={'yes' if package_meta['browsing_sources_present'] else 'no'}, "
        f"images={package_meta['images_sent']} attached "
        f"(of {len(package_meta['images'])} found), "
        f"text={package_meta['user_message_chars']} chars "
        f"(~{package_meta['user_message_chars'] // 4} tokens)",
        file=sys.stderr,
    )

    print(f"  grader: model={MODEL} effort={GRADER_EFFORT}", file=sys.stderr)
    grader = run_grader(rubric_prompt, package, images=images)
    grader["_model"] = MODEL
    grader["_reasoning_effort"] = GRADER_EFFORT

    # Recompute the verdict from rubric scores as a cross-check on the
    # grader's self-reported recommendation.
    rubrics = grader.get("rubrics", {}) or {}
    recommendation, trigger, score, max_score = compute_verdict(rubrics)

    slim_package = build_feedback_message(task_dir)
    print(
        f"  feedback slim package: {len(slim_package)} chars "
        f"(~{len(slim_package) // 4} tokens; full package was "
        f"{package_meta['user_message_chars']} chars)",
        file=sys.stderr,
    )
    feedback = run_feedback(slim_package, grader, images=images)

    result = {
        "task_dir": str(task_dir),
        "package_meta": package_meta,
        "grader": grader,
        "feedback": feedback,
        "recommendation": recommendation,
        "trigger": trigger,
        "score": score,
        "max_score": max_score,
        "passed": recommendation in ("PASS_TASKER", "PASS_REVIEWER"),
    }
    _maybe_log(result, log_path)
    return result


def _maybe_log(result: dict, log_path: Path | None) -> None:
    if log_path is None:
        return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(result, default=str) + "\n")


# --- CLI ----------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="instruction_qc")
    parser.add_argument("task", help="Task name (e.g. my_task) or path to a task dir")
    parser.add_argument("--log", type=str, default="instruction_qc_runs.jsonl")
    parser.add_argument("--no-log", action="store_true")
    args = parser.parse_args(argv)

    log_path = None if args.no_log else Path(args.log)
    result = judge_task(args.task, log_path)
    print(json.dumps(result, indent=2, default=str))

    fb_text = (result.get("feedback") or {}).get("text", "").strip()
    if fb_text:
        bar = "=" * 72
        print(f"\n{bar}\nfeedback ({result['task_dir']})\n{bar}\n{fb_text}\n",
              file=sys.stderr)

    return 0 if result["recommendation"] in ("PASS_TASKER", "PASS_REVIEWER") else 1


if __name__ == "__main__":
    sys.exit(main())
