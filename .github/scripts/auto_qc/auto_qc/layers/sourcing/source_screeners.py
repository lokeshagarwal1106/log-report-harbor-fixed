from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from ...inputs import TaskInputs
from ...llm import complete
from ..base import (
    Applicability,
    Applies,
    DimensionScore,
    LayerResult,
    LlmJudgeLayer,
)

# Per project.md "4 source types" table.
_PRIMARY_CUTOFF = date(2025, 8, 31)
_SUPPORTING_CUTOFF = date(2025, 3, 31)
_ARXIV_ID_PATTERN = re.compile(r"\b(\d{4})\.(\d{4,5})(?:v\d+)?\b")
_YEAR_PATTERN = re.compile(r"\b(19|20)\d{2}\b")
_PDF_TEXT_CAP = 30_000

def classify_source_type(inputs: TaskInputs) -> str:
    """Return one of: paper / dataset / github / expert."""
    files = [f for f in inputs.data_inventory if f.startswith("data/")]
    if not files:
        return "dataset"
    rels = [f[len("data/"):] for f in files]
    if "problem.md" in rels and any(r != "problem.md" for r in rels):
        return "expert"
    if any(r in ("source_url.md", "source_url.txt") for r in rels):
        return "github"
    if all(r.lower().endswith(".pdf") for r in rels):
        return "paper"
    return "dataset"

def _extract_pdf_text(path: Path, char_cap: int = _PDF_TEXT_CAP) -> str:
    try:
        import pymupdf  # type: ignore
    except ImportError:
        return f"(pymupdf not installed; cannot extract {path.name})"
    try:
        doc = pymupdf.open(path)
        texts: list[str] = []
        for i, page in enumerate(doc):
            texts.append(page.get_text())
            if sum(len(t) for t in texts) > char_cap:
                break
        doc.close()
        blob = "\n".join(texts)
        return blob[:char_cap]
    except Exception as exc:  # noqa: BLE001
        return f"(extract error for {path.name}: {exc!r})"

def _metadata_publication_date(pdf_path: Path) -> date | None:
    """Read pymupdf metadata.creationDate; return date if plausible."""
    try:
        import pymupdf  # type: ignore
    except ImportError:
        return None
    try:
        doc = pymupdf.open(pdf_path)
        meta = dict(doc.metadata or {})
        doc.close()
    except Exception:  # noqa: BLE001
        return None
    raw = (meta.get("creationDate") or "").strip()
    if not raw:
        return None
    s = raw[2:] if raw.startswith("D:") else raw
    if len(s) < 8:
        return None
    try:
        year = int(s[0:4])
        month = int(s[4:6])
        day = int(s[6:8])
        d = date(year, month, day)
    except ValueError:
        return None
    today = date.today()
    if year < 1990 or d > date(today.year + 1, 12, 31):
        return None
    return d

def _extract_publication_date(filename: str, text: str) -> date | None:
    """Best-effort date extraction from filename + first chars of text."""
    # 1. arXiv ID in filename
    m = _ARXIV_ID_PATTERN.search(filename)
    if m:
        yymm = m.group(1)
        year = 2000 + int(yymm[:2])
        month = int(yymm[2:])
        if 1 <= month <= 12:
            return date(year, month, 1)

    # 2. arXiv ID in text body
    m = _ARXIV_ID_PATTERN.search(text[:5_000])
    if m:
        yymm = m.group(1)
        year = 2000 + int(yymm[:2])
        month = int(yymm[2:])
        if 1 <= month <= 12:
            return date(year, month, 1)

    # 3. ISO date in filename
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", filename)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # 4. Year near "submitted" / "received" / "published" / "preprint" in early text.
    snippet = text[:2_000]
    context_match = re.search(
        r"(?:submitted|received|published|preprint|posted)[^.\n]{0,60}"
        r"\b(19|20)(\d{2})\b",
        snippet,
        flags=re.IGNORECASE,
    )
    if context_match:
        return date(int(context_match.group(1) + context_match.group(2)), 1, 1)

    return None

def _safe_call_llm(system: str, user: str) -> str:
    return complete(system=system, user=user)

def _extract_json(text: str) -> dict | None:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None

def _verdict_to_score(verdict: str | None) -> int:
    return {
        "APPROVE": 9,
        "NEEDS_REVIEW": 6,
        "REJECT": 1,
    }.get((verdict or "").upper(), 5)

