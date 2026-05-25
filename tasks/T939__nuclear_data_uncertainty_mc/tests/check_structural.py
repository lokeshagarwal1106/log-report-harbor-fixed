#!/usr/bin/env python3
"""Structural checks for PHYS-LIT-2026-002 — Nuclear-Data Error Budget Synthesis.

Deterministic structural / format / word-count gates (no LLM judgment):

  1. Required artifacts exist at /home/agent/results/.
  2. answer.json has the exact papers / computed_metrics / evidence schema, including
     the prompt-declared character limits for papers[*] summary fields.
  3. report.md body word count (excluding ## References and fenced code) >= 2000.
  4. >= 8 distinct (author, year) inline citations.
  5. Six required section headings appear in order, with ## References last.
  6. Each of the six body sections contains at least one inline citation.
  7. Findings contains at least three display equations and three explicit
     formula/substitution/result calculations.

Returns JSON with `score` in [0, 1] from the weighted sub-checks (sums to 1.0).
The outer test.sh folds this 50/50 with check_programmatic.py.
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
    "figures/error_budget_map.png",
)
N_ARTIFACTS = len(REQUIRED_ARTIFACTS) + 1  # + "code/ contains a .py"

PAPER_KEYS = (
    "paper_id",
    "authors_year",
    "identifier",
    "error_budget",
    "mechanism",
    "single_calc_or_efficiency",
    "degradation_regime",
    "headline_pcm",
)

PAPER_FIELD_LIMITS = {
    "error_budget": 80,
    "mechanism": 120,
    "single_calc_or_efficiency": 160,
    "degradation_regime": 120,
    "headline_pcm": 80,
}

COMPUTED_METRIC_KEYS = (
    "analytic_nubar_nd_uncertainty_pcm",
    "analytic_combined_nd_uncertainty_pcm",
    "spherical_combined_nd_uncertainty_pcm",
    "combined_quadrature_sum_pcm",
    "combined_quadrature_discrepancy_pcm",
    "vver_keff_library_shift_mean_pcm",
    "vver_keff_library_shift_max_pcm",
    "vver_compression_speedup",
    "epr_compression_speedup",
    "plus7_boron_exact_pt_error_pcm",
    "plus7_boron_firstorder_error_pcm",
    "plus7_boron_sweep_speedup",
    "nd_uncertainty_to_keff_shift_ratio",
    "exact_to_firstorder_perturbation_error_ratio",
)

EVIDENCE_KEYS = (
    "paper1_governing_relation",
    "paper1_estimator",
    "paper1_headline_uncertainty",
    "paper1_consistency_check",
    "paper1_degradation_regime",
    "paper1_cost",
    "paper2_headline_error",
    "paper2_efficiency",
    "paper2_method_scope",
    "paper3_governing_equation",
    "paper3_accuracy_result",
    "paper3_cost",
)

EVIDENCE_ITEM_KEYS = ("source", "locator", "claim", "value")
TOP_LEVEL_KEYS = ("papers", "computed_metrics", "evidence")

REQUIRED_SECTIONS = (
    "Scope",
    "Methods Across Sources",
    "Findings",
    "Disagreements",
    "Gaps",
    "Future Work",
)

MIN_WORDS = 2000
MIN_CITATIONS = 8

PARENTHETICAL_REGEX = re.compile(r"\(([^()]+)\)")
SINGLE_CITE_REGEX = re.compile(r"([A-Z][A-Za-z\-]+(?:\s+et al\.)?),\s*(\d{4}[a-z]?)")
_NUMERIC_HEADING_PREFIX = re.compile(r"^\s*\d+[.)]\s+")


def _extract_citations(text: str) -> list:
    cites = []
    for paren in PARENTHETICAL_REGEX.findall(text):
        for author, year in SINGLE_CITE_REGEX.findall(paren):
            cites.append((author, year))
    return cites


def _strip_code_blocks_and_references(text: str) -> str:
    body = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    m = re.search(r"^##\s+References\b.*$", body, flags=re.MULTILINE)
    if m:
        body = body[: m.start()]
    return body


def _strip_heading_prefix(heading: str) -> str:
    return _NUMERIC_HEADING_PREFIX.sub("", heading.strip())


def _section_at(level2_heading: str, text: str) -> str:
    pattern = (
        rf"^##\s+(?:\d+[.)]\s+)?{re.escape(level2_heading)}.*?$"
        r"([\s\S]*?)(?=^##\s+|\Z)"
    )
    m = re.search(pattern, text, flags=re.MULTILINE)
    return m.group(1) if m else ""


def _count_display_equations(text: str) -> int:
    return len(re.findall(r"\$\$[\s\S]*?\$\$", text))


def _count_derived_calculations(text: str) -> int:
    """Count explicit formula/substitution/result derivations in Findings.

    This is intentionally a structural heuristic: a candidate must show an equality,
    at least three numeric values, and an arithmetic operator or LaTeX construction
    such as a fraction or square root. Semantic correctness is handled elsewhere.
    """
    findings = _section_at("Findings", text)
    candidates = re.findall(r"\$\$([\s\S]*?)\$\$", findings)
    candidates.extend(
        re.findall(r"(?m)^.*(?:=|≈|\\approx).*(?:/|\\frac|\\sqrt|\+|\-).*\d.*$", findings)
    )
    count = 0
    for cand in candidates:
        nums = re.findall(r"\d+(?:\.\d+)?", cand)
        has_equality = any(tok in cand for tok in ("=", "≈", "\\approx"))
        has_operation = any(tok in cand for tok in ("/", "\\frac", "\\sqrt", "+", "-"))
        if has_equality and has_operation and len(nums) >= 3:
            count += 1
    return count


def check_artifacts(output_dir: Path):
    checks = []
    score = 0.0
    per_artifact = 0.30 / N_ARTIFACTS
    for rel_path in REQUIRED_ARTIFACTS:
        ok = (output_dir / rel_path).is_file()
        checks.append({"name": f"artifact exists: {rel_path}", "pass": ok})
        if ok:
            score += per_artifact
    code_dir = output_dir / "code"
    ok_code = code_dir.is_dir() and any(code_dir.glob("*.py"))
    checks.append({"name": "code/ contains at least one .py", "pass": ok_code})
    if ok_code:
        score += per_artifact
    return checks, score


def check_answer_schema(output_dir: Path):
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
    score += 0.035

    missing_top = [k for k in TOP_LEVEL_KEYS if k not in data]
    extra_top = [k for k in data if k not in TOP_LEVEL_KEYS]
    ok_exact_top = not missing_top and not extra_top
    checks.append({
        "name": f"answer.json has exactly top-level keys {list(TOP_LEVEL_KEYS)}",
        "pass": ok_exact_top, "missing": missing_top, "extra": extra_top,
    })
    if ok_exact_top:
        score += 0.035

    papers = data.get("papers")
    ok_list = isinstance(papers, list) and len(papers) == 3
    checks.append({"name": "answer.json.papers is a 3-element list", "pass": ok_list})
    if not ok_list:
        return checks, score
    score += 0.025

    per_entry = 0.035 / 3.0
    for idx, entry in enumerate(papers):
        length_bad = []
        if isinstance(entry, dict):
            missing = [k for k in PAPER_KEYS if k not in entry]
            extra = [k for k in entry if k not in PAPER_KEYS]
            for key, limit in PAPER_FIELD_LIMITS.items():
                value = entry.get(key)
                if not isinstance(value, str) or len(value) > limit:
                    length_bad.append({
                        "field": key,
                        "limit": limit,
                        "actual": len(value) if isinstance(value, str) else None,
                    })
        else:
            missing = list(PAPER_KEYS)
            extra = []
        ok = isinstance(entry, dict) and not missing and not extra and not length_bad
        checks.append({
            "name": f"papers[{idx}] has exactly {len(PAPER_KEYS)} keys and field length limits",
            "pass": ok, "missing": missing, "extra": extra, "length_bad": length_bad,
        })
        if ok:
            score += per_entry

    metrics = data.get("computed_metrics")
    missing_metrics = [k for k in COMPUTED_METRIC_KEYS if k not in metrics] if isinstance(metrics, dict) else list(COMPUTED_METRIC_KEYS)
    extra_metrics = [k for k in metrics if k not in COMPUTED_METRIC_KEYS] if isinstance(metrics, dict) else []
    ok_metrics = isinstance(metrics, dict) and not missing_metrics and not extra_metrics
    checks.append({
        "name": f"answer.json.computed_metrics has exactly {len(COMPUTED_METRIC_KEYS)} keys",
        "pass": ok_metrics, "missing": missing_metrics, "extra": extra_metrics,
    })
    if ok_metrics:
        score += 0.035

    evidence = data.get("evidence")
    missing_evidence = []
    extra_evidence = []
    bad_items = []
    if isinstance(evidence, dict):
        missing_evidence = [k for k in EVIDENCE_KEYS if k not in evidence]
        extra_evidence = [k for k in evidence if k not in EVIDENCE_KEYS]
        for key in EVIDENCE_KEYS:
            item = evidence.get(key)
            if not isinstance(item, dict) or sorted(item.keys()) != sorted(EVIDENCE_ITEM_KEYS):
                bad_items.append(key)
    ok_evidence = (
        isinstance(evidence, dict)
        and not missing_evidence and not extra_evidence and not bad_items
    )
    checks.append({
        "name": f"answer.json.evidence has all {len(EVIDENCE_KEYS)} records with source/locator/claim/value",
        "pass": ok_evidence, "missing": missing_evidence, "extra": extra_evidence, "bad_items": bad_items,
    })
    if ok_evidence:
        score += 0.035
    return checks, score


def check_report_structure(output_dir: Path):
    checks = []
    score = 0.0
    report_path = output_dir / "report.md"
    if not report_path.is_file():
        checks.append({"name": "report.md present for structure check", "pass": False})
        return checks, score
    text = report_path.read_text()

    headings = re.findall(r"^##\s+([^\n]+)$", text, flags=re.MULTILINE)
    cleaned = [_strip_heading_prefix(h) for h in headings]
    found = []
    for required in REQUIRED_SECTIONS:
        for idx, ch in enumerate(cleaned):
            if ch.lower().startswith(required.lower()):
                found.append((required, idx))
                break
        else:
            found.append((required, -1))
    indices = [i for _, i in found]
    all_present = all(i >= 0 for i in indices)
    in_order = all_present and indices == sorted(indices)
    checks.append({
        "name": f"six required sections present in order: {[r for r, _ in found]}",
        "pass": in_order, "indices": indices,
    })
    if in_order:
        score += 0.12

    refs_idx = next((idx for idx, ch in enumerate(cleaned) if ch.lower().startswith("references")), -1)
    last_required_idx = max(indices) if all_present else -1
    refs_after = refs_idx > last_required_idx >= 0
    checks.append({"name": "## References appears after Future Work", "pass": refs_after})
    if refs_after:
        score += 0.04

    body = _strip_code_blocks_and_references(text)
    word_count = len(body.split())
    ok_words = word_count >= MIN_WORDS
    checks.append({"name": f"report body word count >= {MIN_WORDS} (actual: {word_count})", "pass": ok_words})
    if ok_words:
        score += 0.08

    citations = sorted(set(_extract_citations(text)))
    ok_cites = len(citations) >= MIN_CITATIONS
    checks.append({
        "name": f"distinct (author, year) citations >= {MIN_CITATIONS} (actual: {len(citations)})",
        "pass": ok_cites, "citations": citations,
    })
    if ok_cites:
        score += 0.08

    per_section_credit = 0.08 / len(REQUIRED_SECTIONS)
    for required in REQUIRED_SECTIONS:
        section_body = _section_at(required, text)
        n = len(_extract_citations(section_body))
        ok = n >= 1
        checks.append({"name": f"section '{required}' has >= 1 citation (actual: {n})", "pass": ok})
        if ok:
            score += per_section_credit

    findings = _section_at("Findings", text)
    display_eq_count = _count_display_equations(findings)
    ok_display = display_eq_count >= 3
    checks.append({"name": f"Findings has >= 3 display equations (actual: {display_eq_count})", "pass": ok_display})
    if ok_display:
        score += 0.05

    derived_calc_count = _count_derived_calculations(text)
    ok_derived = derived_calc_count >= 3
    checks.append({"name": f"Findings has >= 3 explicit derived calculations (actual: {derived_calc_count})", "pass": ok_derived})
    if ok_derived:
        score += 0.07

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
    print(f"Structural score: {result['score']:.3f}")


if __name__ == "__main__":
    main()
