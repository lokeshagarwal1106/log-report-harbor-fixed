#!/usr/bin/env python3
"""Programmatic verification for phys-2025-001 (hardened).

Checks ~50 numerical values across exact/sketched residuals, epsilons, and certification ratios.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

# Reference values computed from oracle solution against cavity05
REFERENCE = {
    "matrix_source": "DRIVCAV/cavity05",
    "matrix_dimension": 1182,
    "submatrix_dimension": 60,
    "tensor_shape": [6, 10, 3],
    "exact_residuals_k8": [
        8.7583099372, 6.9656403594, 5.6619021106, 5.0362176422,
        4.6183347381, 4.5398387239, 4.5206698523, 4.5115494658,
    ],
    "sketched_residuals": {
        "ell_4": [4.7279354616, 4.4129359923, 3.8537700533, 2.5418641893,
                  2.0998175477, 2.0875852549, 1.9646884859, 1.9589606500],
        "ell_8": [8.0248117987, 6.2337473728, 4.7646844087, 4.0378750248,
                  3.7431914941, 3.6819801766, 3.6322716798, 3.6200292058],
        "ell_16": [9.1217701621, 6.8832068109, 5.6691209200, 4.4001485898,
                   4.1488344431, 4.1009506480, 4.0536507166, 4.0502576531],
        "ell_32": [8.3067787133, 6.5242760621, 5.5404785473, 5.0060115646,
                   4.6567645815, 4.5487956162, 4.5366910996, 4.5029957769],
    },
    "epsilons": {
        "ell_4": 0.8665231248,
        "ell_8": 0.8655305701,
        "ell_16": 0.5361534773,
        "ell_32": 0.5995660677,
    },
    "certification_ratios": {
        "ell_4": 8.612192,
        "ell_8": 4.641978,
        "ell_16": 2.027091,
        "ell_32": 2.002442,
    },
}


def check_answer(output_dir: Path, tol: float, tol_residuals: float) -> dict:
    results = {"checks": [], "score": 0.0}
    answer_path = output_dir / "answer.json"

    if not answer_path.exists():
        results["checks"].append({"name": "answer.json exists", "pass": False})
        return results

    try:
        data = json.loads(answer_path.read_text())
    except Exception as e:
        results["checks"].append({"name": "answer.json valid", "pass": False, "error": str(e)})
        return results

    results["checks"].append({"name": "answer.json exists and valid", "pass": True})
    results["score"] += 0.03

    # Matrix metadata (0.05)
    for key in ["matrix_source", "matrix_dimension", "submatrix_dimension"]:
        ref = REFERENCE[key]
        val = data.get(key)
        ok = str(val) == str(ref)
        results["checks"].append({"name": f"{key}={val} (ref={ref})", "pass": ok})
        if ok:
            results["score"] += 0.017

    # Exact residuals (0.20)
    ref_exact = REFERENCE["exact_residuals_k8"]
    agent_exact = data.get("exact_residuals_k8", [])
    if isinstance(agent_exact, list) and len(agent_exact) == 8:
        n_match = sum(1 for a, r in zip(agent_exact, ref_exact)
                      if abs(float(a) - r) / max(abs(r), 1e-10) < tol_residuals)
        results["checks"].append({"name": f"exact_residuals: {n_match}/8 within tol", "pass": n_match == 8})
        results["score"] += 0.20 * (n_match / 8)
    else:
        results["checks"].append({"name": "exact_residuals: wrong format", "pass": False})

    # Sketched residuals (0.30 total)
    sr = data.get("sketched_residuals", {})
    total_sr_match = 0
    total_sr = 32
    for key, ref_vals in REFERENCE["sketched_residuals"].items():
        agent_vals = sr.get(key, [])
        if isinstance(agent_vals, list) and len(agent_vals) == 8:
            n = sum(1 for a, r in zip(agent_vals, ref_vals)
                    if abs(float(a) - r) / max(abs(r), 1e-10) < tol_residuals)
            total_sr_match += n
            results["checks"].append({"name": f"sketched_{key}: {n}/8", "pass": n == 8})
        else:
            results["checks"].append({"name": f"sketched_{key}: wrong format", "pass": False})
    results["score"] += 0.30 * (total_sr_match / total_sr)

    # Epsilons (0.15)
    eps = data.get("epsilons", {})
    n_eps = 0
    for key, ref_val in REFERENCE["epsilons"].items():
        val = eps.get(key)
        ok = val is not None and abs(float(val) - ref_val) / max(abs(ref_val), 1e-10) < tol
        if ok:
            n_eps += 1
        results["checks"].append({"name": f"eps_{key}={val} (ref={ref_val:.4f})", "pass": ok})
    results["score"] += 0.15 * (n_eps / 4)

    # Certification ratios (0.12)
    cr = data.get("certification_ratios", {})
    n_cr = 0
    for key, ref_val in REFERENCE["certification_ratios"].items():
        val = cr.get(key)
        ok = val is not None and abs(float(val) - ref_val) / max(abs(ref_val), 1e-10) < tol
        if ok:
            n_cr += 1
        results["checks"].append({"name": f"rho_{key}={val} (ref={ref_val:.4f})", "pass": ok})
    results["score"] += 0.12 * (n_cr / 4)

    return results


def check_code(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    code_path = output_dir / "code" / "tensor_gmres.py"
    if not code_path.exists():
        results["checks"].append({"name": "tensor_gmres.py exists", "pass": False})
        return results
    try:
        proc = subprocess.run(
            [sys.executable, "-c",
             f"import sys; sys.path.insert(0,'{code_path.parent}'); import tensor_gmres"],
            capture_output=True, text=True, timeout=30)
        ok = proc.returncode == 0
        results["checks"].append({"name": "tensor_gmres.py imports", "pass": ok})
        if ok:
            results["score"] += 0.07
    except subprocess.TimeoutExpired:
        results["checks"].append({"name": "tensor_gmres.py imports", "pass": False})
    return results


def check_figures(output_dir: Path) -> dict:
    results = {"checks": [], "score": 0.0}
    for fname in ["convergence.png", "embedding_quality.png", "timing.png", "certification.png"]:
        fpath = output_dir / "figures" / fname
        if fpath.exists():
            with open(fpath, "rb") as f:
                header = f.read(8)
            ok = header[:4] == b"\x89PNG" and fpath.stat().st_size > 2000
            results["checks"].append({"name": f"{fname} valid", "pass": ok})
            if ok:
                results["score"] += 0.025
        else:
            results["checks"].append({"name": f"{fname} exists", "pass": False})
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    # Accepted for canonical-test.sh compatibility; reference values are inlined
    # in REFERENCE above so the flag is optional.
    parser.add_argument("--reference", required=False, default=None)
    parser.add_argument("--tolerance", type=float, default=0.01)
    parser.add_argument("--result-file", required=True)
    # Accepted for canonical-test.sh compatibility; structural fold deferred.
    parser.add_argument("--structural-result", required=False, default=None)
    args = parser.parse_args()

    output_dir = Path(args.output)
    tol = args.tolerance  # relative tolerance
    tol_residuals = tol  # same relative tolerance for residuals

    answer_result = check_answer(output_dir, tol, tol_residuals)
    code_result = check_code(output_dir)
    figure_result = check_figures(output_dir)

    total_score = answer_result["score"] + code_result["score"] + figure_result["score"]
    result = {
        "score": min(total_score, 1.0),
        "answer_checks": answer_result,
        "code_checks": code_result,
        "figure_checks": figure_result,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"Programmatic score: {result['score']:.2f}")


if __name__ == "__main__":
    main()
