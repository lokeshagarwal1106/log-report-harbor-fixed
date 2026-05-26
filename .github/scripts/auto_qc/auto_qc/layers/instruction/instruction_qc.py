from __future__ import annotations

import json
import re
from pathlib import Path

from ...inputs import TaskInputs
from ...vision import collect_vision_images
from ..base import Applicability, Applies, DimensionScore, LlmJudgeLayer

_DIMENSION_IDS: tuple[str, ...] = (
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
_CRITICAL: frozenset[str] = frozenset({
    "SC1_prompt_data_alignment", "SC2_data_integrity", "SC3_data_completeness",
    "SC5_scientific_framing", "SC6_input_visibility", "SC7_execution_feasibility",
    "SC8_deliverable_specifications", "SC10_determinism",
    "SC13_internal_consistency", "SC14_offline_self_containment",
    "SC17_source_accessibility",
    "SC20_figure_vs_image_consistency", "SC21_scope_vs_requirements",
})

# Inventory budgets — keep prompt bounded.
_PDF_TEXT_CAP_CHARS = 200_000
_TEXT_FILE_CAP_CHARS = 50_000
_TOTAL_INVENTORY_CAP_CHARS = 600_000
_PDF_PAGE_LIMIT = 0   # 0 = all pages

def _extract_json(text: str) -> dict | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].lstrip()
    text = text.strip()
    if not text:
        return None
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        # Try extracting first JSON object.
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not m:
            return None
        try:
            result = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return result if isinstance(result, dict) else None

def _build_data_inventory(task_dir: Path, data_inventory: tuple[str, ...]) -> str:
    """File listing + PDF text extraction + first-N-chars of text files."""
    lines: list[str] = []
    used = 0

    def _can_add(text: str) -> bool:
        nonlocal used
        if used + len(text) > _TOTAL_INVENTORY_CAP_CHARS:
            return False
        used += len(text)
        return True

    try:
        import pymupdf  # type: ignore
        pdf_available = True
    except ImportError:
        pdf_available = False

    if not data_inventory:
        return "(no data/ directory found)\n"

    for rel in data_inventory:
        full = task_dir / rel
        suffix = Path(rel).suffix.lower()
        size = full.stat().st_size if full.is_file() else -1
        header = f"\n--- {rel}  ({size} bytes, {suffix or 'no-ext'}) ---\n"
        if not _can_add(header):
            lines.append(f"--- (inventory truncated at {_TOTAL_INVENTORY_CAP_CHARS} chars) ---\n")
            break
        lines.append(header)

        if suffix == ".pdf":
            if not pdf_available:
                msg = "(pymupdf not installed; PDF text not extracted)\n"
                if _can_add(msg):
                    lines.append(msg)
                continue
            try:
                doc = pymupdf.open(full)
                texts: list[str] = []
                page_count = len(doc)
                limit = page_count if _PDF_PAGE_LIMIT == 0 else min(_PDF_PAGE_LIMIT, page_count)
                for i in range(limit):
                    try:
                        texts.append(doc.load_page(i).get_text())
                    except Exception as exc:  # noqa: BLE001
                        texts.append(f"[page {i+1} extract error: {exc!r}]")
                doc.close()
                blob = "\n".join(texts)
                if len(blob) > _PDF_TEXT_CAP_CHARS:
                    blob = blob[:_PDF_TEXT_CAP_CHARS] + "\n[... PDF text truncated ...]"
                if _can_add(blob):
                    lines.append(blob)
                else:
                    lines.append("(PDF text omitted; inventory budget reached)\n")
            except Exception as exc:  # noqa: BLE001
                lines.append(f"(PDF parse error: {exc!r})\n")
        elif suffix in {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".tsv"}:
            try:
                blob = full.read_text(encoding="utf-8", errors="replace")[:_TEXT_FILE_CAP_CHARS]
                if _can_add(blob):
                    lines.append(blob)
            except Exception as exc:  # noqa: BLE001
                lines.append(f"(read error: {exc!r})\n")
        # Binary/other: header line is enough.

    return "".join(lines)

