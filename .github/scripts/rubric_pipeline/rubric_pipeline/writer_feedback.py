"""Generate a writer-facing markdown summary of what the refinement pipeline
had to do to the draft rubric. The goal is feedback the writer can use to
draft a cleaner rubric next time — counts + patterns + concrete examples,
not raw stage stats.

Called by orchestrator AFTER the calibrate stage completes."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .models import RubricItem


# Each entry maps stage name -> (writer-facing label, why-it-matters note).
# Only stages whose firing has a clear actionable lesson for the writer are listed.
_STAGE_LESSONS: dict[str, tuple[str, str]] = {
    "destack": (
        "Items split into atoms",
        "Your draft bundled multiple checks per item. Aim for one clearly-stated "
        "property per rubric item — the judge can score atoms reliably, not "
        "compound \"X and Y and Z\" statements.",
    ),
    "destack_fixup": (
        "Atom descriptions rewritten",
        "After splitting, some atom descriptions still referenced sibling content. "
        "When you write multi-check items, each part needs its own description, not "
        "a copy of the parent.",
    ),
    "destack_collapse": (
        "Over-decomposed atoms merged",
        "Some items were split too finely (e.g. one item per file when all three "
        "tested the same behavior). Group items that share a single underlying "
        "check.",
    ),
    "validity": (
        "Items dropped as unverifiable against the golden",
        "These items couldn't be checked against the expert solution. Either the "
        "criterion was mis-stated or it tested something the golden doesn't "
        "demonstrate.",
    ),
    "golden_recheck": (
        "Items restored after second-pass review",
        "First-pass validity dropped these in error. Net-zero impact on the writer "
        "but worth knowing the first-pass judge was wrong.",
    ),
    "graderability": (
        "Items rewritten or dropped as ungradeable",
        "These items couldn't be scored even with the full golden + agent submission "
        "available. Rewrite criteria as clear, gradeable properties; avoid \"the "
        "report is comprehensive\"-style vagueness.",
    ),
    "dedup": (
        "Near-duplicate items removed",
        "Multiple items tested the same property. Consolidate redundant criteria "
        "before submitting — it inflates rubric size without adding signal.",
    ),
    "overfit_check": (
        "Items rewritten or dropped as overfitting one approach",
        "These items prescribed a specific implementation choice when multiple "
        "valid approaches exist. Phrase criteria around observable outcomes, not "
        "specific methods.",
    ),
    "artifact_grounding": (
        "Items flagged as referencing artifacts the agent can't see",
        "Each flagged item names a value/path/identifier with no source the agent "
        "could derive it from. Either remove the specific reference or add it to "
        "instruction.md / data/.",
    ),
    "golden_prune": (
        "Items dropped because the golden couldn't satisfy them",
        "The expert's reference solution failed these checks. If the golden can't "
        "pass, no compliant agent will. The criterion is mis-stated, contradicts "
        "the spec, or asks for something the golden doesn't provide.",
    ),
    "alignment_polish": (
        "Item titles or check_prompts polished",
        "Original wording was clear but improvable. Tighten titles to single-clause "
        "statements; make check_prompts spell out the pass condition without "
        "ambiguity.",
    ),
    "contradiction_check": (
        "Pairs of items flagged as conflicting",
        "Two items demanded incompatible things on the same artifact. Audit your "
        "draft for criteria that mutually exclude each other.",
    ),
    "contradiction_resolve": (
        "Conflicting items rewritten or merged",
        "Pipeline resolved the conflicts surfaced by contradiction_check. Review "
        "the diff to see which rewrites you'd have preferred.",
    ),
}


def _count_change(stats: dict[str, Any]) -> int:
    """Many stages record `input`/`output` counts; return |delta| or 0."""
    inp = stats.get("input")
    out = stats.get("output")
    if isinstance(inp, int) and isinstance(out, int):
        return abs(inp - out)
    return 0


def _weight_histogram(items: list[RubricItem]) -> dict[int, int]:
    return dict(Counter(it.weight for it in items))


def _format_weight_dist(hist: dict[int, int]) -> str:
    if not hist:
        return "(no items)"
    return "  ".join(f"{w}: {hist[w]}" for w in sorted(hist))


def _changed_item_count(
    initial: list[RubricItem], final: list[RubricItem]
) -> tuple[int, int, int]:
    """Returns (kept_unchanged, modified, dropped). Tracks by origin_id when set."""
    initial_by_origin = {it.origin_id or it.id: it for it in initial}
    final_origins = {it.origin_id or it.id for it in final}

    dropped = sum(1 for oid in initial_by_origin if oid not in final_origins)

    modified = 0
    unchanged = 0
    for it in final:
        oid = it.origin_id or it.id
        orig = initial_by_origin.get(oid)
        if orig is None:
            continue  # new atom; counted in transformations elsewhere
        if (
            orig.criterion != it.criterion
            or orig.description != it.description
            or orig.weight != it.weight
            or orig.category != it.category
        ):
            modified += 1
        else:
            unchanged += 1
    return unchanged, modified, dropped


def generate(
    initial: list[RubricItem],
    final: list[RubricItem],
    stage_stats: dict[str, dict[str, Any]],
    out_dir: Path,
) -> Path:
    """Render writer_feedback.md from pipeline outputs. Returns the path."""
    lines: list[str] = []
    lines.append("# Rubric Refinement — Writer Feedback")
    lines.append("")
    lines.append(
        "The refinement pipeline rewrote your draft rubric into the version that "
        "actually grades agents. Below: what it had to fix, with concrete counts "
        "and what each pattern tells you about your draft. Use this to write a "
        "cleaner rubric next time — the pipeline still runs either way, but each "
        "round-trip costs LLM tokens and human review time."
    )
    lines.append("")

    # Headline numbers
    lines.append("## Headline")
    lines.append("")
    n0, n1 = len(initial), len(final)
    delta = n1 - n0
    delta_str = "" if delta == 0 else (f" (+{delta})" if delta > 0 else f" ({delta})")
    lines.append(f"- Items: **{n0} → {n1}{delta_str}**")
    unchanged, modified, dropped = _changed_item_count(initial, final)
    lines.append(
        f"- Of your original {n0}: **{unchanged} kept as-written**, "
        f"**{modified} modified**, **{dropped} dropped**"
    )
    cats_initial = {it.category for it in initial if it.category}
    cats_final = {it.category for it in final if it.category}
    lines.append(
        f"- Categories used: {len(cats_initial)} → {len(cats_final)}"
        + (f" (added: {', '.join(sorted(cats_final - cats_initial))})"
           if cats_final - cats_initial else "")
    )
    w0 = _weight_histogram(initial)
    w1 = _weight_histogram(final)
    lines.append(f"- Weight distribution before: {_format_weight_dist(w0)}")
    lines.append(f"- Weight distribution after:  {_format_weight_dist(w1)}")
    lines.append("")

    # What changed and why it matters
    lines.append("## What the pipeline had to fix")
    lines.append("")

    any_fired = False
    for stage_name, (label, lesson) in _STAGE_LESSONS.items():
        stats = stage_stats.get(stage_name) or {}
        if not stats:
            continue
        change = _count_change(stats)
        # Some stages don't have input/output counts; check stage-specific keys.
        if change == 0:
            for key in ("dropped", "merged", "rewritten", "flagged", "restored",
                        "splits", "collapses", "polished"):
                if key in stats and isinstance(stats[key], int) and stats[key] > 0:
                    change = stats[key]
                    break
        if change == 0:
            continue
        any_fired = True
        lines.append(f"### {label} — {change}")
        lines.append("")
        lines.append(lesson)
        lines.append("")
        lines.append(
            f"<sub>Stage: `{stage_name}` · "
            f"see `{stage_name}_audit.json` for per-item detail when present.</sub>"
        )
        lines.append("")

    if not any_fired:
        lines.append(
            "_The pipeline ran without making substantive structural changes. "
            "Either your draft was already clean, or all changes happened in "
            "stages whose effects aren't surfaced by this summary (check "
            "`run.log` for the full per-stage stats)._"
        )
        lines.append("")

    # Patterns worth fixing in future drafts
    lines.append("## Patterns to watch in future drafts")
    lines.append("")
    pattern_bullets: list[str] = []

    # Weight uniformity
    if len(w0) == 1:
        only_w = next(iter(w0))
        pattern_bullets.append(
            f"All your items had the same weight ({only_w}). Vary weights "
            f"(1-5) based on relative importance — the rubric pipeline had to "
            f"rebalance them programmatically."
        )

    def _plural(n: int, singular: str, plural: str | None = None) -> str:
        return f"{n} {singular if n == 1 else (plural or singular + 's')}"

    # Heavy dedup
    dedup_dropped = _count_change(stage_stats.get("dedup") or {})
    if dedup_dropped >= 3:
        pattern_bullets.append(
            f"{_plural(dedup_dropped, 'item was', 'items were')} removed as duplicates. "
            f"Review for redundancy before submitting — multiple items testing the same "
            f"property doesn't add discrimination."
        )

    # Heavy destacking
    destack_change = _count_change(stage_stats.get("destack") or {})
    if destack_change >= 5:
        pattern_bullets.append(
            f"{_plural(destack_change, 'item', 'items')} needed splitting into atoms — your draft "
            f"bundled too many checks per item. Aim for one clear property per "
            f"item."
        )

    # Golden prune fires = mis-stated criteria
    golden_pruned = _count_change(stage_stats.get("golden_prune") or {})
    if golden_pruned >= 1:
        pattern_bullets.append(
            f"{_plural(golden_pruned, 'item was', 'items were')} dropped because the expert "
            f"solution itself couldn't satisfy them. This is the highest-priority "
            f"signal — fix these criteria in the source rubric, since they "
            f"would reject every compliant agent."
        )

    # Validity drops without recheck restores = items the pipeline gave up on
    val_dropped = _count_change(stage_stats.get("validity") or {})
    val_restored = _count_change(stage_stats.get("golden_recheck") or {})
    net_val_dropped = max(0, val_dropped - val_restored)
    if net_val_dropped >= 2:
        pattern_bullets.append(
            f"{_plural(net_val_dropped, 'item was', 'items were')} unverifiable against the "
            f"golden (survived recheck). These criteria can't be tested with what the "
            f"golden produces — either rewrite to reference observable golden "
            f"outputs, or remove them."
        )

    if pattern_bullets:
        for b in pattern_bullets:
            lines.append(f"- {b}")
    else:
        lines.append(
            "_No high-signal patterns flagged this run._"
        )
    lines.append("")

    # Where to look next
    lines.append("## Where to dig deeper")
    lines.append("")
    lines.append(
        "- `rubric.final.json` — the refined rubric the judge actually uses\n"
        "- `rubric.after_<stage>.json` — checkpoint after each stage (diff with "
        "your `tests/rubric.json` for a full picture of what changed)\n"
        "- `<stage>_audit.json` — per-item decisions for stages with audits "
        "(overfit_check, alignment_polish, contradiction_*, etc.)\n"
        "- `calibrate_analysis.json` — final weight assignment + drop-to-band "
        "decisions"
    )
    lines.append("")

    path = out_dir / "writer_feedback.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