class _SourceScreener(LlmJudgeLayer):
    """Base for the 4 dispatched source screeners."""

    stage = "sourcing"
    execution_phase = 4

    source_type: str = ""

    def applicability(self, inputs: TaskInputs) -> Applies:
        actual = classify_source_type(inputs)
        if actual != self.source_type:
            return Applies(
                Applicability.HIDDEN,
                reason=f"data/ classifies as {actual!r}, not {self.source_type!r}",
            )
        return Applies(Applicability.DISPATCHES)

    def parse_response(self, raw: str) -> list[DimensionScore]:
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not contain a JSON object")
        verdict = parsed.get("overall_verdict")
        score = _verdict_to_score(verdict)
        rationale = str(parsed.get("reasoning") or "")[:500]
        return [DimensionScore(
            id="overall_verdict",
            score=score,
            rationale=f"verdict={verdict}; {rationale}",
            critical=True,
        )]

# Paper screener

class PaperScreener(_SourceScreener):
    layer_name = "source_screener_paper"
    source_type = "paper"
    prompt_filename = "paper.md"

    def _publication_date_gate(self, inputs: TaskInputs) -> LayerResult | None:
        """Programmatic publication-date gate per project.md."""
        pdfs = [
            inputs.task_dir / p
            for p in inputs.data_inventory
            if p.startswith("data/") and p.lower().endswith(".pdf")
        ]
        if not pdfs:
            return None
        dated: list[tuple[Path, date | None]] = []
        for pdf in pdfs:
            text = _extract_pdf_text(pdf, char_cap=10_000)
            pub_date = _extract_publication_date(pdf.name, text)
            if pub_date is None:
                pub_date = _metadata_publication_date(pdf)
            dated.append((pdf, pub_date))

        # Reject 1: any DATED paper before the supporting-paper cutoff
        too_old = [
            (pdf, d) for pdf, d in dated if d is not None and d <= _SUPPORTING_CUTOFF
        ]
        if too_old:
            offenders = ", ".join(
                f"{pdf.name} ({d.isoformat()})" for pdf, d in too_old[:5]
            )
            return self._reject(
                inputs,
                dim_id="supporting_papers_after_march_2025",
                rationale=(
                    f"programmatic recency gate: {len(too_old)} paper(s) dated "
                    f"on/before {_SUPPORTING_CUTOFF.isoformat()} cannot be a "
                    f"primary or supporting reference (project.md rule). "
                    f"Offenders: {offenders}"
                ),
                notes="rejected by recency gate: supporting cutoff violated",
            )

        # Reject 2: no dated paper passes the primary cutoff AND no papers
        post_primary = [d for _, d in dated if d is not None and d > _PRIMARY_CUTOFF]
        any_undated = [d for _, d in dated if d is None]
        if not post_primary and not any_undated:
            latest = max((d for _, d in dated if d is not None), default=None)
            latest_str = latest.isoformat() if latest else "unknown"
            return self._reject(
                inputs,
                dim_id="primary_after_aug_2025",
                rationale=(
                    f"programmatic recency gate: no paper dated after "
                    f"{_PRIMARY_CUTOFF.isoformat()} (latest: {latest_str}). "
                    f"No candidate primary; bundle cannot satisfy project.md R1."
                ),
                notes="rejected by recency gate: primary cutoff violated",
            )
        return None

    def _reject(
        self, inputs: TaskInputs, *, dim_id: str, rationale: str, notes: str,
    ) -> LayerResult:
        result = LayerResult(
            task_dir=str(inputs.task_dir),
            layer_name=self.layer_name,
            stage=self.stage,
            execution_phase=self.execution_phase,
            verdict="REJECT",
            mean_score=1.0,
            notes=notes,
        )
        result.dimensions = [DimensionScore(
            id=dim_id, score=1, rationale=rationale, critical=True,
        )]
        return result

    def run(self, inputs: TaskInputs) -> LayerResult:
        """Override to insert the publication-date gate BEFORE LLM call."""
        try:
            gated = self._publication_date_gate(inputs)
        except Exception as exc:  # noqa: BLE001
            return LayerResult(
                task_dir=str(inputs.task_dir),
                layer_name=self.layer_name,
                stage=self.stage,
                execution_phase=self.execution_phase,
                verdict="ERROR",
                error=f"{type(exc).__name__}: {exc}",
            )
        if gated is not None:
            return gated
        return super().run(inputs)

    async def run_async(self, inputs: TaskInputs) -> LayerResult:
        """Async variant that preserves the date gate."""
        try:
            gated = self._publication_date_gate(inputs)
        except Exception as exc:  # noqa: BLE001
            return LayerResult(
                task_dir=str(inputs.task_dir),
                layer_name=self.layer_name,
                stage=self.stage,
                execution_phase=self.execution_phase,
                verdict="ERROR",
                error=f"{type(exc).__name__}: {exc}",
            )
        if gated is not None:
            return gated
        return await super().run_async(inputs)

    def build_user_message(self, inputs: TaskInputs) -> str:
        pdfs = [
             inputs.task_dir / p
            for p in inputs.data_inventory
            if p.startswith("data/") and p.lower().endswith(".pdf")
        ]
        parts: list[str] = [f"## TASK: {inputs.task_dir.name}", ""]
        for pdf in pdfs:
            text = _extract_pdf_text(pdf)
            parts.append(f"{'=' * 60}")
            parts.append(f"PAPER: {pdf.name}")
            parts.append(f"{'=' * 60}")
            parts.append(text)
            parts.append("")
        parts.append("Now produce the JSON output as specified in the system prompt.")
        return "\n".join(parts)

