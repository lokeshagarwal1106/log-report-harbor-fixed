#!/usr/bin/env python3
"""Programmatic numerical grader for mini_bao_distance_scale.

This checker compares the agent's output artifacts against the deterministic
reference solution. It intentionally gives high weight to the fixed analysis
configuration: the 32-bin correlation-function grid, raw and regularized
jackknife covariance matrices, covariance-weighted fit table, and core
answer.json values.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Project-standard 5% relative tolerance for deterministic numerical answer keys.
FLOAT_TOLERANCES = {
    "z_eff": 0.05,
    "r_peak_hmpc": 0.05,
    "alpha_bao": 0.05,
    "sigma_alpha_jackknife": 0.05,
    "delta_chi2_bao_vs_smooth": 0.05,
    "xi_at_105_hmpc": 0.05,
    "mean_xi_jackknife_err_90_110_hmpc": 0.05,
    "jackknife_cov_trace": 0.05,
    "weighted_dd_pairs_90_110_hmpc": 0.05,
}
INT_WEIGHTS = {
    "n_galaxies_used": 0.5,
    "n_randoms_used": 0.5,
    "n_jackknife_regions": 0.5,
}
FLOAT_WEIGHTS = {
    "z_eff": 1.0,
    "r_peak_hmpc": 1.5,
    "alpha_bao": 1.5,
    "sigma_alpha_jackknife": 8.0,
    "delta_chi2_bao_vs_smooth": 8.0,
    "xi_at_105_hmpc": 2.0,
    "mean_xi_jackknife_err_90_110_hmpc": 2.0,
    "jackknife_cov_trace": 2.0,
    "weighted_dd_pairs_90_110_hmpc": 1.5,
}
INT_KEYS = list(INT_WEIGHTS)
FIGURES = ["sky_coverage.png", "correlation_function.png", "bao_fit.png", "jackknife_alpha.png"]
REQUIRED_CORR_COLUMNS = ["r_hmpc", "xi", "xi_jackknife_err", "dd_weighted_raw", "dr_weighted_raw", "rr_weighted_raw"]
REQUIRED_FIT_COLUMNS = ["r_hmpc", "xi", "xi_jackknife_err", "smooth_model", "bao_model"]
N_BINS = 32
N_JACKKNIFE = 16
TABLE_RTOL = 0.05


def task_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def default_results_dir() -> Path:
    return Path(os.environ.get("SCI_RESULTS_DIR", "/home/agent/results"))


def default_golden_path() -> Path:
    candidates = [
        task_dir() / "solution" / "answer.json",
        Path("/solution/answer.json"),
        Path(__file__).resolve().parent / "fixtures" / "answer.json",
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[-1]


def resolve_golden_path(golden: Path | None, reference: Path | None) -> Path:
    candidates: list[Path] = []
    for path in [golden, reference]:
        if path is None:
            continue
        if path.is_dir():
            candidates.extend([path / "answer.json", path / "solution" / "answer.json"])
        else:
            candidates.append(path)
    candidates.append(default_golden_path())
    for path in candidates:
        if path.exists():
            return path
    return candidates[-1]


def resolve_golden_dir(golden_path: Path, reference: Path | None) -> Path:
    candidates: list[Path] = []
    if reference is not None:
        candidates.extend([reference, reference / "solution", reference / "fixtures"])
    candidates.extend([
        golden_path.parent,
        task_dir() / "solution",
        Path("/solution"),
        Path("/tests/reference"),
        Path("/tests/reference/solution"),
        Path(__file__).resolve().parent / "fixtures",
    ])
    required = ["correlation_function.csv", "jackknife_covariance.csv", "bao_fit_curve.csv", "jackknife_alpha.csv"]
    for path in candidates:
        if path.exists() and all((path / name).exists() for name in required):
            return path
    for path in candidates:
        if path.exists():
            return path
    return golden_path.parent


def load_json(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def close(obs: float, exp: float, rtol: float) -> bool:
    return bool(np.isfinite(obs) and np.isclose(obs, exp, rtol=rtol, atol=max(1e-10, abs(exp) * rtol * 0.05)))


def score_numeric(golden: dict, candidate: dict) -> tuple[float, dict]:
    details: dict[str, Any] = {}
    total = 0.0
    possible = 0.0

    for key in INT_KEYS:
        weight = INT_WEIGHTS[key]
        possible += weight
        ok = key in candidate and isinstance(candidate[key], int) and int(candidate[key]) == int(golden[key])
        details[key] = {"score": 1.0 if ok else 0.0, "weight": weight, "expected": golden.get(key), "observed": candidate.get(key)}
        total += weight if ok else 0.0

    for key, rtol in FLOAT_TOLERANCES.items():
        weight = FLOAT_WEIGHTS[key]
        possible += weight
        try:
            obs = float(candidate[key])
            exp = float(golden[key])
            ok = close(obs, exp, rtol)
        except Exception:
            obs = candidate.get(key)
            exp = golden.get(key)
            ok = False
        details[key] = {"score": 1.0 if ok else 0.0, "weight": weight, "expected": exp, "observed": obs, "rtol": rtol}
        total += weight if ok else 0.0

    return total / possible, details


def safe_read_csv(path: Path, **kwargs) -> pd.DataFrame | None:
    try:
        return pd.read_csv(path, **kwargs)
    except Exception:
        return None


def schema_score(cols_ok: bool, rows_ok: bool) -> float:
    return float(0.5 * (1.0 if cols_ok else 0.0) + 0.5 * (1.0 if rows_ok else 0.0))


def dataframe_to_numeric_matrix(df: pd.DataFrame) -> np.ndarray:
    matrix = df.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if matrix.ndim != 2:
        return matrix
    keep_rows = ~np.all(np.isnan(matrix), axis=1)
    keep_cols = ~np.all(np.isnan(matrix), axis=0)
    return matrix[keep_rows][:, keep_cols]


def read_numeric_matrix(path: Path) -> tuple[np.ndarray, str]:
    attempts = [
        ("header_index", {"index_col": 0}),
        ("header", {}),
        ("headerless", {"header": None}),
    ]
    best: tuple[np.ndarray, str] | None = None
    errors = []
    for label, kwargs in attempts:
        try:
            matrix = dataframe_to_numeric_matrix(pd.read_csv(path, **kwargs))
            if best is None or matrix.size > best[0].size:
                best = (matrix, label)
            if matrix.shape == (N_BINS, N_BINS):
                return matrix, label
        except Exception as exc:
            errors.append(f"{label}: {exc}")
    if best is not None:
        return best
    raise ValueError("; ".join(errors) or "unreadable matrix")


def compare_vector(candidate: pd.Series, golden: pd.Series, rtol: float, atol: float = 1e-10) -> float:
    try:
        c = np.asarray(candidate, dtype=float)
        g = np.asarray(golden, dtype=float)
        if c.shape != g.shape:
            return 0.0
        return float(np.mean(np.isclose(c, g, rtol=rtol, atol=atol)))
    except Exception:
        return 0.0


def score_correlation_table(results_dir: Path, golden_dir: Path) -> tuple[float, dict]:
    path = results_dir / "correlation_function.csv"
    gpath = golden_dir / "correlation_function.csv"
    cand = safe_read_csv(path)
    if cand is None:
        return 0.0, {"exists": path.exists(), "error": "missing_or_unreadable"}
    details: dict[str, Any] = {"rows_observed": len(cand), "rows_expected": N_BINS}
    cols_ok = all(c in cand.columns for c in REQUIRED_CORR_COLUMNS)
    rows_ok = len(cand) == N_BINS
    details["required_columns"] = 1.0 if cols_ok else 0.0
    details["row_count"] = 1.0 if rows_ok else 0.0
    gold = safe_read_csv(gpath) if gpath.exists() else None
    if gold is None:
        details["reference_values"] = False
        return schema_score(cols_ok, rows_ok), details
    if not (cols_ok and rows_ok and len(gold) == N_BINS):
        return schema_score(cols_ok, rows_ok), details
    grid_score = compare_vector(cand["r_hmpc"], gold["r_hmpc"], rtol=1e-8, atol=1e-8)
    xi_score = compare_vector(cand["xi"], gold["xi"], rtol=TABLE_RTOL)
    err_score = compare_vector(cand["xi_jackknife_err"], gold["xi_jackknife_err"], rtol=TABLE_RTOL)
    dd_score = compare_vector(cand["dd_weighted_raw"], gold["dd_weighted_raw"], rtol=TABLE_RTOL)
    details.update({"grid_score": grid_score, "xi_score": xi_score, "xi_jackknife_err_score": err_score, "dd_weighted_raw_score": dd_score})
    return float(0.25 * grid_score + 0.30 * xi_score + 0.25 * err_score + 0.20 * dd_score), details


def score_covariance_matrix(path: Path, golden_path: Path, require_values: bool = True) -> tuple[float, dict]:
    try:
        cov, cov_mode = read_numeric_matrix(path)
    except Exception as exc:
        return 0.0, {"exists": path.exists(), "error": str(exc)}
    shape_ok = cov.shape == (N_BINS, N_BINS)
    sym_ok = bool(shape_ok and np.allclose(cov, cov.T, rtol=1e-7, atol=1e-10))
    diag_ok = bool(shape_ok and np.all(np.diag(cov) > 0))
    details = {"shape": list(cov.shape), "read_mode": cov_mode, "shape_ok": 1.0 if shape_ok else 0.0, "symmetric": 1.0 if sym_ok else 0.0, "positive_diag": 1.0 if diag_ok else 0.0}
    if not golden_path.exists():
        details["reference_values"] = False
        return float(0.50 * details["shape_ok"] + 0.25 * details["symmetric"] + 0.25 * details["positive_diag"]), details
    try:
        gold, _ = read_numeric_matrix(golden_path)
    except Exception:
        details["reference_values"] = False
        return float(0.50 * details["shape_ok"] + 0.25 * details["symmetric"] + 0.25 * details["positive_diag"]), details
    if not (shape_ok and gold.shape == (N_BINS, N_BINS)):
        return float((details["shape_ok"] + details["symmetric"] + details["positive_diag"]) / 3.0), details
    trace_ok = close(float(np.trace(cov)), float(np.trace(gold)), TABLE_RTOL)
    diag_score = float(np.mean(np.isclose(np.diag(cov), np.diag(gold), rtol=TABLE_RTOL, atol=1e-10))) if require_values else 1.0
    details.update({"trace_expected": float(np.trace(gold)), "trace_observed": float(np.trace(cov)), "trace_score": 1.0 if trace_ok else 0.0, "diag_score": diag_score})
    return float(0.20 * details["shape_ok"] + 0.15 * details["symmetric"] + 0.15 * details["positive_diag"] + 0.25 * (1.0 if trace_ok else 0.0) + 0.25 * diag_score), details


def score_fit_table(results_dir: Path, golden_dir: Path) -> tuple[float, dict]:
    path = results_dir / "bao_fit_curve.csv"
    gpath = golden_dir / "bao_fit_curve.csv"
    cand = safe_read_csv(path)
    if cand is None:
        return 0.0, {"exists": path.exists(), "error": "missing_or_unreadable"}
    cols_ok = all(c in cand.columns for c in REQUIRED_FIT_COLUMNS)
    rows_ok = len(cand) == N_BINS
    details = {"rows_observed": len(cand), "rows_expected": N_BINS, "required_columns": 1.0 if cols_ok else 0.0, "row_count": 1.0 if rows_ok else 0.0}
    gold = safe_read_csv(gpath) if gpath.exists() else None
    if gold is None:
        details["reference_values"] = False
        return schema_score(cols_ok, rows_ok), details
    if not (cols_ok and rows_ok and len(gold) == N_BINS):
        return schema_score(cols_ok, rows_ok), details
    grid_score = compare_vector(cand["r_hmpc"], gold["r_hmpc"], rtol=1e-8, atol=1e-8)
    smooth_score = compare_vector(cand["smooth_model"], gold["smooth_model"], rtol=TABLE_RTOL)
    bao_score = compare_vector(cand["bao_model"], gold["bao_model"], rtol=TABLE_RTOL)
    details.update({"grid_score": grid_score, "smooth_model_score": smooth_score, "bao_model_score": bao_score})
    return float(0.30 * grid_score + 0.35 * smooth_score + 0.35 * bao_score), details


def score_jackknife_alpha(results_dir: Path, golden_dir: Path) -> tuple[float, dict]:
    path = results_dir / "jackknife_alpha.csv"
    gpath = golden_dir / "jackknife_alpha.csv"
    cand = safe_read_csv(path)
    if cand is None:
        return 0.0, {"exists": path.exists(), "error": "missing_or_unreadable"}
    cols_ok = {"omitted_region_id", "alpha_bao", "r_peak_hmpc"}.issubset(cand.columns)
    rows_ok = len(cand) == N_JACKKNIFE
    details = {"rows_observed": len(cand), "rows_expected": N_JACKKNIFE, "required_columns": 1.0 if cols_ok else 0.0, "row_count": 1.0 if rows_ok else 0.0}
    gold = safe_read_csv(gpath) if gpath.exists() else None
    if gold is None:
        details["reference_values"] = False
        return schema_score(cols_ok, rows_ok), details
    if not (cols_ok and rows_ok and len(gold) == N_JACKKNIFE):
        return schema_score(cols_ok, rows_ok), details
    alpha_score = compare_vector(cand["alpha_bao"], gold["alpha_bao"], rtol=TABLE_RTOL)
    details["alpha_score"] = alpha_score
    return float(0.30 * details["required_columns"] + 0.30 * details["row_count"] + 0.40 * alpha_score), details


def score_artifacts(results_dir: Path, golden_dir: Path) -> tuple[float, dict]:
    details: dict[str, Any] = {}

    code_dir = results_dir / "code"
    py_files = list(code_dir.glob("*.py")) if code_dir.exists() else []
    code_score = 1.0 if py_files else 0.0
    details["code_files"] = {"score": code_score, "count": len(py_files)}

    fig_dir = results_dir / "figures"
    fig_scores = []
    for name in FIGURES:
        path = fig_dir / name
        ok = path.exists() and path.stat().st_size > 3000 and path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        fig_scores.append(1.0 if ok else 0.0)
        details[name] = {"score": 1.0 if ok else 0.0, "size_bytes": path.stat().st_size if path.exists() else 0}
    figure_score = float(np.mean(fig_scores)) if fig_scores else 0.0

    corr_score, corr_details = score_correlation_table(results_dir, golden_dir)
    raw_cov_score, raw_cov_details = score_covariance_matrix(results_dir / "jackknife_covariance.csv", golden_dir / "jackknife_covariance.csv")
    reg_cov_score, reg_cov_details = score_covariance_matrix(results_dir / "jackknife_covariance_regularized.csv", golden_dir / "jackknife_covariance_regularized.csv")
    fit_score, fit_details = score_fit_table(results_dir, golden_dir)
    jk_score, jk_details = score_jackknife_alpha(results_dir, golden_dir)

    details["correlation_function_csv"] = {"score": corr_score, **corr_details}
    details["jackknife_covariance_csv"] = {"score": raw_cov_score, **raw_cov_details}
    details["jackknife_covariance_regularized_csv"] = {"score": reg_cov_score, **reg_cov_details}
    details["bao_fit_curve_csv"] = {"score": fit_score, **fit_details}
    details["jackknife_alpha_csv"] = {"score": jk_score, **jk_details}

    artifact_score = (
        0.05 * code_score
        + 0.10 * figure_score
        + 0.15 * corr_score
        + 0.25 * raw_cov_score
        + 0.15 * reg_cov_score
        + 0.15 * fit_score
        + 0.15 * jk_score
    )
    return float(artifact_score), details


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-dir", type=Path, default=default_results_dir())
    parser.add_argument("--output", type=Path, default=None, help="Compatibility alias for --results-dir.")
    parser.add_argument("--golden", type=Path, default=None)
    parser.add_argument("--reference", type=Path, default=None, help="Compatibility path to reference artifacts.")
    parser.add_argument("--tolerance", type=float, default=None, help="Compatibility tolerance override for numeric checks.")
    parser.add_argument("--result-file", type=Path, default=None)
    args = parser.parse_args()

    results_dir = args.output if args.output is not None else args.results_dir
    golden_path = resolve_golden_path(args.golden, args.reference)
    if args.tolerance is not None:
        for key in FLOAT_TOLERANCES:
            FLOAT_TOLERANCES[key] = float(args.tolerance)

    details: dict[str, Any] = {}
    try:
        golden = load_json(golden_path)
        candidate = load_json(results_dir / "answer.json")
        numeric_score, numeric_details = score_numeric(golden, candidate)
        golden_dir = resolve_golden_dir(golden_path, args.reference)
        artifact_score, artifact_details = score_artifacts(results_dir, golden_dir)
        details["golden_answer"] = str(golden_path)
        details["golden_artifact_dir"] = str(golden_dir)
        score = 0.75 * numeric_score + 0.25 * artifact_score
        details["numeric"] = numeric_details
        details["artifacts"] = artifact_details
        details["numeric_score"] = numeric_score
        details["artifact_score"] = artifact_score
    except Exception as exc:
        score = 0.0
        details["error"] = str(exc)

    result = {"score": float(score), "score_fraction": float(score), "details": details}
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.result_file is not None:
        args.result_file.parent.mkdir(parents=True, exist_ok=True)
        args.result_file.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
