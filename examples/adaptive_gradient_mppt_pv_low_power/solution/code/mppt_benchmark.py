"""Reusable API for the low-power PV MPPT benchmark.

Agents are required to provide this module under results/code/.  The verifier
imports it directly and exercises these functions on small hidden cases, so the
module must not depend on precomputed result files.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path

REQUIRED_PARAM_KEYS = {
    "iph_stc_a",
    "is_stc_a",
    "ideality_alpha",
    "rs_ohm",
    "rsh_ohm",
    "voc_stc_v",
    "isc_stc_a",
    "ki_a_per_c",
    "kv_v_per_c",
    "vt_ref_v",
    "t_stc_c",
    "g_stc_w_per_m2",
    "n_substrings_psc",
    "v_bypass_vf_v",
    "v_bypass_rs_ohm",
}
K_BOLTZ = 1.380649e-23
Q_E = 1.602176634e-19


def load_pv_params(path: str | Path) -> dict[str, float]:
    """Load and validate the benchmark PV parameter JSON file."""
    params = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = REQUIRED_PARAM_KEYS - set(params)
    if missing:
        raise KeyError(f"missing PV parameter keys: {sorted(missing)}")
    return {k: float(params[k]) for k in REQUIRED_PARAM_KEYS}


def _require_params(params: Mapping[str, float]) -> None:
    missing = REQUIRED_PARAM_KEYS - set(params)
    if missing:
        raise KeyError(f"missing PV parameter keys: {sorted(missing)}")


def _thermal_voltage(t_celsius: float) -> float:
    return K_BOLTZ * (float(t_celsius) + 273.15) / Q_E


def _photocurrent(g_w_per_m2: float, t_celsius: float, params: Mapping[str, float]) -> float:
    return (
        (float(params["isc_stc_a"]) + float(params["ki_a_per_c"]) * (t_celsius - float(params["t_stc_c"])))
        * g_w_per_m2
        / float(params["g_stc_w_per_m2"])
    )


def _saturation_current(t_celsius: float, params: Mapping[str, float]) -> float:
    num = float(params["isc_stc_a"]) + float(params["ki_a_per_c"]) * (t_celsius - float(params["t_stc_c"]))
    voc_t = float(params["voc_stc_v"]) + float(params["kv_v_per_c"]) * (t_celsius - float(params["t_stc_c"]))
    denom = math.exp(voc_t / (float(params["ideality_alpha"]) * _thermal_voltage(t_celsius))) - 1.0
    return num / max(denom, 1e-30)


def _cell_current_raw(v_v: float, g_w_per_m2: float, t_celsius: float, params: Mapping[str, float]) -> float:
    if g_w_per_m2 == 0.0:
        return 0.0
    iph = _photocurrent(g_w_per_m2, t_celsius, params)
    is_sat = _saturation_current(t_celsius, params)
    vt = float(params["ideality_alpha"]) * _thermal_voltage(t_celsius)
    rs = float(params["rs_ohm"])
    rsh = float(params["rsh_ohm"])
    current = max(0.0, iph)
    for _ in range(80):
        arg = min((v_v + current * rs) / vt, 80.0)
        exp_arg = math.exp(arg)
        residual = iph - is_sat * (exp_arg - 1.0) - (v_v + current * rs) / rsh - current
        deriv = -is_sat * exp_arg * rs / vt - rs / rsh - 1.0
        step = residual / deriv
        current -= step
        if abs(step) < 1e-11:
            break
    return max(0.0, float(current))


def cell_current(v_v: float, g_w_per_m2: float, t_celsius: float, params: Mapping[str, float]) -> float:
    """Return single-cell current in amperes for a terminal voltage.

    Raises ValueError for negative voltage or irradiance and KeyError for
    missing PV parameters.
    """
    _require_params(params)
    v = float(v_v)
    g = float(g_w_per_m2)
    if v < 0.0:
        raise ValueError("v_v must be nonnegative")
    if g < 0.0:
        raise ValueError("g_w_per_m2 must be nonnegative")
    return _cell_current_raw(v, g, float(t_celsius), params)


def _cell_voltage_at_current(current_a: float, g_w_per_m2: float, t_celsius: float, params: Mapping[str, float]) -> float:
    if g_w_per_m2 <= 0.0:
        return -float(params["v_bypass_vf_v"])
    lo = -1.0
    hi = max(0.05, float(params["voc_stc_v"]) + float(params["kv_v_per_c"]) * (t_celsius - float(params["t_stc_c"])) + 0.1)
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        i_mid = _cell_current_raw(mid, g_w_per_m2, t_celsius, params)
        if i_mid > current_a:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _string_voltage_at_current(current_a: float, g_sub_w_per_m2: Sequence[float], t_celsius: float,
                               params: Mapping[str, float]) -> float:
    vf = float(params["v_bypass_vf_v"])
    rb = float(params["v_bypass_rs_ohm"])
    total = 0.0
    for g in g_sub_w_per_m2:
        v_sub = _cell_voltage_at_current(current_a, float(g), t_celsius, params)
        total += max(v_sub, -(vf + current_a * rb))
    return total


def _string_current_at_voltage(v_string_v: float, g_sub_w_per_m2: Sequence[float], t_celsius: float,
                               params: Mapping[str, float]) -> float:
    hi = max(_photocurrent(float(g), t_celsius, params) for g in g_sub_w_per_m2) * 1.05 + 1e-9
    lo = 0.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        v_mid = _string_voltage_at_current(mid, g_sub_w_per_m2, t_celsius, params)
        if v_mid > v_string_v:
            lo = mid
        else:
            hi = mid
    return max(0.0, 0.5 * (lo + hi))


def psc_power_curve(
    g_sub_w_per_m2: Sequence[float],
    t_celsius: float,
    params: Mapping[str, float],
    n_points: int = 401,
) -> list[dict[str, float]]:
    """Return a three-substring P-V curve as rows with v_v, i_a, p_w.

    `g_sub_w_per_m2` must contain exactly three nonnegative irradiances.
    `n_points` must be at least 3.
    """
    _require_params(params)
    if len(g_sub_w_per_m2) != 3:
        raise ValueError("g_sub_w_per_m2 must contain exactly three irradiances")
    if any(float(g) < 0.0 for g in g_sub_w_per_m2):
        raise ValueError("substring irradiances must be nonnegative")
    if int(n_points) < 3:
        raise ValueError("n_points must be at least 3")
    voc = max(0.1, 3.0 * float(params["voc_stc_v"]))
    rows: list[dict[str, float]] = []
    for idx in range(int(n_points)):
        v = voc * idx / (int(n_points) - 1)
        i = _string_current_at_voltage(v, g_sub_w_per_m2, float(t_celsius), params)
        rows.append({"v_v": float(v), "i_a": float(i), "p_w": float(v * i)})
    return rows


def figure_of_merit(eta_pct: float, ttrack_ms: float, x_comp: float, delta_p_ss_pct: float) -> float:
    """Compute FoM = eta / (T_track_seconds * X_comp * (1 + DeltaPss/100))."""
    eta = float(eta_pct)
    t_ms = float(ttrack_ms)
    x = float(x_comp)
    dss = float(delta_p_ss_pct)
    if not (0.0 <= eta <= 100.0):
        raise ValueError("eta_pct must be in [0, 100]")
    if t_ms <= 0.0:
        raise ValueError("ttrack_ms must be positive")
    if x <= 0.0:
        raise ValueError("x_comp must be positive")
    if dss < 0.0:
        raise ValueError("delta_p_ss_pct must be nonnegative")
    return eta / ((t_ms / 1000.0) * x * (1.0 + dss / 100.0))