# Dataset / GitHub / Expert screeners (port stubs with reasonable defaults)

class DatasetScreener(_SourceScreener):
    layer_name = "source_screener_dataset"
    source_type = "dataset"
    prompt_filename = "dataset.md"

    def build_user_message(self, inputs: TaskInputs) -> str:
        listing_lines = []
        for rel in inputs.data_inventory:
            full =  inputs.task_dir / rel
            size = full.stat().st_size if full.is_file() else -1
            listing_lines.append(f"  - {rel}  ({size} bytes)")
        listing = "\n".join(listing_lines) or "  (empty)"

        # Quick textual previews for non-binary files.
        previews: list[str] = []
        text_suffixes = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".tsv"}
        for rel in inputs.data_inventory:
            if Path(rel).suffix.lower() not in text_suffixes:
                continue
            full =  inputs.task_dir / rel
            try:
                blob = full.read_text(encoding="utf-8", errors="replace")[:5_000]
            except Exception as exc:  # noqa: BLE001
                blob = f"(read error: {exc!r})"
            previews.append(f"--- {rel} ---\n{blob}")

        return (
            f"## TASK: {inputs.task_dir.name}\n\n"
            f"## instruction.md\n{inputs.instruction_text or '(absent)'}\n\n"
            f"## data/ inventory\n{listing}\n\n"
            f"## text file previews\n\n" + "\n\n".join(previews) + "\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

class GithubScreener(_SourceScreener):
    layer_name = "source_screener_github"
    source_type = "github"
    prompt_filename = "github.md"

    def build_user_message(self, inputs: TaskInputs) -> str:
        # Find the source_url.{md,txt} file.
        url_text = "(source_url file not found)"
        for rel in inputs.data_inventory:
            name = Path(rel).name
            if name in ("source_url.md", "source_url.txt"):
                url_text = ( inputs.task_dir / rel).read_text(
                    encoding="utf-8", errors="replace"
                )[:5_000]
                break

        return (
            f"## TASK: {inputs.task_dir.name}\n\n"
            f"## instruction.md\n{inputs.instruction_text or '(absent)'}\n\n"
            f"## source_url\n{url_text}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )

class ExpertScreener(_SourceScreener):
    layer_name = "source_screener_expert"
    source_type = "expert"
    prompt_filename = "expert.md"

    def build_user_message(self, inputs: TaskInputs) -> str:
        problem_text = "(data/problem.md absent)"
        problem_path = inputs.task_dir / "data" / "problem.md"
        if problem_path.is_file():
            problem_text = problem_path.read_text(encoding="utf-8", errors="replace")[:20_000]

        listing_lines = []
        for rel in inputs.data_inventory:
            if Path(rel).name == "problem.md":
                continue
            full =  inputs.task_dir / rel
            size = full.stat().st_size if full.is_file() else -1
            listing_lines.append(f"  - {rel}  ({size} bytes)")
        listing = "\n".join(listing_lines) or "  (no other data files)"

        return (
            f"## TASK: {inputs.task_dir.name}\n\n"
            f"## instruction.md\n{inputs.instruction_text or '(absent)'}\n\n"
            f"## browsing_sources.md\n{inputs.browsing_sources_text or '(absent)'}\n\n"
            f"## data/problem.md\n{problem_text}\n\n"
            f"## other data/ files\n{listing}\n\n"
            "Now produce the JSON output as specified in the system prompt."
        )
