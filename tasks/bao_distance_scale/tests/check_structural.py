#!/usr/bin/env python3
"""Structural checks for mini_bao_distance_scale."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import pandas as pd

REQUIRED_SECTIONS = ["Context", "Data Validation", "Methods", "Results", "Uncertainty", "Limitations"]
REQUIRED_KEYS = [
    "n_galaxies_used",
    "n_randoms_used",
    "z_eff",
    "r_peak_hmpc",
    "alpha_bao",
    "sigma_alpha_jackknife",
    "delta_chi2_bao_vs_smooth",
    "xi_at_105_hmpc",
    "mean_xi_jackknife_err_90_110_hmpc",
    "jackknife_cov_trace",
    "n_jackknife_regions",
    "weighted_dd_pairs_90_110_hmpc",
]
FIGURES = ["sky_coverage.png", "correlation_function.png", "bao_fit.png", "jackknife_alpha.png"]
N_BINS = 32
N_JACKKNIFE = 16


def default_results_dir() -> Path:
    return Path(os.environ.get("SCI_RESULTS_DIR", "/home/agent/results"))


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))


def table_score(path: Path, required_columns: set[str], expected_rows: int | None = None) -> float:
    try:
        df = pd.read_csv(path)
        cols_ok = required_columns.issubset(df.columns)
        rows_ok = True if expected_rows is None else len(df) == expected_rows
        return float(0.5 * (1.0 if cols_ok else 0.0) + 0.5 * (1.0 if rows_ok else 0.0))
    except Exception:
        return 0.0


def jackknife_correlation_score(path: Path) -> float:
    try:
        df = pd.read_csv(path)
        cols = set(df.columns)
        padded = {"omitted_region_id"} | {f"xi_bin_{i:02d}" for i in range(N_BINS)}
        unpadded = {"omitted_region_id"} | {f"xi_bin_{i}" for i in range(N_BINS)}
        cols_ok = padded.issubset(cols) or unpadded.issubset(cols)
        rows_ok = len(df) == N_JACKKNIFE
        return float(0.5 * (1.0 if cols_ok else 0.0) + 0.5 * (1.0 if rows_ok else 0.0))
    except Exception:
        return 0.0


def numeric_matrix(path: Path) -> tuple[int, int] | None:
    attempts = [
        {"index_col": 0},
        {},
        {"header": None},
    ]
    best = None
    for kwargs in attempts:
        try:
            df = pd.read_csv(path, **kwargs)
            mat = df.apply(pd.to_numeric, errors="coerce").to_numpy(float)
            keep_rows = ~pd.isna(mat).all(axis=1)
            keep_cols = ~pd.isna(mat).all(axis=0)
            shape = mat[keep_rows][:, keep_cols].shape
            if shape == (N_BINS, N_BINS):
                return shape
            if best is None or shape[0] * shape[1] > best[0] * best[1]:
                best = shape
        except Exception:
            continue
    return best


def matrix_score(path: Path, expected_shape: tuple[int, int]) -> float:
    try:
        shape = numeric_matrix(path)
        return 1.0 if shape == expected_shape else 0.0
    except Exception:
        return 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-dir", type=Path, default=default_results_dir())
    parser.add_argument("--output", type=Path, default=None, help="Compatibility alias for --results-dir.")
    parser.add_argument("--reference", type=Path, default=None, help="Accepted for template compatibility; unused.")
    parser.add_argument("--tolerance", type=float, default=None, help="Accepted for template compatibility; unused.")
    parser.add_argument("--result-file", type=Path, default=None)
    parser.add_argument("--min-words", type=int, default=1200)
    args = parser.parse_args()

    results = args.output if args.output is not None else args.results_dir
    checks = {}

    report_path = results / "report.md"
    report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    wc = word_count(report_text)
    checks["report_exists"] = 1.0 if report_path.exists() else 0.0
    checks["report_word_count"] = 1.0 if wc >= args.min_words else 0.0

    section_hits = []
    previous_pos = -1
    # Accept either '# Section' or '## Section'; the prompt specifies section names, not heading depth.
    for section in REQUIRED_SECTIONS:
        match = re.search(rf"^#{{1,3}}\s+{re.escape(section)}\s*$", report_text, flags=re.MULTILINE)
        ok = match is not None and match.start() > previous_pos
        section_hits.append(1.0 if ok else 0.0)
        if match:
            previous_pos = match.start()
    checks["required_sections_in_order"] = sum(section_hits) / len(section_hits)

    answer_path = results / "answer.json"
    try:
        answer = json.loads(answer_path.read_text(encoding="utf-8"))
        keys_ok = [1.0 if key in answer else 0.0 for key in REQUIRED_KEYS]
        type_ok = []
        for key in REQUIRED_KEYS:
            if key not in answer:
                type_ok.append(0.0)
            elif key.startswith("n_"):
                type_ok.append(1.0 if isinstance(answer[key], int) else 0.0)
            else:
                type_ok.append(1.0 if isinstance(answer[key], (int, float)) else 0.0)
        checks["answer_keys"] = sum(keys_ok) / len(keys_ok)
        checks["answer_types"] = sum(type_ok) / len(type_ok)
    except Exception:
        checks["answer_keys"] = 0.0
        checks["answer_types"] = 0.0

    code_dir = results / "code"
    checks["code_dir"] = 1.0 if code_dir.exists() and list(code_dir.glob("*.py")) else 0.0

    checks["correlation_function_csv"] = table_score(
        results / "correlation_function.csv",
        {"r_hmpc", "xi", "xi_jackknife_err", "dd_weighted_raw", "dr_weighted_raw", "rr_weighted_raw"},
        N_BINS,
    )
    checks["bao_fit_curve_csv"] = table_score(
        results / "bao_fit_curve.csv",
        {"r_hmpc", "xi", "xi_jackknife_err", "smooth_model", "bao_model"},
        N_BINS,
    )
    checks["jackknife_alpha_csv"] = table_score(
        results / "jackknife_alpha.csv",
        {"omitted_region_id", "alpha_bao", "r_peak_hmpc"},
        N_JACKKNIFE,
    )
    checks["jackknife_correlation_csv"] = jackknife_correlation_score(results / "jackknife_correlation.csv")
    checks["jackknife_covariance_csv"] = matrix_score(results / "jackknife_covariance.csv", (N_BINS, N_BINS))
    checks["jackknife_covariance_regularized_csv"] = matrix_score(results / "jackknife_covariance_regularized.csv", (N_BINS, N_BINS))

    fig_scores = []
    for name in FIGURES:
        path = results / "figures" / name
        fig_scores.append(1.0 if path.exists() and path.stat().st_size > 3000 else 0.0)
    checks["figures"] = sum(fig_scores) / len(fig_scores)

    score = sum(checks.values()) / len(checks)
    result = {"score": float(score), "score_fraction": float(score), "details": checks, "word_count": wc}
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.result_file is not None:
        args.result_file.parent.mkdir(parents=True, exist_ok=True)
        args.result_file.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
