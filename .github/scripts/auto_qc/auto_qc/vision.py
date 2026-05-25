from __future__ import annotations

import base64
import os
from pathlib import Path

_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"})
_VISION_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

# Sub-directories under task_dir to scan for images. Order matters for
_IMAGE_SCAN_SUBDIRS = ("data", "solution")

# Env-tunable caps so a task with huge or many images doesn't blow the
_INSPECT_IMAGES = os.environ.get("AUTO_QC_INSPECT_IMAGES", "1") not in ("0", "false", "False", "")
_IMAGE_DETAIL = os.environ.get("AUTO_QC_IMAGE_DETAIL", "high")
_IMAGE_MAX_BYTES = int(os.environ.get("AUTO_QC_IMAGE_MAX_BYTES", str(10 * 1024 * 1024)))
_IMAGE_MAX_COUNT = int(os.environ.get("AUTO_QC_IMAGE_MAX_COUNT", "12"))

def _image_to_data_url(path: Path, suffix: str) -> str:
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    mime = _MIME_BY_SUFFIX[suffix]
    return f"data:{mime};base64,{b64}"

def collect_vision_images(task_dir: Path) -> tuple[list[dict], list[dict]]:
    """Scan task_dir/data/ and task_dir/solution/ for images."""
    images_for_api: list[dict] = []
    meta_records: list[dict] = []
    candidates: list[Path] = []
    for sub in _IMAGE_SCAN_SUBDIRS:
        sub_dir = task_dir / sub
        if sub_dir.is_dir():
            candidates.extend(
                p for p in sorted(sub_dir.rglob("*"))
                if p.is_file() and p.suffix.lower() in _IMAGE_SUFFIXES
            )

    for path in candidates:
        rel = path.relative_to(task_dir)
        suffix = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        rec: dict = {"label": str(rel), "size": size, "suffix": suffix}

        if not _INSPECT_IMAGES:
            rec.update(sent=False, reason="AUTO_QC_INSPECT_IMAGES=0")
        elif suffix not in _VISION_SUFFIXES:
            rec.update(sent=False, reason=f"format {suffix} not supported by OpenAI vision")
        elif size > _IMAGE_MAX_BYTES:
            rec.update(sent=False, reason=f"size {size} exceeds AUTO_QC_IMAGE_MAX_BYTES={_IMAGE_MAX_BYTES}")
        elif len(images_for_api) >= _IMAGE_MAX_COUNT:
            rec.update(sent=False, reason=f"AUTO_QC_IMAGE_MAX_COUNT={_IMAGE_MAX_COUNT} already reached")
        else:
            try:
                url = _image_to_data_url(path, suffix)
                images_for_api.append({"label": str(rel), "url": url})
                rec.update(sent=True, detail=_IMAGE_DETAIL)
            except Exception as exc:  # noqa: BLE001
                rec.update(sent=False, reason=f"read error: {exc!r}")
        meta_records.append(rec)
    return images_for_api, meta_records

def image_detail() -> str:
    """Detail level for sent images. Used by the LLM client to set the"""
    return _IMAGE_DETAIL
