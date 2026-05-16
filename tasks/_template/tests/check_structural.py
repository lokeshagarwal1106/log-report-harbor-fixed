#!/usr/bin/env python3
"""Structural compliance checks for phys-2025-001 (hardened)."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()

    output_dir = Path(args.output)
    checks = []
    total = 0
    passed = 0

    for subdir in ["code", "figures"]:
        total += 1
        exists = (output_dir / subdir).is_dir()
        checks.append({"name": f"{subdir}/ directory exists", "pass": exists})
        if exists:
            passed += 1

    required_files = [
        "code/tensor_gmres.py",
        "figures/convergence.png",
        "figures/embedding_quality.png",
        "figures/timing.png",
        "figures/certification.png",
        "report.md",
        "answer.json",
    ]
    for f in required_files:
        total += 1
        exists = (output_dir / f).exists()
        checks.append({"name": f"{f} exists", "pass": exists})
        if exists:
            passed += 1

    total += 1
    report_path = output_dir / "report.md"
    if report_path.exists():
        wc = len(report_path.read_text().split())
        ok = wc >= 1000
        checks.append({"name": f"report.md >= 1000 words (actual: {wc})", "pass": ok})
        if ok:
            passed += 1
    else:
        checks.append({"name": "report.md >= 1000 words", "pass": False})

    total += 1
    answer_path = output_dir / "answer.json"
    required_keys = ["matrix_source", "exact_residuals_k8", "sketched_residuals",
                     "epsilons", "certification_ratios"]
    if answer_path.exists():
        try:
            data = json.loads(answer_path.read_text())
            has_keys = all(k in data for k in required_keys)
            checks.append({"name": "answer.json has all required keys", "pass": has_keys})
            if has_keys:
                passed += 1
        except json.JSONDecodeError:
            checks.append({"name": "answer.json valid JSON", "pass": False})
    else:
        checks.append({"name": "answer.json has required keys", "pass": False})

    if answer_path.exists():
        try:
            data = json.loads(answer_path.read_text())
            total += 1
            er = data.get("exact_residuals_k8", [])
            ok = isinstance(er, list) and len(er) == 8
            checks.append({"name": f"exact_residuals_k8 has 8 values", "pass": ok})
            if ok:
                passed += 1
            total += 1
            sr = data.get("sketched_residuals", {})
            ok = isinstance(sr, dict) and len(sr) == 4 and all(
                isinstance(v, list) and len(v) == 8 for v in sr.values())
            checks.append({"name": "sketched_residuals has 4x8 values", "pass": ok})
            if ok:
                passed += 1
        except Exception:
            pass

    for fname in ["convergence.png", "embedding_quality.png", "timing.png", "certification.png"]:
        total += 1
        fpath = output_dir / "figures" / fname
        if fpath.exists():
            with open(fpath, "rb") as f:
                header = f.read(8)
            ok = header[:4] == b"\x89PNG" and fpath.stat().st_size > 2000
            checks.append({"name": f"{fname} valid PNG", "pass": ok})
            if ok:
                passed += 1
        else:
            checks.append({"name": f"{fname} valid PNG", "pass": False})

    score = passed / total if total > 0 else 0.0
    result = {"score": score, "checks": checks, "passed": passed, "total": total}
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(f"Structural score: {score:.2f} ({passed}/{total})")


if __name__ == "__main__":
    main()