class InstructionQc(LlmJudgeLayer):
    layer_name = "instruction_qc"
    stage = "instruction"
    execution_phase = 4
    prompt_filename = "instruction_qc.md"

    dimension_ids: tuple[str, ...] = _DIMENSION_IDS
    critical_dimensions: frozenset[str] = _CRITICAL

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.instruction_text is None:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="instruction.md absent",
            )
        return Applies(Applicability.DISPATCHES)

    def build_user_message(self, inputs: TaskInputs) -> str:
        inventory = _build_data_inventory(inputs.task_dir, inputs.data_inventory)
        browsing = inputs.browsing_sources_text or (
            "(no browsing_sources.md present — no off-mount browsing allowed)"
        )
        # Build the image-attachment section header so the LLM knows what
        _images_sent, image_meta = collect_vision_images(inputs.task_dir)
        sent_records = [r for r in image_meta if r.get("sent")]
        skipped_records = [r for r in image_meta if not r.get("sent")]
        if sent_records:
            sent_lines = "\n".join(f"  - {r['label']}" for r in sent_records)
            attachment_section = (
                "=== images appended below as vision input ===\n"
                f"The following {len(sent_records)} image(s) are attached "
                "AFTER the text sections, each preceded by an "
                "`=== IMAGE: <task-relative path> ===` marker. Labels matter: "
                "images under `data/...` are agent inputs, images under "
                "`solution/...` are golden references for figures the "
                "instruction requires the agent to produce.\n\n"
                f"Attached:\n{sent_lines}"
            )
            if skipped_records:
                skip_lines = "\n".join(
                    f"  - {r['label']} (skipped: {r.get('reason', '?')})"
                    for r in skipped_records
                )
                attachment_section += f"\n\nNot attached:\n{skip_lines}"
        elif image_meta:
            skip_lines = "\n".join(
                f"  - {r['label']}: {r.get('reason', '?')}" for r in image_meta
            )
            attachment_section = (
                "=== images (none attached) ===\n"
                "Image files were found but none were sent as vision input. "
                f"Reasons per file:\n{skip_lines}"
            )
        else:
            attachment_section = (
                "=== images (none found) ===\n"
                "No image files under data/ or solution/."
            )

        return (
            f"=== instruction.md ===\n{inputs.instruction_text}\n\n"
            f"=== task.toml ===\n{inputs.task_toml_text}\n\n"
            f"=== data/ inventory ===\n{inventory}\n\n"
            f"=== browsing_sources.md (if present) ===\n{browsing}\n\n"
            f"{attachment_section}\n"
        )

    def collect_images(self, inputs: TaskInputs) -> list[dict]:
        images, _meta = collect_vision_images(inputs.task_dir)
        return images

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        rubrics = parsed.get("rubrics") or parsed.get("dimensions") or {}
        out: list[DimensionScore] = []
        for dim_id in self.dimension_ids:
            block = rubrics.get(dim_id)
            if not isinstance(block, dict):
                # Try short form (e.g. "SC1") or feedback-only shapes.
                short = dim_id.split("_", 1)[0]
                block = rubrics.get(short)
            if not isinstance(block, dict):
                # Prefix match — LLM may have rephrased the suffix.
                prefix = dim_id.split("_", 1)[0] + "_"
                for key, val in rubrics.items():
                    if key.startswith(prefix) and isinstance(val, dict):
                        block = val
                        break
            if not isinstance(block, dict):
                out.append(DimensionScore(
                    id=dim_id,
                    score=1,
                    rationale="missing from LLM response",
                    critical=dim_id in self.critical_dimensions,
                ))
                continue
            score = block.get("score")
            if not isinstance(score, (int, float)):
                score = 1
            rationale = (
                block.get("feedback") or block.get("reasoning")
                or block.get("rationale") or ""
            )
            out.append(DimensionScore(
                id=dim_id,
                score=max(1, min(10, int(score))),
                rationale=str(rationale)[:4000],
                critical=dim_id in self.critical_dimensions,
            ))
        return out
