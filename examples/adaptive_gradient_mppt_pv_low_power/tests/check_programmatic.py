#!/usr/bin/env python3
"""Programmatic numeric + executable checks for adaptive_gradient_mppt_pv_low_power.

Per the Code Generation grader spec, this checker grades correctness in three
independent groups; every group is exception-isolated so one agent-code crash
zeroes only the affected component slots, never the whole score:

  1. Visible numeric: the 16 keys of the agent's results/answer.json against
     golden values inlined from solution/answer.json (baked by running
     solution/solve.py, never hand-typed).
  2. Hypothesis clauses + artifact science: the three acceptance clauses
     recomputed directly from the agent's reported values; at least two local
     maxima in the agent's submitted pv_curve_psc.csv; and the baseline
     controller costing less per update than the adaptive controllers in
     metrics.csv.
  3. Executable behavior: import results/code/mppt_benchmark.py and exercise
     the four public functions from instruction.md Section 4 on held-out
     HIDDEN_CASES (inputs that appear nowhere in the prompt), determinism
     probes, behavioral consistency probes, and the documented
     ValueError/KeyError invalid-input contract.

Tolerances are single-sourced against instruction.md Section 6:
  * pmpp/vmpp/p_gmpp and the behavioral power probes: DEFAULT_RTOL
    (0.05, the 5 percent stated in the prompt);
  * eta keys: ETA_ATOL = 5.0 percentage points absolute;
  * ttrack keys: TTRACK_ATOL = 100.0 ms absolute;
  * FoM means: FOM_RTOL = 0.30 relative;
  * n_local_maxima_psc / acceptance_criteria_met: exact.
Justified overrides (documented below): hidden cell-current probes use
CELL_RTOL = 0.02 (valid single-diode conventions agree to ~0.1 percent, so
2 percent is generous while still rejecting a model that drops the shunt
branch), and the figure_of_merit function probes use FOM_FUNC_RTOL = 1e-6
(a pure closed-form formula has no defensible numeric spread).

CLI:
    python3 check_programmatic.py --output <results_dir> --result-file <out>
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Inlined golden references (from solution/answer.json, baked from solve.py).
# ---------------------------------------------------------------------------
GOLD_ANSWER: dict = {
    "pmpp_stc_mw": 93.376,
    "vmpp_stc_mv": 626.08,
    "n_local_maxima_psc": 2,
    "p_gmpp_psc_mw": 53.393,
    "baseline_eta_step_pct": 99.768,
    "adaptive_eta_step_pct": 99.905,
    "baseline_eta_ramp_pct": 99.561,
    "adaptive_eta_ramp_pct": 98.684,
    "baseline_eta_psc_pct": 78.531,
    "adaptive_eta_psc_pct": 78.632,
    "adaptive_init_eta_psc_pct": 99.721,
    "baseline_ttrack_step_ms": 30.0,
    "adaptive_ttrack_step_ms": 10.0,
    "fom_baseline_mean": 614.33,
    "fom_adaptive_mean": 827.349,
    "acceptance_criteria_met": True,
}

# The PV parameter set is published verbatim in instruction.md Section 3, so
# inlining it here leaks nothing. It lets the behavioral probes run without
# reading environment/data (which is not present in the verifier container).
PV_PARAMS: dict[str, float] = {
    "iph_stc_a": 0.15744,
    "is_stc_a": 1.179e-13,
    "ideality_alpha": 1.0,
    "rs_ohm": 0.080,
    "rsh_ohm": 300.0,
    "voc_stc_v": 0.7214,
    "isc_stc_a": 0.1574,
    "ki_a_per_c": 9.44e-5,
    "kv_v_per_c": -2.164e-3,
    "vt_ref_v": 0.025852,
    "t_stc_c": 25.0,
    "g_stc_w_per_m2": 1000.0,
    "n_substrings_psc": 3,
    "v_bypass_vf_v": 0.40,
    "v_bypass_rs_ohm": 0.05,
}

# Held-out hidden cases. Every input below differs from every worked example
# in instruction.md (the prompt shows no numeric cell-current, curve, or FoM
# examples at these operating points). Expected values were baked by running
# solution/code/mppt_benchmark.py on these inputs, never typed by hand. An
# agent that hardcodes visible answer.json values cannot pass these without a
# working implementation.
HIDDEN_CASES: dict = {
    "cell_current": [
        # (v_v, g_w_per_m2, t_celsius, param_scale_iph_isc, expected_a)
        {"case_id": "hidden_cell_1", "v_v": 0.52, "g": 780.0, "t_c": 25.0,
         "scale": 1.0, "expected_a": 0.12091602573627953},
        {"case_id": "hidden_cell_2", "v_v": 0.33, "g": 240.0, "t_c": 25.0,
         "scale": 1.0, "expected_a": 0.03666617963938012},
        # Scaled photocurrent/short-circuit parameters: probes that the model
        # actually computes from `params` instead of baking the mounted cell.
        {"case_id": "hidden_cell_scaled", "v_v": 0.45, "g": 1000.0, "t_c": 25.0,
         "scale": 0.81, "expected_a": 0.12595553424512215},
    ],
    "psc_curve": {
        # Hidden shading triple and point count (prompt uses 1000/400/150).
        "g_sub": [850.0, 520.0, 210.0],
        "t_c": 25.0,
        "n_points": 161,
        "expected_max_p_w": 0.06900671004959871,
    },
    "figure_of_merit": [
        {"case_id": "hidden_fom_1", "eta_pct": 83.4, "ttrack_ms": 47.0,
         "x_comp": 11.0, "delta_p_ss_pct": 2.6,
         "expected": 157.22736887350547},
        {"case_id": "hidden_fom_2", "eta_pct": 99.2, "ttrack_ms": 12.5,
         "x_comp": 5.0, "delta_p_ss_pct": 0.31,
         "expected": 1582.294885853853},
    ],
    # Behavioral probes on the visible operating points: recomputed from the
    # agent's own code, so a hand-edited answer.json that contradicts the
    # submitted implementation fails these.
    "behavioral": {
        "pmpp_sweep_w": 0.093374432919602,   # max(v * cell_current(v)) on 501-pt sweep of [0, 0.75] V
        "gmpp_visible_w": 0.05338729703713919,  # max p_w of psc_power_curve([1000,400,150], 25, params, 401)
    },
}

ETA_KEYS = (
    "baseline_eta_step_pct", "adaptive_eta_step_pct",
    "baseline_eta_ramp_pct", "adaptive_eta_ramp_pct",
    "baseline_eta_psc_pct", "adaptive_eta_psc_pct",
    "adaptive_init_eta_psc_pct",
)
TTRACK_KEYS = ("baseline_ttrack_step_ms", "adaptive_ttrack_step_ms")
PHYS_KEYS = ("pmpp_stc_mw", "vmpp_stc_mv", "p_gmpp_psc_mw")
FOM_KEYS = ("fom_baseline_mean", "fom_adaptive_mean")

ETA_ATOL = 5.0        # percentage points; instruction.md Section 6
TTRACK_ATOL = 100.0   # ms; instruction.md Section 6
FOM_RTOL = 0.30       # instruction.md Section 6
CELL_RTOL = 0.02      # justified override, see module docstring
DEFAULT_RTOL = 0.05   # physics scalars; the 5 percent stated in instruction.md Section 6
FOM_FUNC_RTOL = 1e-6  # justified override, see module docstring

API_FUNCTIONS = ("load_pv_params", "cell_current", "psc_power_curve", "figure_of_merit")

# Per-check weights (sum to 1.0). Three groups: visible answer.json numeric
# (0.45), hypothesis clauses + artifact science (0.14), executable behavior
# with hidden cases (0.41).
WEIGHTS: dict[str, float] = {
    # Visible answer.json numeric vs golden.
    "pmpp_stc_mw": 0.04,
    "vmpp_stc_mv": 0.02,
    "n_local_maxima_psc": 0.03,
    "p_gmpp_psc_mw": 0.03,
    "baseline_eta_step_pct": 0.03,
    "adaptive_eta_step_pct": 0.03,
    "baseline_eta_ramp_pct": 0.02,
    "adaptive_eta_ramp_pct": 0.02,
    "baseline_eta_psc_pct": 0.03,
    "adaptive_eta_psc_pct": 0.02,
    "adaptive_init_eta_psc_pct": 0.05,
    "baseline_ttrack_step_ms": 0.02,
    "adaptive_ttrack_step_ms": 0.02,
    "fom_baseline_mean": 0.03,
    "fom_adaptive_mean": 0.03,
    "acceptance_criteria_met": 0.03,
    # Hypothesis clauses recomputed from the agent's reported values.
    "clause_psc_init_gap_ge_15pp": 0.03,
    "clause_step_non_regression": 0.02,
    "clause_fom_ordering": 0.03,
    # Artifact science on submitted tables.
    "psc_curve_two_local_maxima": 0.03,
    "metrics_xcomp_ordering": 0.03,
    # Executable behavior (hidden cases + contract).
    "api_functions_exposed": 0.02,
    "hidden_cell_1": 0.03,
    "hidden_cell_2": 0.03,
    "hidden_cell_scaled": 0.04,
    "cell_current_deterministic": 0.01,
    "hidden_psc_curve_max_power": 0.04,
    "psc_curve_shape": 0.02,
    "psc_curve_deterministic": 0.01,
    "behavioral_gmpp_visible": 0.03,
    "behavioral_pmpp_sweep": 0.03,
    "hidden_fom_1": 0.03,
    "hidden_fom_2": 0.02,
    "keyerror_missing_param": 0.02,
    "valueerror_negative_voltage": 0.01,
    "valueerror_negative_irradiance": 0.01,
    "valueerror_wrong_substring_count": 0.01,
    "valueerror_npoints_too_small": 0.01,
    "valueerror_eta_out_of_range": 0.01,
    "valueerror_nonpositive_ttrack": 0.01,
    "valueerror_nonpositive_xcomp": 0.01,
    "valueerror_negative_ss_oscillation": 0.01,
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


def _safe_float(value) -> float | None:
    try:
        v = float(value)
    except Exception:
        return None
    if isinstance(value, bool):
        return None
    return v if math.isfinite(v) else None


def _close_rel(observed, expected: float, rtol: float) -> float:
    v = _safe_float(observed)
    if v is None:
        return 0.0
    return 1.0 if abs(v - expected) <= max(1e-12, abs(expected) * rtol) else 0.0


def _close_abs(observed, expected: float, atol: float) -> float:
    v = _safe_float(observed)
    if v is None:
        return 0.0
    return 1.0 if abs(v - expected) <= atol else 0.0


def _raises(exc_type, fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except exc_type:
        return True
    except Exception:
        return False
    return False


def _read_csv_rows(path: Path) -> list[dict[str, str]] | None:
    try:
        with path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return None


def _count_local_maxima(p: list[float]) -> int:
    """Plateau-aware local-maxima count at a 5-percent-of-range prominence
    floor, mirroring the construction used to design the PSC profile."""
    if len(p) < 3:
        return 0
    p_min, p_max = min(p), max(p)
    if p_max <= p_min:
        return 0
    floor = p_min + 0.05 * (p_max - p_min)
    eps = max(1e-12, 1e-9 * max(1.0, abs(p_max)))
    n_peaks = 0
    i = 1
    while i < len(p) - 1:
        start = end = i
        while end + 1 < len(p) and abs(p[end + 1] - p[start]) <= eps:
            end += 1
        level = p[start]
        left = p[start - 1]
        right = p[end + 1] if end + 1 < len(p) else p[end]
        if (start > 0 and end < len(p) - 1 and level > floor
                and level >= left - eps and level >= right - eps
                and (level > left + eps or level > right + eps)):
            n_peaks += 1
        i = end + 1
    return n_peaks


def _import_agent_module(module_path: Path):
    """Import the agent's mppt_benchmark.py. Returns (module, error)."""
    if not module_path.is_file():
        return None, f"missing {module_path}"
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(
            "agent_mppt_benchmark", str(module_path))
        if spec is None or spec.loader is None:
            return None, "could not build module spec"
        module = importlib.util.module_from_spec(spec)
        # REQUIRED: dataclasses resolves string annotations through
        # sys.modules[cls.__module__], so a @dataclass under
        # `from __future__ import annotations` fails to import unless the module
        # is registered first. See graders.md, "A correct submission must never
        # fail a check", item 7.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
        return module, None
    except SystemExit as exc:
        return None, f"import raised SystemExit({exc.code!r})"
    except Exception as exc:
        return None, f"import raised {type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# Group 1: visible answer.json numeric checks
