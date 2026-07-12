"""Corpus-wide layers: checks that span all task definitions at once.

They need the whole corpus (ctx.corpus, a list of TaskBundles), not one task, so
they run in the corpus stage. Invoked via: qceval corpus --tasks-root <dir>.
"""
from __future__ import annotations

import hashlib

from qceval.context import Context
from qceval.registry import layer
from qceval.result import CheckResult, checks, skip


def _hash(s: str | None) -> str:
    return hashlib.sha256((s or "").encode("utf-8", "ignore")).hexdigest()[:16]


def _papers_fingerprint(t) -> str | None:
    """A fingerprint of the task's input papers: sorted (name, size) of the PDFs under
    environment/data/. Catches two tasks built on the identical paper set.

    Recursive: a task may organise its corpus as environment/data/papers/*.pdf, and the
    non-recursive glob saw none of those, so two such tasks never compared as duplicates.
    """
    pdfs = sorted((p.name, p.stat().st_size) for p in t.files("environment/data/**/*.pdf"))
    return _hash(repr(pdfs)) if pdfs else None


@layer(phase="corpus", blocking=True)
def dup_task_detect(ctx: Context):
    """No two tasks share a task_id, or an identical instruction / input papers / task.toml."""
    corpus = ctx.corpus or []
    if len(corpus) < 2:
        return skip("need ≥2 tasks to compare")

    by_id: dict[str, list[str]] = {}
    by_instr: dict[str, list[str]] = {}
    by_papers: dict[str, list[str]] = {}
    by_toml: dict[str, list[str]] = {}
    missing_id: list[str] = []
    for t in corpus:
        name = t.dir.name
        tid = (t.toml.get("metadata", {}) or {}).get("task_id") or t.toml.get("task_id")
        if tid:
            by_id.setdefault(str(tid), []).append(name)
        else:
            missing_id.append(name)
        if t.instruction:
            by_instr.setdefault(_hash(t.instruction), []).append(name)
        papers = _papers_fingerprint(t)
        if papers:
            by_papers.setdefault(papers, []).append(name)
        if t.toml_text:
            by_toml.setdefault(_hash(t.toml_text), []).append(name)

    items: list[CheckResult] = []
    id_collisions = {k: v for k, v in by_id.items() if len(v) > 1}
    items.append(CheckResult(
        "unique_task_ids", (not id_collisions) and (not missing_id), severity="critical",
        detail=(f"collisions: {id_collisions}" if id_collisions else "")
               + (f" missing task_id: {missing_id}" if missing_id else "")
               or f"{len(by_id)} unique ids",
        fix="every task needs a unique task_id"))
    instr_dupes = {k: v for k, v in by_instr.items() if len(v) > 1}
    items.append(CheckResult(
        "unique_instructions", not instr_dupes,
        detail=f"identical instruction.md: {list(instr_dupes.values())}" if instr_dupes else "all distinct",
        fix="duplicate task: remove or differentiate"))
    paper_dupes = {k: v for k, v in by_papers.items() if len(v) > 1}
    items.append(CheckResult(
        "unique_input_papers", not paper_dupes,
        detail=f"identical input papers: {list(paper_dupes.values())}" if paper_dupes else "all distinct",
        fix="two tasks share the same source papers: likely a duplicate"))
    toml_dupes = {k: v for k, v in by_toml.items() if len(v) > 1}
    items.append(CheckResult(
        "unique_task_toml", not toml_dupes,
        detail=f"identical task.toml: {list(toml_dupes.values())}" if toml_dupes else "all distinct",
        fix="duplicate task.toml: likely a copy-paste task"))
    return checks(items, notes=f"compared {len(corpus)} tasks")
