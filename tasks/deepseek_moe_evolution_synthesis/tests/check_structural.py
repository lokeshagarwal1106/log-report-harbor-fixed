#!/usr/bin/env python3
"""Structural checks for DATASCI-CODE-2026-019 — DeepSeek MoE Evolution Synthesis.

Folded into the programmatic-scoring weight per agentic-scicode-instructions_v3
section "tests/check_structural.py (folded into programmatic scoring)".

Verifies structural / format / word-count gates that are deterministic and do
not require LLM judgment:

  1. Required artifacts exist at /home/agent/results/.
  2. answer.json has the exact paper, hyperparameter, computed-metric, and
     evidence schema.
  3. report.md word count (body, excluding ## References and fenced code) >= 2500.
  4. >= 10 distinct (author, year) inline citations.
  5. Six required section headings appear in correct order, with ## References last.
  6. Each of the six body sections contains at least one inline citation.

Returns a JSON result with `score` in [0, 1] derived from the weighted sub-checks.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REQUIRED_ARTIFACTS = (
    "report.md",
    "answer.json",
    "figures/methodology_comparison.png",
    "figures/finding_map.png",
    "code/solve.py",
)

ANSWER_KEYS = (
    "paper_id",
    "year",
    "arxiv_id",
    "total_params_b",
    "active_params_b",
    "moe_routed_experts",
    "moe_shared_experts",
    "moe_top_k",
    "load_balancing",
    "attention_design",
    "training_precision",
    "context_length_k",
)

HYPERPARAMETER_KEYS = (
    "v2_kv_compression_dim_d_c",
    "v2_expert_balance_alpha_2",
    "v3_bias_update_rate_gamma",
    "v4_attention_branch1_compression_rate_m",
    "v4_attention_branch2_compression_rate_m_prime",
    "v4_residual_projection_iterations_t_max",
)

COMPUTED_METRIC_KEYS = (
    "v3_to_v4_total_param_growth_ratio",
    "v3_to_v4_active_param_growth_ratio",
    "v4_pro_flops_ratio_vs_v3_2_at_1m",
    "v4_pro_kv_cache_ratio_vs_v3_2_at_1m",
    "v4_pro_kv_cache_non_rope_fp8_bytes",
    "v4_pro_kv_cache_rope_bf16_bytes",
    "v4_pro_kv_cache_bytes_per_entry",
    "v4_pro_branch1_entries_per_1m_tokens",
    "v4_pro_branch2_entries_per_1m_tokens",
    "v3_attention_bf16_bytes_per_entry",
)

EVIDENCE_KEYS = (
    "v2_mla_cache_formula",
    "v2_balance_loss_weights",
    "v3_bias_update_schedule",
    "v3_sequence_wise_loss",
    "v4_routing_activation_and_regularizer",
    "v4_attention_compression_rates",
    "v4_mixed_kv_precision",
    "v4_overlap_bound",
    "v4_mhc_projection",
    "v4_fp4_qat_scope",
    "v4_context_length_locator",
    "v4_training_length_schedule",
)

EVIDENCE_ITEM_KEYS = ("source", "locator", "claim", "value")

TOP_LEVEL_KEYS = ("papers", "hyperparameters", "computed_metrics", "evidence")

REQUIRED_SECTIONS = (
    "Scope",
    "Methods Across Sources",
    "Findings",
    "Disagreements",
    "Gaps",
    "Future Work",
)

PARENTHETICAL_REGEX = re.compile(r"\(([^()]+)\)")
SINGLE_CITE_REGEX = re.compile(
    r"([A-Z][A-Za-z\-]+(?:\s+et al\.)?),\s*(\d{4}[a-z]?)"
)


def _extract_citations(text: str) -> list[tuple[str, str]]:
    """Return all (author, year) citation tuples found inside parentheticals.

    Handles single-citation parentheticals like ``(DeepSeek-AI, 2024c)`` as
    well as multi-citation parentheticals like
    ``(Shazeer et al., 2017; Lepikhin et al., 2021; Fedus et al., 2022)``.
    """
    cites: list[tuple[str, str]] = []
    for paren in PARENTHETICAL_REGEX.findall(text):
        for author, year in SINGLE_CITE_REGEX.findall(paren):
            cites.append((author, year))
    return cites


# Back-compat alias used by callers that previously used CITATION_REGEX.findall.
class _CitationRegexProxy:
    @staticmethod
    def findall(text: str) -> list[tuple[str, str]]:
        return _extract_citations(text)


CITATION_REGEX = _CitationRegexProxy()


def _strip_code_blocks_and_references(text: str) -> str:
    """Drop fenced code blocks and the entire ## References section before counting words.

    Uses a line-anchored regex so an inline mention like "the `## References` section"
    inside body prose does not accidentally truncate the count.
    """
    body = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    m = re.search(r"^##\s+References\b.*$", body, flags=re.MULTILINE)
    if m:
        body = body[: m.start()]
    return body


_NUMERIC_HEADING_PREFIX = re.compile(r"^\s*\d+[.)]\s+")


def _strip_heading_prefix(heading: str) -> str:
    """Remove an optional `N. ` or `N) ` numeric prefix from a heading."""
    return _NUMERIC_HEADING_PREFIX.sub("", heading.strip())


def _section_at(level2_heading: str, text: str) -> str:
    """Return the body of the level-2 section whose heading starts with `level2_heading`.

    Tolerates an optional numeric prefix on the heading (e.g. ``## 1. Scope``,
    ``## 3) Findings``) — the heading needs only to start with the canonical
    section name once the prefix is stripped.
    """
    pattern = (
        rf"^##\s+(?:\d+[.)]\s+)?{re.escape(level2_heading)}.*?$"
        r"([\s\S]*?)(?=^##\s+|\Z)"
    )
    m = re.search(pattern, text, flags=re.MULTILINE)
    return m.group(1) if m else ""


def check_artifacts(output_dir: Path) -> tuple[list, float]:
    """Required-files check; total weight 0.30 (4 artifacts x 0.075)."""
    checks = []
    score = 0.0
    per_artifact = 0.30 / len(REQUIRED_ARTIFACTS)
    for rel_path in REQUIRED_ARTIFACTS:
        ok = (output_dir / rel_path).is_file()
        checks.append({"name": f"artifact exists: {rel_path}", "pass": ok})
        if ok:
            score += per_artifact
    return checks, score


def check_answer_schema(output_dir: Path) -> tuple[list, float]:
    checks = []
    score = 0.0
    answer_path = output_dir / "answer.json"
    if not answer_path.is_file():
        checks.append({"name": "answer.json present for schema check", "pass": False})
        return checks, score
    try:
        data = json.loads(answer_path.read_text())
    except Exception as exc:
        checks.append({"name": "answer.json parses as JSON", "pass": False, "error": str(exc)})
        return checks, score

    checks.append({"name": "answer.json parses as JSON", "pass": True})
    score += 0.04

    missing_top = [k for k in TOP_LEVEL_KEYS if k not in data]
    extra_top = [k for k in data if k not in TOP_LEVEL_KEYS]
    ok_exact_top = not missing_top and not extra_top
    checks.append({
        "name": f"answer.json has exactly top-level keys {list(TOP_LEVEL_KEYS)}",
        "pass": ok_exact_top,
        "missing": missing_top,
        "extra": extra_top,
    })
    if ok_exact_top:
        score += 0.04

    papers = data.get("papers")
    ok_top_level = isinstance(papers, list) and len(papers) == 3
    checks.append({"name": "answer.json.papers is a 3-element list", "pass": ok_top_level})
    if not ok_top_level:
        return checks, score
    score += 0.03

    # Each paper entry has all 12 keys with non-empty values.
    # Schema sub-total: parse 0.04 + exact top-level 0.04 + papers list 0.03
    # + per-paper 0.03 + hyperparameters 0.02 + metrics 0.02 + evidence 0.02
    # = 0.20.
    per_entry = 0.03 / 3.0
    for idx, entry in enumerate(papers):
        if isinstance(entry, dict):
            missing = [k for k in ANSWER_KEYS if k not in entry]
            extra = [k for k in entry if k not in ANSWER_KEYS]
        else:
            missing = list(ANSWER_KEYS)
            extra = []
        ok = isinstance(entry, dict) and not missing and not extra
        checks.append({
            "name": f"papers[{idx}] has exactly {len(ANSWER_KEYS)} required keys",
            "pass": ok,
            "missing": missing,
            "extra": extra,
        })
        if ok:
            score += per_entry

    hyperparameters = data.get("hyperparameters")
    missing_hp = []
    if isinstance(hyperparameters, dict):
        missing_hp = [k for k in HYPERPARAMETER_KEYS if k not in hyperparameters]
    ok_hp = isinstance(hyperparameters, dict) and not missing_hp
    checks.append({
        "name": f"answer.json.hyperparameters has all {len(HYPERPARAMETER_KEYS)} required keys",
        "pass": ok_hp,
        "missing": missing_hp,
    })
    if ok_hp:
        score += 0.02

    computed_metrics = data.get("computed_metrics")
    missing_metrics = []
    if isinstance(computed_metrics, dict):
        missing_metrics = [k for k in COMPUTED_METRIC_KEYS if k not in computed_metrics]
    ok_metrics = isinstance(computed_metrics, dict) and not missing_metrics
    checks.append({
        "name": f"answer.json.computed_metrics has all {len(COMPUTED_METRIC_KEYS)} required keys",
        "pass": ok_metrics,
        "missing": missing_metrics,
    })
    if ok_metrics:
        score += 0.02

    evidence = data.get("evidence")
    missing_evidence = []
    bad_evidence_items = []
    if isinstance(evidence, dict):
        missing_evidence = [k for k in EVIDENCE_KEYS if k not in evidence]
        extra_evidence = [k for k in evidence if k not in EVIDENCE_KEYS]
        for key in EVIDENCE_KEYS:
            item = evidence.get(key)
            if not isinstance(item, dict) or sorted(item.keys()) != sorted(EVIDENCE_ITEM_KEYS):
                bad_evidence_items.append(key)
    else:
        extra_evidence = []
    ok_evidence = (
        isinstance(evidence, dict)
        and not missing_evidence
        and not extra_evidence
        and not bad_evidence_items
    )
    checks.append({
        "name": f"answer.json.evidence has all {len(EVIDENCE_KEYS)} evidence records with source/locator/claim/value",
        "pass": ok_evidence,
        "missing": missing_evidence,
        "extra": extra_evidence,
        "bad_items": bad_evidence_items,
    })
    if ok_evidence:
        score += 0.02
    return checks, score


def check_report_structure(output_dir: Path) -> tuple[list, float]:
    checks = []
    score = 0.0
    report_path = output_dir / "report.md"
    if not report_path.is_file():
        checks.append({"name": "report.md present for structure check", "pass": False})
        return checks, score
    text = report_path.read_text()

    # Section ordering: each required heading must appear and be in correct order.
    # Numeric prefixes (e.g. "## 1. Scope", "## 3) Findings") are tolerated.
    headings_in_order = re.findall(r"^##\s+([^\n]+)$", text, flags=re.MULTILINE)
    cleaned_headings = [_strip_heading_prefix(h) for h in headings_in_order]
    found = []
    for required in REQUIRED_SECTIONS:
        for idx, ch in enumerate(cleaned_headings):
            if ch.lower().startswith(required.lower()):
                found.append((required, idx))
                break
        else:
            found.append((required, -1))

    indices = [i for _, i in found]
    all_present = all(i >= 0 for i in indices)
    in_order = all_present and indices == sorted(indices)
    checks.append({
        "name": f"six required sections present in order: {[r for r,_ in found]}",
        "pass": in_order,
        "indices": indices,
    })
    if in_order:
        score += 0.15

    # ## References must follow Future Work.
    refs_idx = next(
        (idx for idx, ch in enumerate(cleaned_headings) if ch.lower().startswith("references")),
        -1,
    )
    last_required_idx = max(indices) if all_present else -1
    refs_after = refs_idx > last_required_idx >= 0
    checks.append({"name": "## References appears after Future Work", "pass": refs_after})
    if refs_after:
        score += 0.05

    # Word count (body only, excluding ## References and fenced code blocks).
    body = _strip_code_blocks_and_references(text)
    word_count = len(body.split())
    ok_words = word_count >= 2500
    checks.append({
        "name": f"report body word count >= 2500 (actual: {word_count})",
        "pass": ok_words,
    })
    if ok_words:
        score += 0.10

    # Citation density: at least 10 distinct (author, year) tuples.
    citations = sorted(set(CITATION_REGEX.findall(text)))
    ok_cites = len(citations) >= 10
    checks.append({
        "name": f"distinct (author, year) citations >= 10 (actual: {len(citations)})",
        "pass": ok_cites,
        "citations": citations,
    })
    if ok_cites:
        score += 0.10

    # Each required section has >= 1 citation.
    # Section-citation sub-total: 0.15 (split equally across the six sections).
    per_section_credit = 0.15 / len(REQUIRED_SECTIONS)
    for required in REQUIRED_SECTIONS:
        section_body = _section_at(required, text)
        n = len(CITATION_REGEX.findall(section_body))
        ok = n >= 1
        checks.append({
            "name": f"section '{required}' has >= 1 citation (actual: {n})",
            "pass": ok,
        })
        if ok:
            score += per_section_credit

    return checks, score


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, help="Path to /home/agent/results/")
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    output_dir = Path(args.output)
    artifact_checks, artifact_score = check_artifacts(output_dir)
    schema_checks, schema_score = check_answer_schema(output_dir)
    structure_checks, structure_score = check_report_structure(output_dir)

    total = artifact_score + schema_score + structure_score
    result = {
        "score": min(total, 1.0),
        "artifact_checks": artifact_checks,
        "schema_checks": schema_checks,
        "structure_checks": structure_checks,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"Structural score: {result['score']:.2f}")


if __name__ == "__main__":
    main()