# ---------------------------------------------------------------------------
def grade_answer(agent: dict | None, rtol: float) -> dict[str, float]:
    scores: dict[str, float] = {}
    a = agent if isinstance(agent, dict) else {}
    for key in PHYS_KEYS:
        scores[key] = _close_rel(a.get(key), GOLD_ANSWER[key], rtol)
    for key in ETA_KEYS:
        scores[key] = _close_abs(a.get(key), GOLD_ANSWER[key], ETA_ATOL)
        # Efficiencies outside the physical [0, 100] band never pass.
        v = _safe_float(a.get(key))
        if v is None or not (0.0 <= v <= 100.0):
            scores[key] = 0.0
    for key in TTRACK_KEYS:
        scores[key] = _close_abs(a.get(key), GOLD_ANSWER[key], TTRACK_ATOL)
    for key in FOM_KEYS:
        scores[key] = _close_rel(a.get(key), GOLD_ANSWER[key], FOM_RTOL)
    n_local = a.get("n_local_maxima_psc")
    scores["n_local_maxima_psc"] = 1.0 if (
        isinstance(n_local, int) and not isinstance(n_local, bool)
        and n_local == GOLD_ANSWER["n_local_maxima_psc"]) else 0.0
    acc = a.get("acceptance_criteria_met")
    scores["acceptance_criteria_met"] = 1.0 if (
        isinstance(acc, bool) and acc == GOLD_ANSWER["acceptance_criteria_met"]) else 0.0
    return scores


