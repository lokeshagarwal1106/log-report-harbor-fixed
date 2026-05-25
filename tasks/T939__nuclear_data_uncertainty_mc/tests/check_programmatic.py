#!/usr/bin/env python3
"""Programmatic verification for PHYS-LIT-2026-002 — Nuclear-Data Error Budget Synthesis.

Checks the agent's answer.json against locked golden values drawn from the three
source papers (all three bundled in data/):

  - papers: 8 fields x 3 papers. paper_id exact; the remaining free-form fields by
    case-insensitive keyword match (the paper's own terminology). Weight 0.25.
  - computed_metrics: 14 numbers (extracted pcm magnitudes / speed-ups,
    quadrature derivations, and two cross-paper ratios). Floats use a relative tolerance. Weight 0.20.
  - evidence: 12 source-locator records (source / locator / claim / value), each scored
    on all four sub-fields by keyword. This is the main anti-easy lever. Weight 0.40.
  - figures: 2 PNGs, valid, >=20 KB, >=1080x540, non-blank. Weight 0.10.
  - code: a substantive .py under code/ that parses. Weight 0.05.

Reference values are inlined as constants (not read from solution/).
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

# ---------------------------------------------------------------------------
# Per-paper reference. Free-form fields list keywords; "_match" picks any/all.
# ---------------------------------------------------------------------------
REFERENCE = [
    {
        "paper_id": "paper1",  # Embedded Monte Carlo (Biot et al. 2025), bundled
        "authors_year_keywords": ["biot", "2025"], "authors_year_match": "all",
        "identifier_keywords": ["epjn/2025052", "2025052"], "identifier_match": "any",
        "error_budget_keywords": ["sampling", "uncertainty", "total monte carlo"], "error_budget_match": "any",
        "mechanism_keywords": ["embedded", "variance"], "mechanism_match": "any",
        "efficiency_keywords": ["one run", "single", "reduced particle", "two orders"], "efficiency_match": "any",
        "degradation_keywords": ["reconverg", "fission source", "not converged"], "degradation_match": "any",
        "headline_keywords": ["352", "351.9", "431"], "headline_match": "any",
    },
    {
        "paper_id": "paper2",  # ML data thinning (Hashemi et al. 2026), bundled
        "authors_year_keywords": ["hashemi", "2026"], "authors_year_match": "all",
        "identifier_keywords": ["s41598-026-35227", "35227"], "identifier_match": "any",
        "error_budget_keywords": ["representation", "numerical", "compress"], "error_budget_match": "any",
        "mechanism_keywords": ["thin", "resampl", "grid"], "mechanism_match": "any",
        "efficiency_keywords": ["1.741", "1.217", "1.74", "1.22"], "efficiency_match": "any",
        "degradation_keywords": ["absorber", "coolant boron", "extend", "windowed multipole", "multipole", "extrapolat", "training range", "wmp"], "degradation_match": "any",
        "headline_keywords": ["29", "96", "97"], "headline_match": "any",
    },
    {
        "paper_id": "paper3",  # PIFP / exact perturbation (Jo & Lee 2026), bundled
        "authors_year_keywords": ["jo", "lee", "2026"], "authors_year_match": "all",
        "identifier_keywords": ["epjn/2025068", "2025068"], "identifier_match": "any",
        "error_budget_keywords": ["perturbation", "sensitivity"], "error_budget_match": "any",
        "mechanism_keywords": ["pifp", "adjoint"], "mechanism_match": "any",
        "efficiency_keywords": ["forward run", "15.1", "single"], "efficiency_match": "any",
        "degradation_keywords": ["variance", "unbounded", "density"], "degradation_match": "any",
        "headline_keywords": ["6 pcm", "10 pcm"], "headline_match": "any",
    },
]

FLOAT_RTOL = 0.05  # matches eval_config.programmatic_tolerance in task.toml

# (expected, kind, rtol). Float expecteds equal the values/derivations in solve.py.
COMPUTED_METRICS = {
    # Paper 1 (EMC) — physical uncertainty by sampling.
    "analytic_nubar_nd_uncertainty_pcm": (330.5, "rtol", FLOAT_RTOL),
    "analytic_combined_nd_uncertainty_pcm": (351.9, "rtol", FLOAT_RTOL),
    "spherical_combined_nd_uncertainty_pcm": (431.2, "rtol", FLOAT_RTOL),
    "combined_quadrature_sum_pcm": (355.04, "rtol", FLOAT_RTOL),  # sqrt(330.5^2 + 90.89^2 + 92.54^2)
    "combined_quadrature_discrepancy_pcm": (3.14, "atol", 0.8),   # 3.14 from rounded Table 4 inputs; paper rounds the consistency check to ~3.5
    # Paper 2 (Hashemi) — numerical representation error.
    "vver_keff_library_shift_mean_pcm": (29.21, "rtol", FLOAT_RTOL),
    "vver_keff_library_shift_max_pcm": (96.79, "rtol", FLOAT_RTOL),
    "vver_compression_speedup": (1.741, "rtol", FLOAT_RTOL),
    "epr_compression_speedup": (1.217, "rtol", FLOAT_RTOL),
    # Paper 3 (PIFP) — physical sensitivity by exact perturbation.
    "plus7_boron_exact_pt_error_pcm": (6.0, "rtol", FLOAT_RTOL),
    "plus7_boron_firstorder_error_pcm": (22015.0, "rtol", FLOAT_RTOL),
    "plus7_boron_sweep_speedup": (15.1, "rtol", FLOAT_RTOL),
    # Derived cross-paper quantities.
    "nd_uncertainty_to_keff_shift_ratio": (351.9 / 29.21, "rtol", FLOAT_RTOL),
    "exact_to_firstorder_perturbation_error_ratio": (22015.0 / 6.0, "rtol", FLOAT_RTOL),
}

# Neutral record keys (no method/finding leakage). Each record scores source (ALL,
# must name the right paper), locator (ANY), claim (ALL, one robust concept term that
# any faithful reading uses), value (ANY, the discriminating numbers/symbols).
EVIDENCE_REFERENCES = {
    "paper1_governing_relation": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["equation (2)", "section 3.1"],
        "claim_keywords": ["variance"],
        "value_keywords": ["sigma_total", "sigma_nd", "sigma_stat"],
    },
    "paper1_estimator": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["section 3.2"],
        "claim_keywords": ["batch"],
        "value_keywords": ["sigma_z", "embedded", "batch"],
    },
    "paper1_headline_uncertainty": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["table 4"],
        "claim_keywords": ["nuclear-data"],
        "value_keywords": ["330.5", "351.9"],
    },
    "paper1_consistency_check": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["equation (11)", "section 6.1.5"],
        "claim_keywords": ["quadrature"],
        "value_keywords": ["3.14", "3.1", "3.5"],
    },
    "paper1_degradation_regime": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["table 7", "section 6.2.5"],
        "claim_keywords": ["density"],
        "value_keywords": ["363.5", "426.7", "0.01", "1%"],
    },
    "paper1_cost": {
        "source_keywords": ["biot", "2025"],
        "locator_keywords": ["table 6", "section 6.2.4"],
        "claim_keywords": ["tmc"],
        "value_keywords": ["223", "22 min", "20 inactive", "8 active"],
    },
    "paper2_headline_error": {
        "source_keywords": ["hashemi", "2026"],
        "locator_keywords": ["table 5"],
        "claim_keywords": ["representation"],
        "value_keywords": ["29.21", "96.79"],
    },
    "paper2_efficiency": {
        "source_keywords": ["hashemi", "2026"],
        "locator_keywords": ["table 4"],
        "claim_keywords": ["speed"],
        "value_keywords": ["1.217", "1.741", "42.5", "17.8"],
    },
    "paper2_method_scope": {
        "source_keywords": ["hashemi", "2026"],
        "locator_keywords": ["table 1"],
        "claim_keywords": ["nuclide"],
        "value_keywords": ["6000", "237np", "5.0", "23"],
    },
    "paper3_governing_equation": {
        "source_keywords": ["jo", "lee", "2026"],
        "locator_keywords": ["equation (7)"],
        "claim_keywords": ["adjoint"],
        "value_keywords": ["delta k", "phi2"],
    },
    "paper3_accuracy_result": {
        "source_keywords": ["jo", "lee", "2026"],
        "locator_keywords": ["figure 6", "section 3.3"],
        "claim_keywords": ["first-order"],
        "value_keywords": ["6 pcm", "22015"],
    },
    "paper3_cost": {
        "source_keywords": ["jo", "lee", "2026"],
        "locator_keywords": ["section 3.3"],
        "claim_keywords": ["forward"],
        "value_keywords": ["15.1", "31.7"],
    },
}

EVIDENCE_ITEM_KEYS = ("source", "locator", "claim", "value")


def _close_rel(value, ref, rtol):
    try:
        v = float(value)
    except Exception:
        return False
    return abs(v - ref) / max(abs(ref), 1e-12) <= rtol


def _normalize_text(value) -> str:
    if not isinstance(value, str):
        return ""
    replacements = {
        "§": "section ", "ζ": "zeta", "α": "alpha", "Ω": "omega",
        "φ": "phi", "′": "'", "’": "'", "–": "-", "—": "-",
        "×": "x", " ": " ",
    }
    text = value
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = text.lower()
    # Accept standard locator abbreviations: "Eq. (4)" / "Sec. 3.1" / "Fig. 6"
    # should match the same fact written in full.
    for abbr, full in (("eqn.", "equation"), ("eq.", "equation"),
                       ("sec.", "section"), ("fig.", "figure")):
        text = text.replace(abbr, full)
    return text


def _keyword_present(text: str, keyword: str) -> bool:
    nk = _normalize_text(keyword)
    if nk in text:
        return True
    return "".join(nk.split()) in "".join(text.split())


def _has_any_keyword(value, keywords):
    s = _normalize_text(value)
    return any(_keyword_present(s, k) for k in keywords)


def _has_all_keywords(value, keywords):
    s = _normalize_text(value)
    return all(_keyword_present(s, k) for k in keywords)


def _match(value, keywords, mode):
    return _has_all_keywords(value, keywords) if mode == "all" else _has_any_keyword(value, keywords)


def check_answer(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    answer_path = output_dir / "answer.json"
    if not answer_path.is_file():
        results["checks"].append({"name": "answer.json exists", "pass": False})
        return results
    try:
        data = json.loads(answer_path.read_text())
    except Exception as exc:
        results["checks"].append({"name": "answer.json parses", "pass": False, "error": str(exc)})
        return results

    papers = data.get("papers")
    if not isinstance(papers, list) or len(papers) != 3:
        results["checks"].append({"name": "answer.json.papers is a 3-element list", "pass": False})
        return results

    by_id = {str(e["paper_id"]).strip(): e for e in papers if isinstance(e, dict) and "paper_id" in e}
    per_field = 0.25 / (8 * 3)

    for ref in REFERENCE:
        pid = ref["paper_id"]
        entry = by_id.get(pid)
        if entry is None:
            results["checks"].append({"name": f"papers[{pid}] missing", "pass": False})
            continue

        field_checks = [
            ("paper_id", entry.get("paper_id", "").strip() == pid),
            ("authors_year", _match(entry.get("authors_year"), ref["authors_year_keywords"], ref["authors_year_match"])),
            ("identifier", _match(entry.get("identifier"), ref["identifier_keywords"], ref["identifier_match"])),
            ("error_budget", _match(entry.get("error_budget"), ref["error_budget_keywords"], ref["error_budget_match"])),
            ("mechanism", _match(entry.get("mechanism"), ref["mechanism_keywords"], ref["mechanism_match"])),
            ("single_calc_or_efficiency", _match(entry.get("single_calc_or_efficiency"), ref["efficiency_keywords"], ref["efficiency_match"])),
            ("degradation_regime", _match(entry.get("degradation_regime"), ref["degradation_keywords"], ref["degradation_match"])),
            ("headline_pcm", _match(entry.get("headline_pcm"), ref["headline_keywords"], ref["headline_match"])),
        ]
        for fname, ok in field_checks:
            results["checks"].append({"name": f"{pid}.{fname}", "pass": bool(ok), "value": entry.get(fname)})
            if ok:
                results["score"] += per_field
    return results


def check_computed_metrics(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    answer_path = output_dir / "answer.json"
    if not answer_path.is_file():
        results["checks"].append({"name": "answer.json exists for computed_metrics", "pass": False})
        return results
    try:
        data = json.loads(answer_path.read_text())
    except Exception as exc:
        results["checks"].append({"name": "answer.json parses", "pass": False, "error": str(exc)})
        return results
    metrics = data.get("computed_metrics")
    if not isinstance(metrics, dict):
        results["checks"].append({"name": "computed_metrics is a dict", "pass": False})
        return results

    per_field = 0.20 / len(COMPUTED_METRICS)
    for key, (expected, kind, rtol) in COMPUTED_METRICS.items():
        value = metrics.get(key)
        if value is None:
            ok, descr = False, "missing"
        elif kind == "exact_int":
            ok = (isinstance(value, int) or (isinstance(value, float) and value.is_integer())) and int(value) == int(expected)
            descr = f"== {expected}"
        elif kind == "atol":
            # Absolute tolerance: for small derived differences (e.g. a ~3.5 pcm
            # discrepancy) a relative band is unfairly tight, since an agent who
            # recomputes it from the rounded table values lands near 3.1-3.6.
            try:
                ok = abs(float(value) - expected) <= rtol
            except Exception:
                ok = False
            descr = f"~= {expected:.6g} (±{rtol:g} abs)"
        else:
            ok = _close_rel(value, expected, rtol)
            descr = f"~= {expected:.6g} (±{rtol:g} rel)"
        results["checks"].append({"name": f"computed_metrics.{key} {descr}", "pass": bool(ok), "value": value})
        if ok:
            results["score"] += per_field
    return results


def check_evidence(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    answer_path = output_dir / "answer.json"
    if not answer_path.is_file():
        results["checks"].append({"name": "answer.json exists for evidence", "pass": False})
        return results
    try:
        data = json.loads(answer_path.read_text())
    except Exception as exc:
        results["checks"].append({"name": "answer.json parses", "pass": False, "error": str(exc)})
        return results
    evidence = data.get("evidence")
    if not isinstance(evidence, dict):
        results["checks"].append({"name": "evidence is a dict", "pass": False})
        return results

    per_record = 0.40 / len(EVIDENCE_REFERENCES)
    per_subcheck = per_record / 4.0
    for key, expected in EVIDENCE_REFERENCES.items():
        item = evidence.get(key)
        schema_ok = isinstance(item, dict) and sorted(item.keys()) == sorted(EVIDENCE_ITEM_KEYS)
        results["checks"].append({"name": f"evidence.{key} schema", "pass": schema_ok})
        if not schema_ok:
            continue
        for field, kw_key in (("source", "source_keywords"), ("locator", "locator_keywords"),
                              ("claim", "claim_keywords"), ("value", "value_keywords")):
            # locator/value satisfied by ANY listed keyword; source and claim by ALL.
            mode = "any" if field in ("locator", "value") else "all"
            ok = _match(item.get(field, ""), expected[kw_key], mode)
            if ok and field == "locator":
                # A locator must point into the paper body, not be a vague or guessed
                # reference. Reject "Abstract"-level or metadata-inferred locators.
                loc = _normalize_text(item.get(field, ""))
                if any(b in loc for b in ("abstract", "inferred", "crossref", "metadata", "from title", "from the title")):
                    ok = False
            results["checks"].append({"name": f"evidence.{key}.{field}", "pass": bool(ok), "value": item.get(field)})
            if ok:
                results["score"] += per_subcheck
    return results


def _png_is_legible(fpath: Path, min_w: int = 1080, min_h: int = 540):
    try:
        from PIL import Image
        import numpy as _np
    except ImportError:
        # Fail closed: Pillow is pinned in the Dockerfile, so a missing import
        # means the verifier environment is broken, not that the figure is fine.
        return False, "PIL/numpy missing — cannot verify legibility (fail-closed)"
    try:
        img = Image.open(fpath)
        w, h = img.size
        if w < min_w or h < min_h:
            return False, f"too small: {w}x{h}"
        gray = _np.asarray(img.convert("L"))
        std = float(gray.std())
        non_bg_fraction = float((gray < 240).mean())
        if std < 15.0 or non_bg_fraction < 0.05:
            return False, f"blank or near-blank canvas (std={std:.2f}, non_bg={non_bg_fraction:.3f})"
        return True, f"legible: {w}x{h}, std={std:.2f}, non_bg={non_bg_fraction:.3f}"
    except Exception as exc:
        return False, f"PIL error: {exc}"


def check_figures(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    expected = ["methodology_comparison.png", "error_budget_map.png"]
    per_fig = 0.05
    for fname in expected:
        fpath = output_dir / "figures" / fname
        if not fpath.is_file():
            results["checks"].append({"name": f"figures/{fname} exists", "pass": False})
            continue
        size = fpath.stat().st_size
        with open(fpath, "rb") as f:
            header = f.read(8)
        ok_legible, reason = _png_is_legible(fpath)
        ok = header[:4] == b"\x89PNG" and size > 20_000 and ok_legible
        results["checks"].append({"name": f"figures/{fname} valid PNG", "pass": ok, "size": size, "legibility": reason})
        if ok:
            results["score"] += per_fig
    return results


def check_code(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    code_dir = output_dir / "code"
    py_files = list(code_dir.glob("*.py")) if code_dir.is_dir() else []
    # Require a .py that parses AND is substantive (a function/class or non-trivial
    # script), so a one-line stub does not earn the code credit.
    # script), AND imports a library plausibly used to build answer.json or the
    # figures, so a one-line stub or unrelated snippet does not earn the credit.
    relevant_imports = {"matplotlib", "json", "numpy", "pandas", "PIL", "pathlib", "csv", "pyplot"}
    ok = False
    for py in py_files:
        src = py.read_text()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        has_def = any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      for n in ast.walk(tree))
        imported = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imported.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                imported.add(n.module.split(".")[0])
        has_relevant_import = bool(imported & relevant_imports)
        if (has_def or len(src.strip()) >= 400) and has_relevant_import:
            ok = True
            break
    results["checks"].append({"name": f"a substantive .py under code/ parses with a relevant import (n={len(py_files)})", "pass": ok})
    if ok:
        results["score"] += 0.05
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--reference", required=False)
    parser.add_argument("--tolerance", type=float, default=0.05)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    output_dir = Path(args.output)
    answer = check_answer(output_dir)
    metrics = check_computed_metrics(output_dir)
    evidence = check_evidence(output_dir)
    figures = check_figures(output_dir)
    code = check_code(output_dir)

    raw_total = min(
        answer["score"] + metrics["score"] + evidence["score"] + figures["score"] + code["score"],
        1.0,
    )
    result = {
        "score": raw_total,
        "answer_checks": answer,
        "computed_metric_checks": metrics,
        "evidence_checks": evidence,
        "figure_checks": figures,
        "code_checks": code,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"Programmatic score: {result['score']:.3f}")


if __name__ == "__main__":
    main()
