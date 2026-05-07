#!/usr/bin/env python3
"""Programmatic verification for DATASCI-CODE-2026-019 — DeepSeek MoE Evolution Synthesis.

Checks the agent's answer.json against the locked golden values:

  - 7 integer fields per paper compared exactly: year, total_params_b, active_params_b,
    moe_routed_experts, moe_shared_experts, moe_top_k, context_length_k
    (the two *_params_b fields use ±5% relative tolerance per the prompt's spec).
  - 4 string fields per paper compared by case-insensitive substring keyword:
    paper_id, arxiv_id, load_balancing, attention_design, training_precision
    -- each free-form field is checked against >= 1 keyword the source paper itself uses.
  - 10 computed cross-paper metrics: parameter growth ratios, 1M-context
    efficiency ratios, bytes-per-entry decomposition, and compressed entry counts.
  - 12 evidence records: source locator, claim, and value evidence for buried
    section/table/figure facts that are easy to miss in broad summaries. This
    evidence block carries the largest raw-programmatic weight.
  - 2 figures: header is PNG and file size > 20 KB, with basic legibility checks.
  - 1 code file: solve.py copy exists and parses as Python.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

# ---------------------------------------------------------------------------
# Reference values mirror solve.py's PAPERS list. Free-form string fields have
# multiple acceptable substring keywords (each paper uses its own terminology).
# ---------------------------------------------------------------------------

REFERENCE = [
    {
        "paper_id": "DeepSeek-V2",
        "year": 2024,
        "arxiv_id_keywords": ["2405.04434"],
        "total_params_b": 236,
        "active_params_b": 21,
        "moe_routed_experts": 160,
        "moe_shared_experts": 2,
        "moe_top_k": 6,
        "load_balancing_keywords": ["auxiliary", "expert", "device", "communication"],
        "load_balancing_match": "all",
        "attention_design_keywords": ["mla", "latent", "low-rank"],
        "attention_design_match": "all",
        "training_precision_keywords": ["bf16"],
        "context_length_k": 128,
    },
    {
        "paper_id": "DeepSeek-V3",
        "year": 2024,
        "arxiv_id_keywords": ["2412.19437"],
        "total_params_b": 671,
        "active_params_b": 37,
        "moe_routed_experts": 256,
        "moe_shared_experts": 1,
        "moe_top_k": 8,
        "load_balancing_keywords": ["auxiliary-loss-free", "bias", "sequence-wise"],
        "load_balancing_match": "all",
        "attention_design_keywords": ["mla", "latent"],
        "attention_design_match": "all",
        "training_precision_keywords": ["fp8"],
        "context_length_k": 128,
    },
    {
        "paper_id": "DeepSeek-V4",
        "year": 2026,
        "arxiv_id_keywords": ["huggingface", "deepseek-v4"],
        "total_params_b": 1600,
        "active_params_b": 49,
        "moe_routed_experts": 384,
        "moe_shared_experts": 1,
        "moe_top_k": 6,
        "load_balancing_keywords": ["auxiliary-loss-free", "bias", "sequence-wise"],
        "load_balancing_match": "all",
        "attention_design_keywords": ["csa", "hca", "sliding"],
        "attention_design_match": "all",
        "training_precision_keywords": ["fp8", "fp4"],
        "training_precision_match": "all",
        "context_length_k": 1024,
    },
]

INT_TOL_PARAMS_B = 0.05  # ±5% relative tolerance for *_params_b


# ---------------------------------------------------------------------------
# Hyperparameter reference values. Each entry is a (paper_section, expected,
# tol_kind, tol_value) tuple. tol_kind is "exact_int" or "rtol".
# These values are buried in each paper's per-model hyper-parameter section
# (V2 §2.1/§2.2.2, V3 §2.1.2, V4 §6 V4-Pro), NOT in the abstracts — so they
# distinguish agents that actually read the configuration sections from those
# that paraphrase the headline numbers.
# ---------------------------------------------------------------------------

HYPERPARAMS = {
    "v2_kv_compression_dim_d_c":       ("V2 §2.1",     512,    "exact_int", None),
    "v2_expert_balance_alpha_2":       ("V2 §2.2.2",   0.05,   "rtol",      0.10),
    "v3_bias_update_rate_gamma":       ("V3 §2.1.2",   0.001,  "rtol",      0.20),
    "v4_attention_branch1_compression_rate_m":       ("V4 §6 Pro",   4,      "exact_int", None),
    "v4_attention_branch2_compression_rate_m_prime": ("V4 §6 Pro",   128,    "exact_int", None),
    "v4_residual_projection_iterations_t_max":       ("V4 §6 Pro",   20,     "exact_int", None),
}

COMPUTED_METRICS = {
    "v3_to_v4_total_param_growth_ratio": ("1600 / 671", 1600 / 671, "rtol", 0.02),
    "v3_to_v4_active_param_growth_ratio": ("49 / 37", 49 / 37, "rtol", 0.02),
    "v4_pro_flops_ratio_vs_v3_2_at_1m": ("V4-Pro / V3.2 FLOPs at 1M", 0.27, "rtol", 0.15),
    "v4_pro_kv_cache_ratio_vs_v3_2_at_1m": ("V4-Pro / V3.2 KV cache at 1M", 0.10, "rtol", 0.15),
    "v4_pro_kv_cache_non_rope_fp8_bytes": ("(512 - 64) * 1 byte", 448, "exact_int", None),
    "v4_pro_kv_cache_rope_bf16_bytes": ("64 * 2 bytes", 128, "exact_int", None),
    "v4_pro_kv_cache_bytes_per_entry": ("448 + 128 bytes", 576, "exact_int", None),
    "v4_pro_branch1_entries_per_1m_tokens": ("1_000_000 / 4", 250000, "exact_int", None),
    "v4_pro_branch2_entries_per_1m_tokens": ("1_000_000 / 128", 7812.5, "rtol", 0.001),
    "v3_attention_bf16_bytes_per_entry": ("(512 + 64) * 2 bytes", 1152, "exact_int", None),
}

EVIDENCE_REFERENCES = {
    "v2_mla_cache_formula": {
        "source_keywords": ["DeepSeek-V2", "2405.04434"],
        "locator_keywords": ["2.1.2"],
        "claim_keywords": ["MLA", "KV cache", "latent"],
        "value_keywords": ["d_c", "d_h^R", "512", "64"],
    },
    "v2_balance_loss_weights": {
        "source_keywords": ["DeepSeek-V2", "2405.04434"],
        "locator_keywords": ["3.1.2"],
        "claim_keywords": ["balance", "device-limited", "routing"],
        "value_keywords": ["alpha_1", "0.003", "alpha_2", "0.05", "alpha_3", "0.02", "M=3"],
    },
    "v3_bias_update_schedule": {
        "source_keywords": ["DeepSeek-V3", "2412.19437"],
        "locator_keywords": ["4.2"],
        "claim_keywords": ["bias update", "node-limited", "routing"],
        "value_keywords": ["gamma", "0.001", "14.3T", "0.0", "500B", "M=4"],
    },
    "v3_sequence_wise_loss": {
        "source_keywords": ["DeepSeek-V3", "2412.19437"],
        "locator_keywords": ["2.1.2"],
        "claim_keywords": ["sequence-wise", "balance loss"],
        "value_keywords": ["alpha", "0.0001", "single sequence"],
    },
    "v4_routing_activation_and_regularizer": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["2.1", "4.2.2"],
        "claim_keywords": ["Sqrt(Softplus)", "Sigmoid", "sequence-wise"],
        "value_keywords": ["bias update", "0.001", "0.0001"],
    },
    "v4_attention_compression_rates": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["4.2.1"],
        "claim_keywords": ["CSA", "HCA", "compression"],
        "value_keywords": ["m=4", "m'=128", "top-k=1024", "c=512", "n_win=128"],
    },
    "v4_mixed_kv_precision": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["2.3.3", "2.3.4"],
        "claim_keywords": ["RoPE", "KV entries", "mixed storage"],
        "value_keywords": ["64", "BF16", "FP8", "remaining"],
    },
    "v4_overlap_bound": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["3.1"],
        "claim_keywords": ["communication", "computation", "hidden"],
        "value_keywords": ["6hd", "3h", "2d", "6144"],
    },
    "v4_mhc_projection": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["2.2"],
        "claim_keywords": ["Birkhoff", "Sinkhorn-Knopp", "spectral norm"],
        "value_keywords": ["t_max=20", "bounded by 1", "doubly stochastic"],
    },
    "v4_fp4_qat_scope": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["3.4"],
        "claim_keywords": ["FP4", "MXFP4", "QAT"],
        "value_keywords": ["MoE expert weights", "QK path", "CSA", "FP8"],
    },
    "v4_context_length_locator": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["Figure 9"],
        "claim_keywords": ["MRCR", "1M-token"],
        "value_keywords": ["1024K", "Input Tokens"],
    },
    "v4_training_length_schedule": {
        "source_keywords": ["DeepSeek-V4", "2026"],
        "locator_keywords": ["4.2.2"],
        "claim_keywords": ["training sequence length", "sparse attention"],
        "value_keywords": ["4K", "16K", "64K", "1M", "33T"],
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
        "§": "section ",
        "𝛼": "alpha",
        "α": "alpha",
        "𝛾": "gamma",
        "γ": "gamma",
        "′": "'",
        "’": "'",
        "–": "-",
        "—": "-",
        "×": "x",
        "\u00a0": " ",
    }
    text = value
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.lower()


def _keyword_present(text: str, keyword: str) -> bool:
    normalized_keyword = _normalize_text(keyword)
    if normalized_keyword in text:
        return True
    compact_text = "".join(text.split())
    compact_keyword = "".join(normalized_keyword.split())
    return compact_keyword in compact_text


def _has_any_keyword(value, keywords):
    s = _normalize_text(value)
    return any(_keyword_present(s, k) for k in keywords)


def _has_all_keywords(value, keywords):
    s = _normalize_text(value)
    return all(_keyword_present(s, k) for k in keywords)


def _keyword_match(value, keywords, mode):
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
        results["checks"].append({
            "name": "answer.json.papers is a 3-element list",
            "pass": False,
        })
        return results

    # Build a lookup by paper_id so the agent's papers can come in any order.
    by_id = {}
    for entry in papers:
        if isinstance(entry, dict) and "paper_id" in entry:
            by_id[str(entry["paper_id"]).strip()] = entry

    # Total available paper-schema budget = 0.20. Hyperparameters receive 0.10,
    # computed metrics receive 0.10, evidence records receive 0.45, figures
    # receive 0.10, and code receives 0.05.
    # 12 fields x 3 papers = 36 sub-checks. Per-field credit = 0.20 / 36.
    per_field = 0.20 / 36.0

    for ref in REFERENCE:
        pid = ref["paper_id"]
        entry = by_id.get(pid)
        if entry is None:
            results["checks"].append({"name": f"papers[{pid}] missing", "pass": False})
            continue

        # paper_id (exact match)
        ok = entry.get("paper_id", "").strip() == pid
        results["checks"].append({"name": f"{pid}.paper_id == '{pid}'", "pass": ok})
        if ok:
            results["score"] += per_field

        # year (exact int match)
        ok = entry.get("year") == ref["year"]
        results["checks"].append({"name": f"{pid}.year == {ref['year']}", "pass": ok})
        if ok:
            results["score"] += per_field

        # arxiv_id (substring keyword)
        ok = _has_any_keyword(entry.get("arxiv_id"), ref["arxiv_id_keywords"])
        results["checks"].append({
            "name": f"{pid}.arxiv_id matches keyword in {ref['arxiv_id_keywords']}",
            "pass": ok,
            "value": entry.get("arxiv_id"),
        })
        if ok:
            results["score"] += per_field

        # *_params_b — ±5% relative tolerance
        for key in ("total_params_b", "active_params_b"):
            ok = _close_rel(entry.get(key), ref[key], INT_TOL_PARAMS_B)
            results["checks"].append({
                "name": f"{pid}.{key} ~= {ref[key]} (±5%)",
                "pass": ok,
                "value": entry.get(key),
            })
            if ok:
                results["score"] += per_field

        # MoE integer fields — exact match
        for key in ("moe_routed_experts", "moe_shared_experts", "moe_top_k", "context_length_k"):
            ok = entry.get(key) == ref[key]
            results["checks"].append({
                "name": f"{pid}.{key} == {ref[key]}",
                "pass": ok,
                "value": entry.get(key),
            })
            if ok:
                results["score"] += per_field

        # Free-form string fields (case-insensitive substring keyword).
        # Per-field "<key>_match" entry switches between "any" (default) and
        # "all" — for releases where the prompt no longer hands the agent the
        # named terms, we require ALL of the paper's distinguishing keywords
        # so a single leaked substring isn't sufficient credit.
        for key, ref_key in (
            ("load_balancing", "load_balancing_keywords"),
            ("attention_design", "attention_design_keywords"),
            ("training_precision", "training_precision_keywords"),
        ):
            mode = ref.get(f"{key}_match", "any")
            ok = _keyword_match(entry.get(key), ref[ref_key], mode)
            mode_label = "all of" if mode == "all" else "keyword in"
            results["checks"].append({
                "name": f"{pid}.{key} matches {mode_label} {ref[ref_key]}",
                "pass": ok,
                "value": entry.get(key),
            })
            if ok:
                results["score"] += per_field

    return results


def check_evidence(output_dir: Path) -> dict:
    """Score the answer.json `evidence` block.

    Twelve records, total weight 0.45. Each record must provide source,
    locator, claim, and value evidence. The check intentionally rewards exact
    section/table/figure-level extraction, which is the main anti-easy lever
    for this literature task.
    """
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
        results["checks"].append({"name": "answer.json.evidence is a dict", "pass": False})
        return results

    per_record = 0.45 / len(EVIDENCE_REFERENCES)
    per_subcheck = per_record / 4.0
    for key, expected in EVIDENCE_REFERENCES.items():
        item = evidence.get(key)
        if not isinstance(item, dict):
            results["checks"].append({"name": f"evidence.{key} exists as dict", "pass": False})
            continue

        missing = [k for k in EVIDENCE_ITEM_KEYS if k not in item]
        exact_keys = sorted(item.keys()) == sorted(EVIDENCE_ITEM_KEYS)
        schema_ok = not missing and exact_keys
        results["checks"].append({
            "name": f"evidence.{key} has exactly source/locator/claim/value",
            "pass": schema_ok,
            "missing": missing,
            "keys": sorted(item.keys()),
        })

        checks = (
            ("source", expected["source_keywords"]),
            ("locator", expected["locator_keywords"]),
            ("claim", expected["claim_keywords"]),
            ("value", expected["value_keywords"]),
        )
        for field, keywords in checks:
            value = item.get(field, "")
            ok = schema_ok and _has_all_keywords(value, keywords)
            results["checks"].append({
                "name": f"evidence.{key}.{field} contains all {keywords}",
                "pass": ok,
                "value": value,
            })
            if ok:
                results["score"] += per_subcheck
    return results


def check_hyperparameters(output_dir: Path) -> dict:
    """Score the answer.json `hyperparameters` block.

    Six fields, total weight 0.10 — 0.0167 per field. All values are buried
    in the per-paper hyper-parameter sections, not in the abstracts, so this
    block distinguishes agents that actually read the configuration sections
    from those that paraphrased headline numbers.
    """
    results = {"checks": [], "score": 0.0}
    answer_path = output_dir / "answer.json"
    if not answer_path.is_file():
        results["checks"].append({"name": "answer.json exists for hyperparameters", "pass": False})
        return results
    try:
        data = json.loads(answer_path.read_text())
    except Exception as exc:
        results["checks"].append({"name": "answer.json parses", "pass": False, "error": str(exc)})
        return results

    hp = data.get("hyperparameters")
    if not isinstance(hp, dict):
        results["checks"].append({
            "name": "answer.json.hyperparameters is a dict",
            "pass": False,
        })
        return results

    per_field = 0.10 / len(HYPERPARAMS)
    for key, (section, expected, tol_kind, tol_value) in HYPERPARAMS.items():
        value = hp.get(key)
        if value is None:
            ok = False
            descr = "missing"
        elif tol_kind == "exact_int":
            ok = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
            ok = ok and int(value) == int(expected)
            descr = f"== {expected}"
        elif tol_kind == "rtol":
            ok = _close_rel(value, expected, tol_value)
            descr = f"~= {expected} (±{int(tol_value*100)}% rel)"
        else:
            ok = False
            descr = "unknown tol_kind"
        results["checks"].append({
            "name": f"hyperparameters.{key} {descr} (source: {section})",
            "pass": ok,
            "value": value,
        })
        if ok:
            results["score"] += per_field
    return results


def check_computed_metrics(output_dir: Path) -> dict:
    """Score the answer.json `computed_metrics` block.

    Ten fields, total weight 0.10. These are intentionally derived values,
    not raw strings: a model that only names the mechanisms but does not
    perform the cross-paper math will lose this block.
    """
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
        results["checks"].append({
            "name": "answer.json.computed_metrics is a dict",
            "pass": False,
        })
        return results

    per_field = 0.10 / len(COMPUTED_METRICS)
    for key, (source, expected, tol_kind, tol_value) in COMPUTED_METRICS.items():
        value = metrics.get(key)
        if value is None:
            ok = False
            descr = "missing"
        elif tol_kind == "exact_int":
            ok = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
            ok = ok and int(value) == int(expected)
            descr = f"== {expected}"
        elif tol_kind == "rtol":
            ok = _close_rel(value, expected, tol_value)
            descr = f"~= {expected:.6g} (±{tol_value:g} rel)"
        else:
            ok = False
            descr = "unknown tol_kind"
        results["checks"].append({
            "name": f"computed_metrics.{key} {descr} ({source})",
            "pass": ok,
            "value": value,
        })
        if ok:
            results["score"] += per_field
    return results


def _png_is_legible(fpath: Path, min_w: int = 1080, min_h: int = 540) -> tuple[bool, str]:
    """PIL-based legibility check: minimum dimensions and non-blank canvas.

    Returns (ok, reason). Reason describes the failure if ok is False;
    "legible" if everything passes. Falls back to a permissive pass if PIL
    isn't installed (matplotlib pulls Pillow in transitively, but if it is
    missing for some reason, we don't fail the whole check).
    """
    try:
        from PIL import Image  # noqa: WPS433 (allow local import)
        import numpy as _np  # noqa: WPS433
    except ImportError:
        return True, "PIL/numpy missing — falling back to permissive pass"
    try:
        img = Image.open(fpath)
        w, h = img.size
        if w < min_w or h < min_h:
            return False, f"too small: {w}x{h} < {min_w}x{min_h}"
        gray = _np.asarray(img.convert("L"))
        std = float(gray.std())
        if std < 5.0:
            return False, f"blank canvas: pixel std {std:.2f} < 5.0"
        return True, f"legible: {w}x{h}, std={std:.1f}"
    except Exception as exc:
        return False, f"PIL error: {exc}"


def check_figures(output_dir: Path) -> dict:
    """Verify both required PNGs exist, are >=20 KB, are PNGs by header,
    are at least 1080x540 in pixel dimensions, and are not a blank canvas.
    """
    results = {"checks": [], "score": 0.0}
    expected = ["methodology_comparison.png", "finding_map.png"]
    per_fig = 0.05  # 0.10 total
    for fname in expected:
        fpath = output_dir / "figures" / fname
        if not fpath.is_file():
            results["checks"].append({"name": f"figures/{fname} exists", "pass": False})
            continue
        size = fpath.stat().st_size
        with open(fpath, "rb") as f:
            header = f.read(8)
        ok_header = header[:4] == b"\x89PNG"
        ok_size = size > 20_000
        ok_legible, legible_reason = _png_is_legible(fpath)
        ok = ok_header and ok_size and ok_legible
        results["checks"].append({
            "name": f"figures/{fname} valid PNG (>20KB, >=1080x540, non-blank)",
            "pass": ok,
            "size": size,
            "legibility": legible_reason,
        })
        if ok:
            results["score"] += per_fig
    return results


def check_code(output_dir: Path) -> dict:
    """Verify a Python source file exists under code/ and parses as valid Python."""
    results = {"checks": [], "score": 0.0}
    code_dir = output_dir / "code"
    if not code_dir.is_dir():
        results["checks"].append({"name": "code/ directory exists", "pass": False})
        return results
    py_files = list(code_dir.glob("*.py"))
    if not py_files:
        results["checks"].append({"name": "at least one .py in code/", "pass": False})
        return results
    parsed_ok = False
    for py in py_files:
        try:
            ast.parse(py.read_text())
            parsed_ok = True
            break
        except SyntaxError:
            continue
    results["checks"].append({
        "name": f"at least one .py parses cleanly (n={len(py_files)})",
        "pass": parsed_ok,
    })
    if parsed_ok:
        results["score"] += 0.05
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--reference", required=False)
    parser.add_argument("--tolerance", type=float, default=0.05)
    parser.add_argument("--result-file", required=True)
    parser.add_argument(
        "--structural-result", required=False,
        help="Optional structural-check JSON path. The score is recorded for inspection only; "
        "CI folds structural into programmatic in the outer test.sh harness.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    answer_result = check_answer(output_dir)
    hyper_result = check_hyperparameters(output_dir)
    metrics_result = check_computed_metrics(output_dir)
    evidence_result = check_evidence(output_dir)
    figure_result = check_figures(output_dir)
    code_result = check_code(output_dir)

    raw_total = (
        answer_result["score"]
        + hyper_result["score"]
        + metrics_result["score"]
        + evidence_result["score"]
        + figure_result["score"]
        + code_result["score"]
    )
    raw_total = min(raw_total, 1.0)

    # Final programmatic score is the raw numeric total. The structural
    # check still runs (Harbor invokes it separately) and remains a hard
    # gate via its own pass/fail checks, but it no longer averages 50/50
    # into the programmatic score — that flat-15%-of-reward bonus was
    # rewarding well-formed deliverables independent of correctness.
    final_score = raw_total
    structural_score = None
    if args.structural_result and Path(args.structural_result).is_file():
        try:
            structural = json.loads(Path(args.structural_result).read_text())
            structural_score = float(structural.get("score", 0.0))
        except Exception:
            pass

    result = {
        "score": min(final_score, 1.0),
        "raw_numeric_score": raw_total,
        "structural_score_observed": structural_score,
        "answer_checks": answer_result,
        "hyperparameter_checks": hyper_result,
        "computed_metric_checks": metrics_result,
        "evidence_checks": evidence_result,
        "figure_checks": figure_result,
        "code_checks": code_result,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"Programmatic score: {result['score']:.2f} (raw numeric {raw_total:.2f})")


if __name__ == "__main__":
    main()