# ---------------------------------------------------------------------------
# Group 2: hypothesis clauses + artifact science
# ---------------------------------------------------------------------------
def grade_clauses(agent: dict | None) -> dict[str, float]:
    """Recompute the three acceptance clauses from the agent's own reported
    values. Catches acceptance_criteria_met = true reported on scalars that
    do not actually satisfy the clauses."""
    scores = {
        "clause_psc_init_gap_ge_15pp": 0.0,
        "clause_step_non_regression": 0.0,
        "clause_fom_ordering": 0.0,
    }
    a = agent if isinstance(agent, dict) else {}
    psc_init = _safe_float(a.get("adaptive_init_eta_psc_pct"))
    psc_base = _safe_float(a.get("baseline_eta_psc_pct"))
    if psc_init is not None and psc_base is not None and psc_init - psc_base >= 15.0:
        scores["clause_psc_init_gap_ge_15pp"] = 1.0
    step_adapt = _safe_float(a.get("adaptive_eta_step_pct"))
    step_base = _safe_float(a.get("baseline_eta_step_pct"))
    if step_adapt is not None and step_base is not None and step_adapt >= step_base - 0.5:
        scores["clause_step_non_regression"] = 1.0
    fom_a = _safe_float(a.get("fom_adaptive_mean"))
    fom_b = _safe_float(a.get("fom_baseline_mean"))
    if fom_a is not None and fom_b is not None and fom_a > fom_b:
        scores["clause_fom_ordering"] = 1.0
    return scores


