#!/usr/bin/env python3
"""Structural gates for adaptive_gradient_mppt_pv_low_power.

Pure yes/no shape checks against the agent's results directory, mirroring only
requirements stated in instruction.md: required files exist, answer.json
parses with exactly the 16 required keys and the right types, the three CSV
tables have the required columns and row counts, metrics.csv covers the exact
3 x 3 algorithm/profile grid, the four figures are real non-trivial PNGs, the
report has the five mandated sections in order and meets the 1200-word floor,
and at least one test_*.py self-test with a test function exists. No science
here; correctness is owned by check_programmatic.py and the rubric.

Score is the unweighted fraction of gates passed.

CLI:
    python3 check_structural.py --output <results_dir> --result-file <out.json>
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import re
import sys
from pathlib import Path

REQUIRED_KEYS = [
    "pmpp_stc_mw",
    "vmpp_stc_mv",
    "n_local_maxima_psc",
    "p_gmpp_psc_mw",
    "baseline_eta_step_pct",
    "adaptive_eta_step_pct",
    "baseline_eta_ramp_pct",
    "adaptive_eta_ramp_pct",
    "baseline_eta_psc_pct",
    "adaptive_eta_psc_pct",
    "adaptive_init_eta_psc_pct",
    "baseline_ttrack_step_ms",
    "adaptive_ttrack_step_ms",
    "fom_baseline_mean",
    "fom_adaptive_mean",
    "acceptance_criteria_met",
]
FLOAT_KEYS = [k for k in REQUIRED_KEYS
              if k not in ("n_local_maxima_psc", "acceptance_criteria_met")]
ORDERED_HEADINGS = ("Algorithm overview", "Implementation", "Results",
                    "Verification", "Limitations")
MIN_WORDS = 1200
FIGURES = ("pv_curves.png", "mppt_step_trace.png", "mppt_psc_trace.png",
           "fom_comparison.png")
CURVE_COLUMNS = {"v_v", "i_a", "p_w"}
METRICS_COLUMNS = {"algorithm", "profile", "eta_pct", "ttrack_ms",
                   "delta_p_ss_pct", "x_comp", "fom"}
EXPECTED_ALGORITHMS = {"baseline", "adaptive", "adaptive_init"}
EXPECTED_PROFILES = {"step", "en50530_ramp", "psc"}
N_METRICS_ROWS = 9
N_IV_MIN_ROWS = 200
N_PSC_MIN_ROWS = 400
_TEST_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+test_\w+\s*\(", re.MULTILINE)


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None


def _read_csv(path: Path) -> list[dict[str, str]] | None:
    try:
        with path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return None


def _is_real_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_finite_number(x) -> bool:
    return _is_real_number(x) and math.isfinite(float(x))


def _valid_png(path: Path) -> bool:
    """Require a real, non-trivial PNG rather than path existence only."""
    try:
        if path.stat().st_size < 2048:
            return False
        header = path.read_bytes()[:24]
    except Exception:
        return False
    if len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    if header[12:16] != b"IHDR":
        return False
    width = int.from_bytes(header[16:20], "big")
    height = int.from_bytes(header[20:24], "big")
    return width >= 300 and height >= 200


def _count_test_functions(tests_dir: Path) -> int:
    """Count `def test_*` declarations (including unittest methods) across
    every .py file under tests_dir. AST walk with a regex fallback."""
    if not tests_dir.is_dir():
        return 0
    total = 0
    for path in sorted(tests_dir.rglob("*.py")):
        if not path.is_file():
            continue
        text = _read_text(path)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and node.name.startswith("test_"):
                    total += 1
        except Exception:
            total += len(_TEST_DEF_RE.findall(text))
    return total


def _heading_positions(text: str) -> list[int | None]:
    positions: list[int | None] = []
    for h in ORDERED_HEADINGS:
        m = re.search(r"^#{1,6}\s+" + re.escape(h) + r"\s*$", text,
                      flags=re.MULTILINE | re.IGNORECASE)
        positions.append(m.start() if m else None)
    return positions


def compute_gates(results_dir: Path) -> list[tuple[str, bool]]:
    gates: list[tuple[str, bool]] = []

    code_dir = results_dir / "code"
    has_code_module = code_dir.is_dir() and any(
        p.suffix == ".py" for p in code_dir.iterdir() if p.is_file())
    gates.append(("code/ contains at least one .py module", has_code_module))

    api_path = results_dir / "code" / "mppt_benchmark.py"
    gates.append(("code/mppt_benchmark.py exists", api_path.is_file()))

    answer_path = results_dir / "answer.json"
    gates.append(("answer.json exists at the prescribed path", answer_path.is_file()))
    answer = _load_json(answer_path)
    gates.append(("answer.json parses as a JSON object", isinstance(answer, dict)))

    have_all = isinstance(answer, dict) and all(k in answer for k in REQUIRED_KEYS)
    gates.append(("answer.json contains all 16 required keys", have_all))
    exact_keys = isinstance(answer, dict) and set(answer.keys()) == set(REQUIRED_KEYS)
    gates.append(("answer.json contains exactly the 16 required keys (no extras)", exact_keys))

    floats_ok = isinstance(answer, dict) and all(
        _is_finite_number(answer.get(k)) for k in FLOAT_KEYS)
    gates.append(("all 14 float keys are finite numbers", floats_ok))
    n_local = answer.get("n_local_maxima_psc") if isinstance(answer, dict) else None
    gates.append(("n_local_maxima_psc is an int",
                  isinstance(n_local, int) and not isinstance(n_local, bool)))
    acc = answer.get("acceptance_criteria_met") if isinstance(answer, dict) else None
    gates.append(("acceptance_criteria_met is a boolean", isinstance(acc, bool)))

    for fig in FIGURES:
        gates.append((f"figures/{fig} is a valid non-trivial PNG",
                      _valid_png(results_dir / "figures" / fig)))

    iv_rows = _read_csv(results_dir / "iv_curve_stc.csv")
    gates.append(("iv_curve_stc.csv parses with columns v_v,i_a,p_w",
                  bool(iv_rows) and CURVE_COLUMNS <= set(iv_rows[0].keys())))
    gates.append((f"iv_curve_stc.csv has at least {N_IV_MIN_ROWS} rows",
                  bool(iv_rows) and len(iv_rows) >= N_IV_MIN_ROWS))

    psc_rows = _read_csv(results_dir / "pv_curve_psc.csv")
    gates.append(("pv_curve_psc.csv parses with columns v_v,i_a,p_w",
                  bool(psc_rows) and CURVE_COLUMNS <= set(psc_rows[0].keys())))
    gates.append((f"pv_curve_psc.csv has at least {N_PSC_MIN_ROWS} rows",
                  bool(psc_rows) and len(psc_rows) >= N_PSC_MIN_ROWS))

    metrics_rows = _read_csv(results_dir / "metrics.csv")
    gates.append(("metrics.csv parses with the 7 required columns",
                  bool(metrics_rows) and METRICS_COLUMNS <= set(metrics_rows[0].keys())))
    gates.append((f"metrics.csv has exactly {N_METRICS_ROWS} rows",
                  bool(metrics_rows) and len(metrics_rows) == N_METRICS_ROWS))
    coverage_ok = False
    if metrics_rows and len(metrics_rows) == N_METRICS_ROWS:
        observed = {(str(r.get("algorithm", "")).strip(), str(r.get("profile", "")).strip())
                    for r in metrics_rows}
        expected = {(a, p) for a in EXPECTED_ALGORITHMS for p in EXPECTED_PROFILES}
        coverage_ok = observed == expected
    gates.append(("metrics.csv covers the exact 3 x 3 algorithm/profile grid "
                  "with the mandated labels", coverage_ok))

    report_path = results_dir / "report.md"
    gates.append(("report.md exists at the prescribed path", report_path.is_file()))
    report_text = _read_text(report_path) if report_path.is_file() else None
    if report_text is not None:
        word_count = len(re.findall(r"\b[\w'-]+\b", report_text))
        gates.append((f"report.md word count >= {MIN_WORDS}", word_count >= MIN_WORDS))
        positions = _heading_positions(report_text)
        for h, pos in zip(ORDERED_HEADINGS, positions):
            gates.append((f"report.md has heading '{h}'", pos is not None))
        all_present = all(p is not None for p in positions)
        in_order = all_present and positions == sorted(positions)  # type: ignore[arg-type]
        gates.append(("report.md headings appear in the mandated order", in_order))
    else:
        gates.append((f"report.md word count >= {MIN_WORDS}", False))
        for h in ORDERED_HEADINGS:
            gates.append((f"report.md has heading '{h}'", False))
        gates.append(("report.md headings appear in the mandated order", False))

    tests_dir = results_dir / "tests"
    test_files = sorted(tests_dir.glob("test_*.py")) if tests_dir.is_dir() else []
    gates.append(("tests/ contains at least one test_*.py self-test file",
                  len(test_files) >= 1))
    gates.append(("tests/ defines at least one test function",
                  _count_test_functions(tests_dir) >= 1))

    return gates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path,
                        help="Agent results directory.")
    parser.add_argument("--result-file", required=True, type=Path,
                        help="Path to write the JSON result.")
    args = parser.parse_args()

    gates = compute_gates(args.output)
    n_pass = sum(1 for _, ok in gates if ok)
    n_total = len(gates)
    score = (n_pass / n_total) if n_total else 0.0

    result = {
        "score": round(score, 6),
        "gates_passed": n_pass,
        "gates_total": n_total,
        "gates": {name: bool(ok) for name, ok in gates},
    }
    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8")

    for name, ok in gates:
        sys.stderr.write(f"[structural] {'PASS' if ok else 'FAIL'}  {name}\n")
    sys.stderr.write(f"[structural] {n_pass}/{n_total} -> score={score:.6f}\n")


if __name__ == "__main__":
    main()
