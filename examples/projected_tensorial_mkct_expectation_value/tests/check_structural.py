#!/usr/bin/env python3
"""Structural gates for projected_tensorial_mkct_expectation_value.

Pure yes/no checks against the agent's results directory: required files exist,
answer.json parses, required keys are present with the right type/shape, Q is
rounded to 6 decimal places, report.md exists with the four mandated section
headings in the prescribed order and meets the word-count floor, and the tests
directory contains at least 2 .py files.

Score is the unweighted fraction of gates passed.

CLI:
    python3 check_structural.py --output <results_dir> --result-file <out.json>
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import re
import sys
from pathlib import Path

REQUIRED_KEYS = ["K1_0", "K2_0", "n_stable_modes", "K1_final", "C_final", "Q"]
MATRIX_KEYS = ("K1_0", "K2_0", "K1_final", "C_final")
ORDERED_HEADINGS = ("Context", "Methods", "Results", "Discussion")
MIN_WORDS = 1000
MIN_TEST_FUNCTIONS = 2
_TEST_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+test_\w+\s*\(", re.MULTILINE)


def _count_test_functions(tests_dir: Path) -> int:
    """Count self-tests across every .py file under tests_dir (recursive). The
    instruction requires "at least two self-tests" without prescribing a naming
    convention, so accept any of: `def test_*` declarations (pytest / unittest
    style, incl. methods), or — for a file with no such declarations — a bare
    executable assertion script, which counts as one self-test per file when it
    contains at least one `assert`. Prefer AST; fall back to a regex line scan
    when ast.parse fails (e.g. on a syntactically invalid test file)."""
    if not tests_dir.is_dir():
        return 0
    total = 0
    for path in sorted(tests_dir.rglob("*.py")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        file_defs = 0
        parsed = False
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and node.name.startswith("test_"):
                    file_defs += 1
            parsed = True
            if file_defs == 0 and any(isinstance(n, ast.Assert) for n in ast.walk(tree)):
                file_defs = 1  # executable assertion script counts as one self-test
        except Exception:
            parsed = False
        if not parsed:
            file_defs = len(_TEST_DEF_RE.findall(text))
        total += file_defs
    return total


def _is_real_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_finite_number(x) -> bool:
    return _is_real_number(x) and math.isfinite(float(x))


def _is_two_by_two_float_list(v) -> bool:
    if not (isinstance(v, list) and len(v) == 2):
        return False
    for row in v:
        if not (isinstance(row, list) and len(row) == 2):
            return False
        for e in row:
            if not _is_real_number(e):
                return False
    return True


def _has_six_decimal_rounding(x) -> bool:
    """True when x equals round(x, 6) at machine precision; the prompt asks for
    Q to be rounded to 6 decimal places. Tolerates the FP noise that round()
    itself introduces (about 1e-12)."""
    if not _is_finite_number(x):
        return False
    xf = float(x)
    return abs(xf - round(xf, 6)) <= 1e-9


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _find_heading_positions(text: str) -> list[int | None]:
    """Match `# H`, `## H`, ..., `###### H` lines (markdown ATX headings) for
    each ordered heading. Returns the start offset of the matched line, or None
    if missing."""
    positions: list[int | None] = []
    for h in ORDERED_HEADINGS:
        m = re.search(r"^#{1,6}\s+" + re.escape(h) + r"\s*$", text, flags=re.MULTILINE)
        positions.append(m.start() if m else None)
    return positions


def _results_section(text: str) -> str | None:
    """Return the body of the Results section: the substring from the line
    after the `## Results` heading up to (but not including) the next ATX
    heading at the same or shallower level. None if Results is missing."""
    m = re.search(r"^(#{1,6})\s+Results\s*$", text, flags=re.MULTILINE)
    if not m:
        return None
    level = len(m.group(1))
    start = m.end()
    # End at the next heading of equal or shallower depth.
    end_re = re.compile(r"^#{1," + str(level) + r"}\s+\S", flags=re.MULTILINE)
    end_m = end_re.search(text, pos=start)
    return text[start:end_m.start()] if end_m else text[start:]


_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _results_contains_q_six_decimals(results_text: str, q_value) -> bool:
    """True iff the Results body contains a numeric token equal to round(q,6).
    Accepts any format that prints at least 6 decimal places of the rounded
    value (e.g. 0.421008, 0.4210080, 0.42100846). Tolerates float noise."""
    if not isinstance(q_value, (int, float)) or isinstance(q_value, bool):
        return False
    if not math.isfinite(float(q_value)):
        return False
    target = round(float(q_value), 6)
    for token in _NUMBER_RE.findall(results_text):
        # Require at least 6 decimal digits in the printed form.
        if "." not in token:
            continue
        decimals = token.split(".", 1)[1]
        if "e" in decimals or "E" in decimals:
            decimals = decimals.split("e", 1)[0].split("E", 1)[0]
        if len(decimals) < 6:
            continue
        try:
            val = float(token)
        except ValueError:
            continue
        if math.isclose(val, target, abs_tol=5e-7):
            return True
    return False


def _results_contains_n_stable_modes(results_text: str, n_value) -> bool:
    """True iff the Results body contains the integer value of n_stable_modes
    as a standalone token (whole-word match, so `4` matches but `40` doesn't)."""
    if not isinstance(n_value, int) or isinstance(n_value, bool):
        return False
    return re.search(rf"(?<!\d){re.escape(str(n_value))}(?!\d)", results_text) is not None


def compute_gates(results_dir: Path) -> list[tuple[str, bool]]:
    gates: list[tuple[str, bool]] = []

    code_dir = results_dir / "code"
    tests_dir = results_dir / "tests"
    report_path = results_dir / "report.md"
    answer_path = results_dir / "answer.json"

    has_code_module = code_dir.is_dir() and any(
        p.suffix == ".py" for p in code_dir.iterdir() if p.is_file()
    )
    gates.append(("code/ contains at least one .py module [A1]", has_code_module))

    answer_exists = answer_path.is_file()
    gates.append(("answer.json exists at the prescribed path [A6]", answer_exists))

    answer = _load_json(answer_path) if answer_exists else None
    gates.append(("answer.json parses as JSON [A7]", isinstance(answer, dict)))

    have_all_keys = isinstance(answer, dict) and all(k in answer for k in REQUIRED_KEYS)
    gates.append(("answer.json contains all six required keys [A8/A11/A14/A17/A20/A23/A28]", have_all_keys))

    K1_0_ok = isinstance(answer, dict) and _is_two_by_two_float_list(answer.get("K1_0"))
    gates.append(("K1_0 is a 2x2 list of float [A9]", K1_0_ok))

    K2_0_ok = isinstance(answer, dict) and _is_two_by_two_float_list(answer.get("K2_0"))
    gates.append(("K2_0 is a 2x2 list of float [A12]", K2_0_ok))

    K1_final_ok = isinstance(answer, dict) and _is_two_by_two_float_list(answer.get("K1_final"))
    gates.append(("K1_final is a 2x2 list of float [A18]", K1_final_ok))

    C_final_ok = isinstance(answer, dict) and _is_two_by_two_float_list(answer.get("C_final"))
    gates.append(("C_final is a 2x2 list of float [A21]", C_final_ok))

    n_modes_ok = isinstance(answer, dict) and isinstance(answer.get("n_stable_modes"), int) \
        and not isinstance(answer.get("n_stable_modes"), bool)
    gates.append(("n_stable_modes is an int [A15]", n_modes_ok))

    Q_ok = isinstance(answer, dict) and _is_real_number(answer.get("Q"))
    gates.append(("Q is a float [A24]", Q_ok))

    Q_rounded = isinstance(answer, dict) and _has_six_decimal_rounding(answer.get("Q"))
    gates.append(("Q is rounded to 6 decimal places [A26]", Q_rounded))

    if isinstance(answer, dict):
        def _all_finite(v) -> bool:
            if _is_real_number(v):
                return _is_finite_number(v)
            if isinstance(v, list):
                return all(_all_finite(e) for e in v)
            return False
        finite_ok = all(_all_finite(answer.get(k)) for k in REQUIRED_KEYS)
    else:
        finite_ok = False
    gates.append(("all six answer.json values are finite (no NaN/Inf) [A30]", finite_ok))

    tests_listing = [p for p in tests_dir.rglob("*.py") if p.is_file()] \
        if tests_dir.is_dir() else []
    gates.append(("tests/ contains at least one .py self-test file [A36]", len(tests_listing) >= 1))
    n_test_functions = _count_test_functions(tests_dir)
    gates.append((f"tests/ contains at least {MIN_TEST_FUNCTIONS} self-tests "
                  f"(test_* functions or assertion scripts) [A37]",
                  n_test_functions >= MIN_TEST_FUNCTIONS))

    report_exists = report_path.is_file()
    gates.append(("report.md exists at the prescribed path [A40]", report_exists))

    report_text = _read_text(report_path) if report_exists else None
    if report_text is not None:
        word_count = len(report_text.split())
        gates.append((f"report.md word count >= {MIN_WORDS} [A41]", word_count >= MIN_WORDS))
        positions = _find_heading_positions(report_text)
        gates.append(("report.md has heading 'Context' [A42]", positions[0] is not None))
        gates.append(("report.md has heading 'Methods' [A43]", positions[1] is not None))
        gates.append(("report.md has heading 'Results' [A44]", positions[2] is not None))
        gates.append(("report.md has heading 'Discussion' [A45]", positions[3] is not None))
        all_present = all(p is not None for p in positions)
        in_order = all_present and positions == sorted(positions)  # type: ignore[arg-type]
        gates.append(("report.md headings appear in order Context/Methods/Results/Discussion [A46]", in_order))

        # Results-section content commitments from instruction.md §5: Q is
        # reported to >=6 decimal places, and n_stable_modes is stated.
        results_body = _results_section(report_text)
        committed_q = answer.get("Q") if isinstance(answer, dict) else None
        committed_n = answer.get("n_stable_modes") if isinstance(answer, dict) else None
        q_in_results = results_body is not None and _results_contains_q_six_decimals(results_body, committed_q)
        n_in_results = results_body is not None and _results_contains_n_stable_modes(results_body, committed_n)
        gates.append(("report.md Results section reports Q to >=6 decimal places [A47]", q_in_results))
        gates.append(("report.md Results section states n_stable_modes [A48]", n_in_results))
    else:
        gates.append((f"report.md word count >= {MIN_WORDS} [A41]", False))
        gates.append(("report.md has heading 'Context' [A42]", False))
        gates.append(("report.md has heading 'Methods' [A43]", False))
        gates.append(("report.md has heading 'Results' [A44]", False))
        gates.append(("report.md has heading 'Discussion' [A45]", False))
        gates.append(("report.md headings appear in order Context/Methods/Results/Discussion [A46]", False))
        gates.append(("report.md Results section reports Q to >=6 decimal places [A47]", False))
        gates.append(("report.md Results section states n_stable_modes [A48]", False))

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
