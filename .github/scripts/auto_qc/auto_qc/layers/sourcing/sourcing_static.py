from __future__ import annotations

import os
from pathlib import Path

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"})

_MAX_PATH_CHARS = 240
_MAX_COMPONENT_CHARS = 200

class SourcingStatic(ProgrammaticLayer):
    layer_name = "sourcing_static"
    stage = "sourcing"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({"pdfs_not_corrupted"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.data_inventory:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="data/ absent or empty",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        checks: list[CheckResult] = []
        checks.append(self._check_pdfs(inputs))
        checks.append(self._check_images(inputs))
        checks.append(self._check_path_lengths(inputs))
        return checks

    def _check_pdfs(self, inputs: TaskInputs) -> CheckResult:
        pdfs = [
            inputs.task_dir / p
            for p in inputs.data_inventory
            if p.lower().endswith(".pdf")
        ]
        if not pdfs:
            return CheckResult(
                name="pdfs_not_corrupted",
                passed=True,
                detail="no PDFs under data/",
            )
        try:
            import pymupdf  # type: ignore
        except ImportError:
            return CheckResult(
                name="pdfs_not_corrupted",
                passed=False,
                detail="pymupdf not installed; cannot verify PDF integrity",
                fix=(
                    "Install pymupdf in the auto_qc environment: `pip install pymupdf`. "
                    "This is a QC-runner dependency, not a task dependency — add it to "
                    "the auto_qc pyproject.toml (or equivalent requirements file) so the "
                    "CI runner has it available."
                ),
            )
        errors: list[str] = []
        for pdf in pdfs:
            try:
                doc = pymupdf.open(pdf)
                page_count = len(doc)
                # touch each page to surface mid-file corruption
                for i in range(min(page_count, 5)):
                    doc.load_page(i).get_text()
                doc.close()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{pdf.name}: {exc!r}")
        if errors:
            return CheckResult(
                name="pdfs_not_corrupted",
                passed=False,
                detail=f"{len(errors)} of {len(pdfs)} PDFs unreadable",
                expanded="\n".join(errors),
                fix=(
                    "Replace the corrupted PDF(s) listed above with valid copies. "
                    "Download a fresh copy from the original source, or re-export from the source document. "
                    "Verify locally with `python -c \"import pymupdf; pymupdf.open('<path>')\"` before re-uploading."
                ),
            )
        return CheckResult(
            name="pdfs_not_corrupted",
            passed=True,
            detail=f"{len(pdfs)} PDFs parsed",
        )

    def _check_images(self, inputs: TaskInputs) -> CheckResult:
        images = [
            inputs.task_dir / p
            for p in inputs.data_inventory
            if Path(p).suffix.lower() in _IMAGE_SUFFIXES
        ]
        if not images:
            return CheckResult(
                name="images_in_data_openable",
                passed=True,
                detail="no images under data/",
            )
        try:
            from PIL import Image  # type: ignore
        except ImportError:
            return CheckResult(
                name="images_in_data_openable",
                passed=False,
                detail="Pillow not installed; cannot verify image openability",
                fix=(
                    "Install Pillow in the auto_qc environment: `pip install Pillow`. "
                    "This is a QC-runner dependency, not a task dependency — add it to "
                    "the auto_qc pyproject.toml (or equivalent requirements file) so the "
                    "CI runner has it available."
                ),
            )
        errors: list[str] = []
        for img in images:
            try:
                with Image.open(img) as im:
                    im.verify()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{img.name}: {exc!r}")
        if errors:
            return CheckResult(
                name="images_in_data_openable",
                passed=False,
                detail=f"{len(errors)} of {len(images)} images unreadable",
                expanded="\n".join(errors),
                fix=(
                    "Replace the corrupted image(s) listed above with valid copies. "
                    "Re-export or re-download the original source image, then verify locally with "
                    "`python -c \"from PIL import Image; Image.open('<path>').verify()\"` before re-uploading."
                ),
            )
        return CheckResult(
            name="images_in_data_openable",
            passed=True,
            detail=f"{len(images)} images opened",
        )

    def _check_path_lengths(self, inputs: TaskInputs) -> CheckResult:
        over_total: list[str] = []
        over_component: list[str] = []
        for rel in inputs.data_inventory:
            full = str(inputs.task_dir / rel)
            if len(full) > _MAX_PATH_CHARS:
                over_total.append(f"{full} ({len(full)} chars)")
            for part in Path(rel).parts:
                if len(part) > _MAX_COMPONENT_CHARS:
                    over_component.append(f"{rel}: '{part}' ({len(part)} chars)")
        problems = over_total + over_component
        if problems:
            return CheckResult(
                name="path_length_within_fs_limits",
                passed=False,
                detail=(
                    f"{len(over_total)} paths over {_MAX_PATH_CHARS} chars, "
                    f"{len(over_component)} components over {_MAX_COMPONENT_CHARS} chars"
                ),
                expanded="\n".join(problems[:20]),
                fix=(
                    f"Rename the data file(s) or directories listed above so that no single path "
                    f"component exceeds {_MAX_COMPONENT_CHARS} characters and full absolute paths "
                    f"stay under {_MAX_PATH_CHARS} characters. "
                    "Very long filenames cause silent failures on some filesystems inside the container. "
                    "Use short, descriptive names (e.g. `paper_2024.pdf` instead of a full title)."
                ),
            )
        return CheckResult(
            name="path_length_within_fs_limits",
            passed=True,
            detail=f"{len(inputs.data_inventory)} paths within limits",
        )
