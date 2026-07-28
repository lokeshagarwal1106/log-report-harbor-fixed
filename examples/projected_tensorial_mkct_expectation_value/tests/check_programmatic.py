#!/usr/bin/env python3
"""Programmatic numeric + executable checks for projected_tensorial_mkct_expectation_value.

Per the Code Generation grader spec, programmatic invokes the agent's
module on held-out inputs:

  1. Import the module(s) in results/code/ and locate the public callable
     `projected_tensorial_mkct_expectation_value`.
  2. Confirm it accepts the 7 documented inputs and returns a dict (signature + arity).
  3. Confirm it runs deterministically (two calls produce equal output).
  4. Confirm the three ValueError invariants by calling the module-level
     `validate_time_grid(dt, T)` helper specified by the prompt: dt <= 0,
     T < 0, and T not an integer multiple of dt each raise ValueError.
  5. Compare the six golden values from solution/answer.json against the
     agent's results/answer.json. Matrix keys are checked element-wise within
     MATRIX_RTOL (5%) with partial credit; the scalar Q is checked at
     Q_RTOL = 0.01; n_stable_modes must match exactly.

Reference values are INLINED from the golden artifacts and never imported
from solve.py. The structural gates (file existence, schema, types) are
owned by check_structural.py; this script grades correctness.

CLI:
    python3 check_programmatic.py --output <results_dir> --result-file <out>
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

# -- Inlined golden references (from solution/answer.json, baked from solve.py)
# Visible reference inputs are the ones printed in instruction.md Section 1.
REF_OMEGA1: list[list[float]] = [[-0.5, 0.0], [0.0, 0.1]]
REF_OMEGA2: list[list[float]] = [[-0.1, -0.3], [0.3, 0.4]]
REF_OMEGA3: list[list[float]] = [[0.07, -0.02], [-0.16, 0.07]]
REF_DT: float = 0.005
REF_T: float = 2.0
REF_A: list[float] = [0.6, 0.8]
REF_SIGMA0: list[float] = [1.0, 0.0]

GOLD_Q: float = 0.421008
GOLD_N_STABLE_MODES: int = 4
GOLD_K1_0: list[list[float]] = [
    [-0.35, -0.30],
    [0.30, 0.39],
]
GOLD_K2_0: list[list[float]] = [
    [0.02, 0.01],
    [-0.01, 0.03],
]
GOLD_K1_FINAL: list[list[float]] = [
    [-0.2964564029808729, 0.04983179481721373],
    [0.29410173337486567, 0.03962784913487222],
]
GOLD_C_FINAL: list[list[float]] = [
    [0.010899079684080538, -0.2914688408976323],
    [0.5180862631949429, 1.9257766331207853],
]

# -- Held-out hidden cases and their goldens (expected values baked from
# solve.py's pipeline callable, never hand-typed). Anti-hardcoding: an agent
# who inlined the visible answer.json cannot pass these without actually
# running their implementation on the supplied inputs. The hidden moment set
# selects 6 stable modes (vs the visible case's 4) so n_stable_modes is also
# discriminating, and Q differs at the second decimal place.
HIDDEN_CASES: list[dict] = [
    {
        "case_id": "hidden_case_1",
        "inputs": {
            "omega1": [[-0.4, 0.05], [-0.05, 0.2]],
            "omega2": [[-0.15, -0.25], [0.25, 0.45]],
            "omega3": [[0.05, -0.03], [-0.12, 0.06]],
            "dt": 0.01,
            "T": 1.0,
            "A": [0.5, 0.7],
            "sigma0": [1.0, 0.0],
        },
        "expected": {
            "Q": 0.32725,
            "n_stable_modes": 6,
            "K1_final": [
                [-0.3050183799459188, -0.16394823460890004],
                [0.24981678581749844, 0.24885812754252584],
            ],
            "C_final": [
                [0.5530068326876884, -0.057370329647740255],
                [0.07249461040102016, 1.43997086151104],
            ],
        },
    },
]

CALLABLE_NAME = "projected_tensorial_mkct_expectation_value"
REQUIRED_KEYS = ("K1_0", "K2_0", "n_stable_modes", "K1_final", "C_final", "Q")
EXPECTED_CALLABLE_PARAMS = 7  # (omega1, omega2, omega3, dt, T, A, sigma0)

# Matrix keys are compared at MATRIX_RTOL, the 5% relative tolerance stated in
# instruction.md §4 (test.sh passes no tolerance; this constant is the operative value).
MATRIX_RTOL: float = 0.05

# Q is the scalar observable that pins the paper's headline contribution
# (projection-based stabilization). The matrix gates K1_final and C_final at
# MATRIX_RTOL reject the no-projection baseline; Q at 5% does not (the
# no-projection baseline lands 1.9% off). Tighten Q to 1% so the scalar gate
# alone also discriminates — a deliberate per-field override, stated in
# instruction.md §4.
Q_RTOL: float = 0.01

# Weights of the per-check breakdown (sum to 1.0). Three groups:
#   visible-reference numeric (~0.55) — answer.json schema checks vs GOLD_*;
#   hidden-input numeric (~0.25) — anti-hardcoding via held-out inputs;
#   executable behavior (~0.20) — signature, determinism, ValueError invariants,
#                                 callable↔answer.json reconciliation.
WEIGHTS: dict[str, float] = {
    # Visible reference numeric (answer.json) vs golden.
    "K1_final": 0.13,
    "C_final": 0.13,
    "Q": 0.10,
    "n_stable_modes": 0.07,
    "K1_0": 0.06,
    "K2_0": 0.06,
    # Held-out hidden-input numeric (anti-hardcoding). An agent who inlined the
    # visible answer.json cannot pass these without actually running their
    # pipeline on the hidden inputs.
    "hidden_K1_final": 0.07,
    "hidden_C_final": 0.07,
    "hidden_Q": 0.06,
    "hidden_n_stable_modes": 0.05,
    # Executable behavior (Code Generation override).
    "callable_exposed": 0.04,
    "deterministic": 0.04,
    "callable_matches_answer_json": 0.03,
    "returns_dict": 0.01,
    "signature_accepts_inputs": 0.01,
    "valueerror_dt_negative": 0.02,
    "valueerror_dt_zero": 0.02,
    "valueerror_T_not_multiple_of_dt": 0.02,
    "valueerror_T_negative": 0.01,
}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9, "WEIGHTS must sum to 1.0"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _matrix_partial(got, gold, rtol: float) -> float:
    """Fraction of entries within rtol of the gold (element-wise). Returns 0
    when shapes don't match or the input is not numeric. Non-finite entries
    score 0 individually via np.isclose; correct entries still tally."""
    try:
        g = np.asarray(got, dtype=float)
        ref = np.asarray(gold, dtype=float)
    except Exception:
        return 0.0
    if g.shape != ref.shape:
        return 0.0
    return float(np.mean(np.isclose(g, ref, rtol=rtol, atol=1e-9, equal_nan=False)))


def _scalar_close(got, gold, rtol: float) -> float:
    try:
        gv = float(got)
    except Exception:
        return 0.0
    if not math.isfinite(gv):
        return 0.0
    return 1.0 if math.isclose(gv, float(gold), rel_tol=rtol, abs_tol=1e-9) else 0.0


def _import_agent_module(code_dir: Path):
    """Find a Python module under code_dir that exposes the required callable.
    Returns (module, error_msg). Does not raise."""
    if not code_dir.is_dir():
        return None, f"code directory not found at {code_dir}"
    py_files = sorted(p for p in code_dir.rglob("*.py")
                      if "__pycache__" not in p.parts)
    if not py_files:
        return None, "no .py files in code directory"

    # Add the code dir (and its parents-as-package) to sys.path so relative
    # imports inside the agent's module resolve. The original sys.path is
    # restored by the caller. Disable .pyc emission so the grader doesn't
    # litter __pycache__/ inside the agent's results directory.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(code_dir))

    errors: list[str] = []
    for path in py_files:
        mod_name = f"_agent_code_{path.stem}_{id(path)}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, str(path))
            if spec is None or spec.loader is None:
                errors.append(f"{path.name}: could not build module spec")
                continue
            module = importlib.util.module_from_spec(spec)
            # REQUIRED: dataclasses resolves string annotations through
            # sys.modules[cls.__module__], so a @dataclass under
            # `from __future__ import annotations` fails to import unless the
            # module is registered first. See graders.md, "A correct submission
            # must never fail a check", item 7.
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)  # type: ignore[union-attr]
            except BaseException:
                sys.modules.pop(spec.name, None)
                raise
        except SystemExit as exc:
            errors.append(f"{path.name}: import raised SystemExit({exc.code!r})")
            continue
        except Exception as exc:
            errors.append(f"{path.name}: import raised {type(exc).__name__}: {exc}")
            continue
        if hasattr(module, CALLABLE_NAME) and callable(getattr(module, CALLABLE_NAME)):
            return module, None
    return None, "; ".join(errors) if errors else f"no module exposes {CALLABLE_NAME}"


def _values_equal(a, b) -> bool:
    """Deep equality for the answer schema (dicts of scalars + nested lists)."""
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_values_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False
        return all(_values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        af, bf = float(a), float(b)
        if math.isnan(af) and math.isnan(bf):
            return True
        # Tight closeness rather than bytewise equality so LSB-level BLAS noise
        # between two in-process calls of a correctly deterministic pipeline is
        # not falsely flagged as non-determinism.
        return math.isclose(af, bf, rel_tol=1e-9, abs_tol=1e-12)
    return a == b


VALIDATOR_NAME = "validate_time_grid"


def _raises_value_error(fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except ValueError:
        return True
    except Exception:
        return False
    return False


# ---------------------------------------------------------------------------
# The execution probe. Returns a dict mapping check id -> score in [0, 1].
# ---------------------------------------------------------------------------
def run_execution_probe(results_dir: Path, agent_answer: dict | None,
                        rtol: float) -> dict[str, float]:
    """Import the agent's module and run the behavior checks. Each check is
    independent and contributes 0..1 to its slot; failures are silent (the
    component score reflects them). The hidden-input checks score per the
    same tolerance scheme as the visible numeric checks (Q at Q_RTOL,
    matrix keys at MATRIX_RTOL, n_stable_modes exact)."""
    code_dir = results_dir / "code"
    scores: dict[str, float] = {
        "callable_exposed": 0.0,
        "signature_accepts_inputs": 0.0,
        "returns_dict": 0.0,
        "deterministic": 0.0,
        "callable_matches_answer_json": 0.0,
        "hidden_K1_final": 0.0,
        "hidden_C_final": 0.0,
        "hidden_Q": 0.0,
        "hidden_n_stable_modes": 0.0,
        "valueerror_dt_negative": 0.0,
        "valueerror_dt_zero": 0.0,
        "valueerror_T_negative": 0.0,
        "valueerror_T_not_multiple_of_dt": 0.0,
    }
    saved_syspath = list(sys.path)
    try:
        module, err = _import_agent_module(code_dir)
        if module is None:
            sys.stderr.write(f"[programmatic] could not import agent module: {err}\n")
            return scores

        fn = getattr(module, CALLABLE_NAME, None)
        if callable(fn):
            scores["callable_exposed"] = 1.0
        else:
            return scores

        # The callable must accept the 7 documented positional inputs
        # (omega1, omega2, omega3, dt, T, A, sigma0). Tolerate extra
        # parameters that have defaults; reject a signature that won't
        # accept the documented call shape.
        try:
            sig = inspect.signature(fn)
            params = [p for p in sig.parameters.values()
                      if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                    inspect.Parameter.POSITIONAL_OR_KEYWORD)]
            required = [p for p in params if p.default is inspect.Parameter.empty]
            if len(required) <= EXPECTED_CALLABLE_PARAMS <= len(params):
                scores["signature_accepts_inputs"] = 1.0
        except (TypeError, ValueError):
            pass

        # Invoke on the VISIBLE reference inputs twice (determinism check)
        # and on the HIDDEN inputs once (anti-hardcoding). A crash on the
        # visible invocation zeroes only the visible-invocation slots; the
        # hidden cases (each guarded per-case) and the validate_time_grid
        # invariants below still run so one crash does not zero independent
        # checks.
        out_visible_1 = out_visible_2 = out_hidden = None
        try:
            out_visible_1 = fn(REF_OMEGA1, REF_OMEGA2, REF_OMEGA3,
                               REF_DT, REF_T, REF_A, REF_SIGMA0)
        except Exception as exc:
            sys.stderr.write(f"[programmatic] visible invocation raised {type(exc).__name__}: {exc}\n")

        if isinstance(out_visible_1, dict):
            scores["returns_dict"] = 1.0

        if out_visible_1 is not None:
            try:
                out_visible_2 = fn(REF_OMEGA1, REF_OMEGA2, REF_OMEGA3,
                                   REF_DT, REF_T, REF_A, REF_SIGMA0)
            except Exception as exc:
                sys.stderr.write(f"[programmatic] determinism invocation raised {type(exc).__name__}: {exc}\n")
                out_visible_2 = None

        if out_visible_2 is not None and _values_equal(out_visible_1, out_visible_2):
            scores["deterministic"] = 1.0

        # Reconcile callable output (visible inputs) against the persisted
        # answer.json. If the agent hardcoded answer.json with values that
        # don't match what their callable actually computes for the visible
        # inputs, this slot fails.
        if isinstance(out_visible_1, dict) and isinstance(agent_answer, dict):
            projected = {k: out_visible_1.get(k) for k in REQUIRED_KEYS if k in out_visible_1}
            committed = {k: agent_answer.get(k) for k in REQUIRED_KEYS if k in agent_answer}
            if projected and projected.keys() == committed.keys() \
                    and _values_equal(projected, committed):
                scores["callable_matches_answer_json"] = 1.0

        # Hidden cases (anti-hardcoding). Score the same way as the visible
        # numeric checks: scalar Q at Q_RTOL, matrix keys at the CLI rtol,
        # n_stable_modes exact. Per-key scores are averaged across the cases.
        per_key: dict[str, list[float]] = {
            "hidden_Q": [], "hidden_K1_final": [],
            "hidden_C_final": [], "hidden_n_stable_modes": [],
        }
        for case in HIDDEN_CASES:
            inp, exp = case["inputs"], case["expected"]
            try:
                out_hidden = fn(inp["omega1"], inp["omega2"], inp["omega3"],
                                inp["dt"], inp["T"], inp["A"], inp["sigma0"])
            except Exception as exc:
                sys.stderr.write(
                    f"[programmatic] {case['case_id']} invocation raised "
                    f"{type(exc).__name__}: {exc}\n"
                )
                out_hidden = None
            if not isinstance(out_hidden, dict):
                for k in per_key:
                    per_key[k].append(0.0)
                continue
            per_key["hidden_Q"].append(
                _scalar_close(out_hidden.get("Q"), exp["Q"], Q_RTOL))
            per_key["hidden_K1_final"].append(
                _matrix_partial(out_hidden.get("K1_final"), exp["K1_final"], rtol))
            per_key["hidden_C_final"].append(
                _matrix_partial(out_hidden.get("C_final"), exp["C_final"], rtol))
            per_key["hidden_n_stable_modes"].append(
                1.0 if out_hidden.get("n_stable_modes") == exp["n_stable_modes"] else 0.0)
        for k, vals in per_key.items():
            scores[k] = sum(vals) / len(vals) if vals else 0.0

        # ValueError invariants. The prompt's `validate_time_grid(dt, T)`
        # raises on the inclusive dt <= 0 contract (both dt < 0 and dt == 0),
        # T < 0, and T not an integer multiple of dt. If the module-level
        # helper is missing, all four slots score 0 (the contract is broken).
        validator = getattr(module, VALIDATOR_NAME, None)
        if callable(validator):
            scores["valueerror_dt_negative"] = float(
                _raises_value_error(validator, -1.0, 1.0)
            )
            scores["valueerror_dt_zero"] = float(
                _raises_value_error(validator, 0.0, 1.0)
            )
            scores["valueerror_T_negative"] = float(
                _raises_value_error(validator, 0.005, -1.0)
            )
            scores["valueerror_T_not_multiple_of_dt"] = float(
                _raises_value_error(validator, 0.005, 0.7123)
            )
        else:
            sys.stderr.write(
                f"[programmatic] module does not expose `{VALIDATOR_NAME}(dt, T)`; "
                "ValueError invariants score 0.\n"
            )
        return scores
    finally:
        sys.path[:] = saved_syspath


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path,
                        help="Agent results directory.")
    parser.add_argument("--result-file", required=True, type=Path,
                        help="Path to write the JSON result.")
    args = parser.parse_args()

    # test.sh passes no tolerance; the operative values live here (MATRIX_RTOL for the
    # matrix keys, tighter Q_RTOL for the headline scalar) so the interface cannot drift.
    rtol = MATRIX_RTOL
    agent = _load_json(args.output / "answer.json") or {}

    components: dict[str, float] = {}
    # Q gets a tighter rtol than the CLI default so the headline-contribution
    # scalar gate also rejects the no-projection baseline (see Q_RTOL comment).
    components["Q"] = _scalar_close(agent.get("Q"), GOLD_Q, Q_RTOL)
    components["n_stable_modes"] = 1.0 if agent.get("n_stable_modes") == GOLD_N_STABLE_MODES else 0.0
    components["K1_0"] = _matrix_partial(agent.get("K1_0"), GOLD_K1_0, rtol)
    components["K2_0"] = _matrix_partial(agent.get("K2_0"), GOLD_K2_0, rtol)
    components["K1_final"] = _matrix_partial(agent.get("K1_final"), GOLD_K1_FINAL, rtol)
    components["C_final"] = _matrix_partial(agent.get("C_final"), GOLD_C_FINAL, rtol)

    exec_scores = run_execution_probe(args.output, agent if isinstance(agent, dict) else None, rtol)
    components.update(exec_scores)

    score = sum(WEIGHTS[k] * components[k] for k in WEIGHTS)
    score = float(score)

    result = {
        "score": round(score, 6),
        "tolerance": rtol,
        "components": {k: round(v, 6) for k, v in components.items()},
        "weights": WEIGHTS,
    }

    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8")

    for k in WEIGHTS:
        sys.stderr.write(
            f"[programmatic] {k:34s} score={components[k]:.3f} weight={WEIGHTS[k]:.3f}\n"
        )
    sys.stderr.write(f"[programmatic] weighted score = {score:.6f}\n")


if __name__ == "__main__":
    main()