def grade_artifacts(results_dir: Path) -> dict[str, float]:
    scores = {"psc_curve_two_local_maxima": 0.0, "metrics_xcomp_ordering": 0.0}

    # instruction.md Section 5 item 2: the submitted PSC sweep must contain at
    # least two distinct local maxima (bypass-diode physics).
    try:
        rows = _read_csv_rows(results_dir / "pv_curve_psc.csv")
        if rows:
            p = [float(r["p_w"]) for r in rows if _safe_float(r.get("p_w")) is not None]
            if _count_local_maxima(p) >= 2:
                scores["psc_curve_two_local_maxima"] = 1.0
    except Exception as exc:
        sys.stderr.write(f"[programmatic] psc_curve check raised {type(exc).__name__}: {exc}\n")

    # The paper's operation-weight accounting necessarily prices the
    # gradient-computing adaptive controller above fixed-step P&O. Checked as
    # an ordering, not as specific values, so any defensible accounting passes.
    try:
        rows = _read_csv_rows(results_dir / "metrics.csv")
        if rows:
            base = [_safe_float(r.get("x_comp")) for r in rows
                    if str(r.get("algorithm", "")).strip() == "baseline"]
            adap = [_safe_float(r.get("x_comp")) for r in rows
                    if str(r.get("algorithm", "")).strip() in ("adaptive", "adaptive_init")]
            base = [v for v in base if v is not None]
            adap = [v for v in adap if v is not None]
            if base and adap:
                all_ok = all(0.0 < v <= 40.0 for v in base + adap)
                ordering = (sum(base) / len(base)) < (sum(adap) / len(adap))
                if all_ok and ordering:
                    scores["metrics_xcomp_ordering"] = 1.0
    except Exception as exc:
        sys.stderr.write(f"[programmatic] metrics x_comp check raised {type(exc).__name__}: {exc}\n")

    return scores


