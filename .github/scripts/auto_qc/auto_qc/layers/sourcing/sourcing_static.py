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
            )
        return CheckResult(
            name="path_length_within_fs_limits",
            passed=True,
            detail=f"{len(inputs.data_inventory)} paths within limits",
        )