# ---------------------------------------------------------------------------
# Group 3: executable behavior. Each probe is exception-isolated: a crash in
# one agent function zeroes only that probe's slots.
# ---------------------------------------------------------------------------
def run_execution_probe(results_dir: Path, rtol: float) -> dict[str, float]:
    scores: dict[str, float] = {
        "api_functions_exposed": 0.0,
        "hidden_cell_1": 0.0,
        "hidden_cell_2": 0.0,
        "hidden_cell_scaled": 0.0,
        "cell_current_deterministic": 0.0,
        "hidden_psc_curve_max_power": 0.0,
        "psc_curve_shape": 0.0,
        "psc_curve_deterministic": 0.0,
        "behavioral_gmpp_visible": 0.0,
        "behavioral_pmpp_sweep": 0.0,
        "hidden_fom_1": 0.0,
        "hidden_fom_2": 0.0,
        "keyerror_missing_param": 0.0,
        "valueerror_negative_voltage": 0.0,
        "valueerror_negative_irradiance": 0.0,
        "valueerror_wrong_substring_count": 0.0,
        "valueerror_npoints_too_small": 0.0,
        "valueerror_eta_out_of_range": 0.0,
        "valueerror_nonpositive_ttrack": 0.0,
        "valueerror_nonpositive_xcomp": 0.0,
        "valueerror_negative_ss_oscillation": 0.0,
    }
    module, err = _import_agent_module(results_dir / "code" / "mppt_benchmark.py")
    if module is None:
        sys.stderr.write(f"[programmatic] could not import agent module: {err}\n")
        return scores

    if all(callable(getattr(module, name, None)) for name in API_FUNCTIONS):
        scores["api_functions_exposed"] = 1.0

    cell_current = getattr(module, "cell_current", None)
    psc_power_curve = getattr(module, "psc_power_curve", None)
    figure_of_merit = getattr(module, "figure_of_merit", None)
    load_pv_params = getattr(module, "load_pv_params", None)
    params = dict(PV_PARAMS)

    # Prefer the agent's own loader output when it works: it must accept the
    # documented pv_module.json content. Falls back to the raw dict.
    if callable(load_pv_params):
        try:
            with tempfile.TemporaryDirectory() as td:
                pv_path = Path(td) / "pv_module.json"
                pv_path.write_text(json.dumps(PV_PARAMS), encoding="utf-8")
                loaded = load_pv_params(pv_path)
            if isinstance(loaded, dict) and set(PV_PARAMS) <= set(loaded):
                params = {k: loaded[k] for k in loaded}
        except Exception as exc:
            sys.stderr.write(f"[programmatic] load_pv_params raised {type(exc).__name__}: {exc}\n")

        # KeyError contract on a parameter file missing a required key.
        try:
            with tempfile.TemporaryDirectory() as td:
                broken = {k: v for k, v in PV_PARAMS.items() if k != "rs_ohm"}
                broken_path = Path(td) / "pv_module.json"
                broken_path.write_text(json.dumps(broken), encoding="utf-8")
                if _raises(KeyError, load_pv_params, broken_path):
                    scores["keyerror_missing_param"] = 1.0
        except Exception as exc:
            sys.stderr.write(f"[programmatic] keyerror probe raised {type(exc).__name__}: {exc}\n")

    if callable(cell_current):
        for case in HIDDEN_CASES["cell_current"]:
            try:
                p = dict(params)
                if case["scale"] != 1.0:
                    p["iph_stc_a"] = float(p["iph_stc_a"]) * case["scale"]
                    p["isc_stc_a"] = float(p["isc_stc_a"]) * case["scale"]
                got = cell_current(case["v_v"], case["g"], case["t_c"], p)
                scores[case["case_id"]] = _close_rel(got, case["expected_a"], CELL_RTOL)
            except Exception as exc:
                sys.stderr.write(
                    f"[programmatic] {case['case_id']} raised {type(exc).__name__}: {exc}\n")
        try:
            a = cell_current(0.41, 733.0, 25.0, params)
            b = cell_current(0.41, 733.0, 25.0, params)
            if _safe_float(a) is not None and float(a) == float(b):
                scores["cell_current_deterministic"] = 1.0
        except Exception as exc:
            sys.stderr.write(f"[programmatic] determinism probe raised {type(exc).__name__}: {exc}\n")
        try:
            scores["valueerror_negative_voltage"] = float(
                _raises(ValueError, cell_current, -0.1, 1000.0, 25.0, params))
            scores["valueerror_negative_irradiance"] = float(
                _raises(ValueError, cell_current, 0.1, -1.0, 25.0, params))
        except Exception as exc:
            sys.stderr.write(f"[programmatic] cell invalid-input probe raised {type(exc).__name__}: {exc}\n")
        # Behavioral STC peak from the agent's own cell model: rejects a
        # hardcoded answer.json that contradicts the submitted physics.
        try:
            best = 0.0
            for i in range(501):
                v = 0.75 * i / 500.0
                best = max(best, v * float(cell_current(v, 1000.0, 25.0, params)))
            scores["behavioral_pmpp_sweep"] = _close_rel(
                best, HIDDEN_CASES["behavioral"]["pmpp_sweep_w"], rtol)
        except Exception as exc:
            sys.stderr.write(f"[programmatic] pmpp sweep raised {type(exc).__name__}: {exc}\n")

    if callable(psc_power_curve):
        hc = HIDDEN_CASES["psc_curve"]
        try:
            curve = psc_power_curve(hc["g_sub"], hc["t_c"], params, n_points=hc["n_points"])
            curve2 = psc_power_curve(hc["g_sub"], hc["t_c"], params, n_points=hc["n_points"])
            if (isinstance(curve, list) and len(curve) == hc["n_points"]
                    and all(isinstance(r, dict) and {"v_v", "i_a", "p_w"} <= set(r) for r in curve)):
                scores["psc_curve_shape"] = 1.0
            if curve == curve2 and curve:
                scores["psc_curve_deterministic"] = 1.0
            p_max = max(float(r["p_w"]) for r in curve)
            scores["hidden_psc_curve_max_power"] = _close_rel(
                p_max, hc["expected_max_p_w"], rtol)
        except Exception as exc:
            sys.stderr.write(f"[programmatic] hidden psc curve raised {type(exc).__name__}: {exc}\n")
        try:
            curve_vis = psc_power_curve([1000.0, 400.0, 150.0], 25.0, params, n_points=401)
            p_max_vis = max(float(r["p_w"]) for r in curve_vis)
            scores["behavioral_gmpp_visible"] = _close_rel(
                p_max_vis, HIDDEN_CASES["behavioral"]["gmpp_visible_w"], rtol)
        except Exception as exc:
            sys.stderr.write(f"[programmatic] visible gmpp probe raised {type(exc).__name__}: {exc}\n")
        try:
            scores["valueerror_wrong_substring_count"] = float(
                _raises(ValueError, psc_power_curve, [1000.0, 400.0], 25.0, params))
            scores["valueerror_npoints_too_small"] = float(
                _raises(ValueError, psc_power_curve, [1000.0, 400.0, 150.0], 25.0, params, 2))
        except Exception as exc:
            sys.stderr.write(f"[programmatic] psc invalid-input probe raised {type(exc).__name__}: {exc}\n")

    if callable(figure_of_merit):
        for case in HIDDEN_CASES["figure_of_merit"]:
            try:
                got = figure_of_merit(case["eta_pct"], case["ttrack_ms"],
                                      case["x_comp"], case["delta_p_ss_pct"])
                scores[case["case_id"]] = _close_rel(got, case["expected"], FOM_FUNC_RTOL)
            except Exception as exc:
                sys.stderr.write(
                    f"[programmatic] {case['case_id']} raised {type(exc).__name__}: {exc}\n")
        try:
            scores["valueerror_eta_out_of_range"] = float(
                _raises(ValueError, figure_of_merit, 130.0, 10.0, 5.0, 0.0))
            scores["valueerror_nonpositive_ttrack"] = float(
                _raises(ValueError, figure_of_merit, 90.0, 0.0, 5.0, 0.0))
            scores["valueerror_nonpositive_xcomp"] = float(
                _raises(ValueError, figure_of_merit, 90.0, 10.0, 0.0, 0.0))
            scores["valueerror_negative_ss_oscillation"] = float(
                _raises(ValueError, figure_of_merit, 90.0, 10.0, 5.0, -0.2))
        except Exception as exc:
            sys.stderr.write(f"[programmatic] fom invalid-input probe raised {type(exc).__name__}: {exc}\n")

    return scores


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

    # test.sh passes no tolerance; the operative value lives here so the
    # interface cannot drift from what actually runs.
    rtol = DEFAULT_RTOL
    agent = _load_json(args.output / "answer.json")
    if not isinstance(agent, dict):
        agent = None

    components: dict[str, float] = {}
    components.update(grade_answer(agent, rtol))
    components.update(grade_clauses(agent))
    components.update(grade_artifacts(args.output))
    components.update(run_execution_probe(args.output, rtol))

    score = float(sum(WEIGHTS[k] * components[k] for k in WEIGHTS))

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
            f"[programmatic] {k:36s} score={components[k]:.3f} weight={WEIGHTS[k]:.3f}\n")
    sys.stderr.write(f"[programmatic] weighted score = {score:.6f}\n")


if __name__ == "__main__":
    main()
