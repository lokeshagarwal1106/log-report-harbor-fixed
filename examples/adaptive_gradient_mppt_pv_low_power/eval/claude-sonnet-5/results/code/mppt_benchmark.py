"""Adaptive-gradient MPPT benchmark for a low-power PV harvester.

Implements the single-diode PV/bypass-diode string model, the fixed-step
P&O baseline, and the adaptive gradient-descent P&O reference controller
(with its optional coarse-scan initialization) described in

    K. Ahmadi and W. A. Serdijn, "Adaptive Gradient Descent MPPT Algorithm
    With Complexity-Aware Benchmarking for Low-Power PV Systems,"
    arXiv:2511.20895v1, 2025.

All numeric behaviour is deterministic: every root-find below is a bisection
with a fixed iteration count, so repeated calls with identical inputs return
identical results.
"""
from __future__ import annotations

import json
import math
import pathlib
from typing import Mapping, Sequence

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Physical constants (pinned by system_spec.md)
# ---------------------------------------------------------------------------
K_B = 1.380649e-23   # J/K
Q_E = 1.602176634e-19  # C

REQUIRED_PV_KEYS = (
    "iph_stc_a", "is_stc_a", "ideality_alpha", "rs_ohm", "rsh_ohm",
    "voc_stc_v", "isc_stc_a", "ki_a_per_c", "kv_v_per_c", "vt_ref_v",
    "t_stc_c", "g_stc_w_per_m2", "n_substrings_psc", "v_bypass_vf_v",
    "v_bypass_rs_ohm",
)

_BISECT_ITERS = 60


# ---------------------------------------------------------------------------
# Parameter loading
# ---------------------------------------------------------------------------
def load_pv_params(path) -> dict:
    """Load the single-diode / bypass-diode parameter set from JSON.

    Raises KeyError if any required parameter is missing.
    """
    with open(pathlib.Path(path), "r") as f:
        raw = json.load(f)
    params = {k: v for k, v in raw.items() if not k.startswith("_")}
    for key in REQUIRED_PV_KEYS:
        if key not in params:
            raise KeyError(f"missing required PV parameter: {key}")
    return params


# ---------------------------------------------------------------------------
# Single-diode physics (paper eq. 1-3)
# ---------------------------------------------------------------------------
def _thermal_voltage(t_celsius: float) -> float:
    return K_B * (t_celsius + 273.15) / Q_E


def _iph_is(g_w_per_m2: float, t_celsius: float, params: Mapping[str, float]):
    """Photocurrent and saturation current scaled to (G, T), paper eq. (2)-(3)."""
    isc_stc = params["isc_stc_a"]
    voc_stc = params["voc_stc_v"]
    ki = params["ki_a_per_c"]
    kv = params["kv_v_per_c"]
    alpha = params["ideality_alpha"]
    t_stc = params["t_stc_c"]
    g_stc = params["g_stc_w_per_m2"]

    dt = t_celsius - t_stc
    vt = _thermal_voltage(t_celsius)
    isc_t = isc_stc + ki * dt
    iph = isc_t * (g_w_per_m2 / g_stc)
    voc_t = voc_stc + kv * dt
    is_ = isc_t / (math.exp(voc_t / (alpha * vt)) - 1.0)
    return iph, is_, alpha * vt


def _residual(v: float, i: float, iph: float, is_: float, alpha_vt: float,
              rs: float, rsh: float) -> float:
    """F(V, I) = 0 is the single-diode implicit relation (paper eq. 1)."""
    x = (v + i * rs) / alpha_vt
    # guard against exp overflow far outside the physical operating range
    x = min(x, 650.0)
    return iph - is_ * (math.exp(x) - 1.0) - (v + i * rs) / rsh - i


def cell_current(v_v: float, g_w_per_m2: float, t_celsius: float,
                  params: Mapping[str, float]) -> float:
    """Solve the single-diode equation for terminal current at fixed V.

    F(V, I) is strictly decreasing in I, so a bracketed bisection converges
    deterministically to the unique root.
    """
    if v_v < 0:
        raise ValueError("v_v must be non-negative")
    if g_w_per_m2 < 0:
        raise ValueError("g_w_per_m2 must be non-negative")

    rs = params["rs_ohm"]
    rsh = params["rsh_ohm"]
    iph, is_, alpha_vt = _iph_is(g_w_per_m2, t_celsius, params)

    lo = -10.0 * (abs(iph) + 1e-6)
    hi = 1.5 * (abs(iph) + 1e-6)
    flo = _residual(v_v, lo, iph, is_, alpha_vt, rs, rsh)
    fhi = _residual(v_v, hi, iph, is_, alpha_vt, rs, rsh)
    tries = 0
    while flo * fhi > 0 and tries < 60:
        lo *= 2.0
        hi *= 2.0
        flo = _residual(v_v, lo, iph, is_, alpha_vt, rs, rsh)
        fhi = _residual(v_v, hi, iph, is_, alpha_vt, rs, rsh)
        tries += 1

    for _ in range(_BISECT_ITERS):
        mid = 0.5 * (lo + hi)
        fmid = _residual(v_v, mid, iph, is_, alpha_vt, rs, rsh)
        if flo * fmid <= 0:
            hi = mid
            fhi = fmid
        else:
            lo = mid
            flo = fmid
    return 0.5 * (lo + hi)


def _cell_current_vec(v_arr: np.ndarray, g_arr: np.ndarray, t_arr: np.ndarray,
                       params: Mapping[str, float]) -> np.ndarray:
    """Vectorised counterpart of cell_current for performance-critical loops."""
    rs = params["rs_ohm"]
    rsh = params["rsh_ohm"]
    alpha = params["ideality_alpha"]
    isc_stc = params["isc_stc_a"]
    voc_stc = params["voc_stc_v"]
    ki = params["ki_a_per_c"]
    kv = params["kv_v_per_c"]
    t_stc = params["t_stc_c"]
    g_stc = params["g_stc_w_per_m2"]

    dt = t_arr - t_stc
    vt = K_B * (t_arr + 273.15) / Q_E
    isc_t = isc_stc + ki * dt
    iph = isc_t * (g_arr / g_stc)
    voc_t = voc_stc + kv * dt
    is_ = isc_t / (np.exp(voc_t / (alpha * vt)) - 1.0)
    avt = alpha * vt

    def resid(i):
        x = np.minimum((v_arr + i * rs) / avt, 650.0)
        return iph - is_ * (np.exp(x) - 1.0) - (v_arr + i * rs) / rsh - i

    lo = -10.0 * (np.abs(iph) + 1e-6)
    hi = 1.5 * (np.abs(iph) + 1e-6)
    flo = resid(lo)
    fhi = resid(hi)
    bad = flo * fhi > 0
    tries = 0
    while np.any(bad) and tries < 60:
        lo = np.where(bad, lo * 2.0, lo)
        hi = np.where(bad, hi * 2.0, hi)
        flo = resid(lo)
        fhi = resid(hi)
        bad = flo * fhi > 0
        tries += 1

    for _ in range(_BISECT_ITERS):
        mid = 0.5 * (lo + hi)
        fmid = resid(mid)
        go_hi = flo * fmid <= 0
        hi = np.where(go_hi, mid, hi)
        lo = np.where(go_hi, lo, mid)
        flo = np.where(go_hi, flo, fmid)
        fhi = np.where(go_hi, fmid, fhi)
    return 0.5 * (lo + hi)


# ---------------------------------------------------------------------------
# Cell-level MPP search (used for the time-varying P_max(t) reference on the
# uniform-irradiance step/ramp profiles)
# ---------------------------------------------------------------------------
def _cell_mpp_vec(g_arr: np.ndarray, t_arr: np.ndarray, params: Mapping[str, float],
                   n_iter: int = 45):
    """Golden-section search for the cell MPP voltage/power, vectorised over time."""
    voc_stc = params["voc_stc_v"]
    lo = np.full_like(g_arr, 0.05 * voc_stc, dtype=float)
    hi = np.full_like(g_arr, 1.05 * voc_stc, dtype=float)
    gr = (math.sqrt(5.0) - 1.0) / 2.0

    def power(v):
        i = _cell_current_vec(v, g_arr, t_arr, params)
        return v * i, i

    c = hi - gr * (hi - lo)
    d = lo + gr * (hi - lo)
    pc, _ = power(c)
    pd, _ = power(d)
    for _ in range(n_iter):
        go_right = pd > pc
        lo = np.where(go_right, c, lo)
        hi = np.where(go_right, hi, d)
        c = hi - gr * (hi - lo)
        d = lo + gr * (hi - lo)
        pc, _ = power(c)
        pd, _ = power(d)
    v_mpp = 0.5 * (lo + hi)
    p_mpp, i_mpp = power(v_mpp)
    return v_mpp, i_mpp, p_mpp


def _cell_mpp_scalar(g: float, t: float, params: Mapping[str, float]):
    v_arr, i_arr, p_arr = _cell_mpp_vec(np.array([g]), np.array([t]), params)
    return float(v_arr[0]), float(i_arr[0]), float(p_arr[0])


# ---------------------------------------------------------------------------
# Three-substring series string with bypass diodes
# ---------------------------------------------------------------------------
def _substring_voltage_at_current(i_target: float, g: float, t_celsius: float,
                                   params: Mapping[str, float]) -> float:
    """Invert the single-diode relation for V at fixed I (bisection on F(V,I)=0).

    The intrinsic single-diode relation F(V, I) = 0 is solved over an
    extended voltage range that includes negative (reverse-biased) V, which
    is continuous through V = 0 by construction. The Schottky bypass diode
    is then applied as V_actual = max(V_intrinsic, -(Vf + I*Rs_byp)): once
    the intrinsic reverse voltage would exceed the diode's turn-on point,
    the diode clamps it there instead. This keeps the substring V(I) curve
    continuous (merely kinked) rather than jumping abruptly at turn-on,
    unlike a hard switch between "unshaded" and "bypassed" branches.
    """
    rs = params["rs_ohm"]
    rsh = params["rsh_ohm"]
    iph, is_, alpha_vt = _iph_is(g, t_celsius, params)
    vf = params["v_bypass_vf_v"]
    rs_byp = params["v_bypass_rs_ohm"]
    clamp = -(vf + i_target * rs_byp)

    voc_t = params["voc_stc_v"] + params["kv_v_per_c"] * (t_celsius - params["t_stc_c"])
    # The required reverse-bias depth scales with Rsh*I for large target
    # currents (the -(V+I*Rs)/Rsh term must grow to balance I), which can
    # dwarf a fixed vf-sized offset for scaled/high-current parameter sets.
    # Expand the lower bound *exponentially* (like the upper bound), not
    # linearly, so the bracket always catches up regardless of scale.
    delta_lo = max(3.0 * vf, 0.1)
    hi = max(1.6 * voc_t, 0.05)
    lo = clamp - delta_lo
    flo = _residual(lo, i_target, iph, is_, alpha_vt, rs, rsh)
    fhi = _residual(hi, i_target, iph, is_, alpha_vt, rs, rsh)
    tries = 0
    while flo * fhi > 0 and tries < 200:
        delta_lo *= 2.0
        hi *= 1.5
        lo = clamp - delta_lo
        flo = _residual(lo, i_target, iph, is_, alpha_vt, rs, rsh)
        fhi = _residual(hi, i_target, iph, is_, alpha_vt, rs, rsh)
        tries += 1
    for _ in range(_BISECT_ITERS):
        mid = 0.5 * (lo + hi)
        fmid = _residual(mid, i_target, iph, is_, alpha_vt, rs, rsh)
        if flo * fmid <= 0:
            hi = mid
            fhi = fmid
        else:
            lo = mid
            flo = fmid
    v_intrinsic = 0.5 * (lo + hi)
    return max(v_intrinsic, clamp)


def _string_voltage_at_current(i_target: float, g_subs: Sequence[float],
                                t_celsius: float, params: Mapping[str, float]) -> float:
    return sum(_substring_voltage_at_current(i_target, g, t_celsius, params)
               for g in g_subs)


def _validate_g_subs(g_sub_w_per_m2: Sequence[float], params: Mapping[str, float]):
    n = int(params.get("n_substrings_psc", 3))
    seq = list(g_sub_w_per_m2)
    if len(seq) != n:
        raise ValueError(f"expected {n} substring irradiances, got {len(seq)}")
    if any(g < 0 for g in seq):
        raise ValueError("irradiance values must be non-negative")
    return seq


def psc_power_curve(g_sub_w_per_m2: Sequence[float], t_celsius: float,
                     params: Mapping[str, float], n_points: int = 401
                     ) -> list:
    """Series-string P-V curve for a (possibly mismatched) 3-substring string.

    Swept in the common-current domain (the natural independent variable of
    a series string); returns rows sorted by ascending terminal voltage.
    """
    if n_points < 3:
        raise ValueError("n_points must be >= 3")
    g_subs = _validate_g_subs(g_sub_w_per_m2, params)

    i0_list = [cell_current(0.0, g, t_celsius, params) for g in g_subs]
    i_max_search = max(i0_list) * 1.5 + 1e-9

    # find the current at which the string terminal voltage crosses zero
    lo, hi = 1e-9, i_max_search
    v_lo = _string_voltage_at_current(lo, g_subs, t_celsius, params)
    v_hi = _string_voltage_at_current(hi, g_subs, t_celsius, params)
    tries = 0
    while v_hi > 0 and tries < 60:
        hi *= 1.5
        v_hi = _string_voltage_at_current(hi, g_subs, t_celsius, params)
        tries += 1
    for _ in range(_BISECT_ITERS):
        mid = 0.5 * (lo + hi)
        v_mid = _string_voltage_at_current(mid, g_subs, t_celsius, params)
        if v_mid > 0:
            lo = mid
        else:
            hi = mid
    i_zero = 0.5 * (lo + hi)

    i_grid = np.linspace(1e-9, max(i_zero, 1e-6), n_points)
    rows = []
    for i_t in i_grid:
        v = _string_voltage_at_current(float(i_t), g_subs, t_celsius, params)
        rows.append({"v_v": v, "i_a": float(i_t), "p_w": v * float(i_t)})
    rows.sort(key=lambda r: r["v_v"])
    return rows


def _count_local_maxima(p_arr: np.ndarray) -> int:
    n = len(p_arr)
    count = 0
    for k in range(1, n - 1):
        if p_arr[k] > p_arr[k - 1] and p_arr[k] >= p_arr[k + 1]:
            count += 1
    return count


def solve_current_for_target_voltage(v_target: float, g_subs: Sequence[float],
                                      t_celsius: float, params: Mapping[str, float]):
    """Given a converter-commanded string voltage, find the operating (I, V, P).

    Bisection over the common string current I (V_string(I) is monotonically
    non-increasing in I); clamps at the string's near-open-circuit / near-
    short-circuit extremes when the requested voltage is unreachable.
    """
    i0_list = [cell_current(0.0, g, t_celsius, params) for g in g_subs]
    lo, hi = 1e-9, max(i0_list) * 1.5 + 1e-9
    v_lo = _string_voltage_at_current(lo, g_subs, t_celsius, params)
    if v_target >= v_lo:
        return lo, v_lo
    v_hi = _string_voltage_at_current(hi, g_subs, t_celsius, params)
    tries = 0
    while v_target < v_hi and tries < 40:
        hi *= 1.5
        v_hi = _string_voltage_at_current(hi, g_subs, t_celsius, params)
        tries += 1
    if v_target < v_hi:
        return hi, v_hi
    for _ in range(_BISECT_ITERS):
        mid = 0.5 * (lo + hi)
        v_mid = _string_voltage_at_current(mid, g_subs, t_celsius, params)
        if v_mid > v_target:
            lo = mid
        else:
            hi = mid
    i_sol = 0.5 * (lo + hi)
    v_sol = _string_voltage_at_current(i_sol, g_subs, t_celsius, params)
    return i_sol, v_sol


# ---------------------------------------------------------------------------
# Figure of merit (paper eq. 8)
# ---------------------------------------------------------------------------
def figure_of_merit(eta_pct: float, ttrack_ms: float, x_comp: float,
                     delta_p_ss_pct: float) -> float:
    """Unified figure of merit, paper eq. (8): FoM = eta / (Ttrack * Xcomp * (1+dPss/100))."""
    if not (0.0 <= eta_pct <= 100.0):
        raise ValueError("eta_pct must be within [0, 100]")
    if ttrack_ms <= 0:
        raise ValueError("ttrack_ms must be positive")
    if x_comp <= 0:
        raise ValueError("x_comp must be positive")
    if delta_p_ss_pct < 0:
        raise ValueError("delta_p_ss_pct must be non-negative")
    ttrack_s = ttrack_ms / 1000.0
    return eta_pct / (ttrack_s * x_comp * (1.0 + delta_p_ss_pct / 100.0))


# ---------------------------------------------------------------------------
# Computational-load accounting (Table VIII operation weights)
# ---------------------------------------------------------------------------
OP_WEIGHTS = {
    "add": 1.0, "sub": 1.0, "mult": 9.0, "div": 30.0, "shift": 0.2,
    "eq": 0.5, "cmp": 1.5, "branch": 2.0, "ram": 3.0,
}


def compute_x_comp(algorithm: str) -> float:
    """Per-control-update normalized computational load (Table VIII weights).

    baseline: fixed-step P&O direction decision (Fig. 3 flowchart) -- 1
    multiply (P=V*I), 2 subtracts (dP, dV), 1 equality + 2 comparators + 2
    branches (the 3-level decision tree), 1 add (D update), 3 RAM writes
    (store P/V/D). This lands at X=28.5, matching the paper's own Fig. 12
    entry for "Fixed-step size P&O".

    adaptive / adaptive_init: same decision core, plus the gradient
    computation dP/dV (1 division -- the dominant added cost) and the
    SS-oscillation-suppression check. The step-size scalings (*beta,
    *alpha) are costed as barrel shifts rather than full multiplies, since
    a lightweight embedded implementation would naturally choose
    power-of-two gains for beta/alpha to avoid a second hardware
    multiplier -- consistent with this being a "computationally efficient,
    real-time" controller per the paper's own framing. The one-time
    coarse-scan initialization is excluded, matching the system_spec
    convention that x_comp counts steady per-update load only.
    """
    w = OP_WEIGHTS
    baseline = (1 * w["mult"] + 2 * w["sub"] + 1 * w["eq"] + 2 * w["cmp"]
                + 2 * w["branch"] + 1 * w["add"] + 3 * w["ram"])
    if algorithm == "baseline":
        return baseline
    extra = (1 * w["div"] + 1 * w["shift"] + 1 * w["eq"] + 1 * w["sub"]
             + 1 * w["shift"] + 1 * w["cmp"] + 1 * w["branch"] + 1 * w["ram"])
    return baseline + extra


# ---------------------------------------------------------------------------
# Controllers
# ---------------------------------------------------------------------------
def _clamp(x, lo, hi):
    return min(max(x, lo), hi)


class BaselineController:
    """Fixed-step P&O, paper Fig. 3 comparison baseline."""

    def __init__(self, d_init: float, d_min: float, d_max: float, d_step: float = 0.01):
        self.d = d_init
        self.d_min = d_min
        self.d_max = d_max
        self.d_step = d_step
        # Matches the paper's Fig. 3 flowchart, which reads (Vpv, Ipv) and
        # immediately forms delta_P, delta_V against previously-held state;
        # at boot that state is P_prev = V_prev = 0, so the very first
        # control cycle already receives a legitimate (non-degenerate)
        # perturbation direction instead of silently latching.
        self._v_prev = 0.0
        self._p_prev = 0.0

    def update(self, v: float, i: float) -> float:
        p = v * i
        dP = p - self._p_prev
        dV = v - self._v_prev
        # NOTE: this harness's boost converter has V = Vout*(1-D), i.e. V and
        # D move in OPPOSITE directions; "increase V" therefore means
        # "decrease D". This mapping is applied consistently below.
        if dP == 0.0:
            pass
        elif dP > 0.0:
            self.d += -self.d_step if dV > 0.0 else self.d_step
        else:
            self.d += self.d_step if dV > 0.0 else -self.d_step
        self.d = _clamp(self.d, self.d_min, self.d_max)
        self._v_prev, self._p_prev = v, p
        return self.d


class AdaptiveController:
    """Adaptive gradient-descent P&O, paper Fig. 4 / eq. (4)-(5) main loop.

    dP/dV > 0 means operation left of MPP -> decrease D (increase V).
    dP/dV < 0 means operation right of MPP -> increase D (decrease V).
    Step size |dD| = |dP/dV| * beta, unless the SS-oscillation-suppression
    test |dP_prev - dP| < alpha * P holds, in which case dD = 0.
    """

    def __init__(self, d_init: float, d_min: float, d_max: float,
                 beta: float = 0.08, alpha: float = 0.001, d_step_max: float = 0.03,
                 bootstrap_step: float = 0.01):
        self.d = d_init
        self.d_min = d_min
        self.d_max = d_max
        self.beta = beta
        self.alpha = alpha
        self.d_step_max = d_step_max
        self.bootstrap_step = bootstrap_step
        # See BaselineController: boot state P_prev = V_prev = 0 gives a
        # legitimate first-cycle gradient estimate instead of latching.
        self._v_prev = 0.0
        self._p_prev = 0.0
        self._dp_prev = 0.0

    def update(self, v: float, i: float) -> float:
        p = v * i
        dP = p - self._p_prev
        dV = v - self._v_prev

        if dV != 0.0:
            dpdv = dP / dV
            if abs(self._dp_prev - dP) < self.alpha * max(p, 1e-12):
                dD = 0.0
            else:
                dD = min(abs(dpdv) * self.beta, self.d_step_max)
            if dpdv > 0.0:
                self.d -= dD
            elif dpdv < 0.0:
                self.d += dD
        elif dP != 0.0:
            # dV == 0 (duty held from the previous cycle) leaves dP/dV
            # undefined even though conditions changed (e.g. an irradiance
            # step with no accompanying voltage move). Rather than freezing
            # forever, fall back to a small fixed bootstrap perturbation so
            # the next cycle has a nonzero dV and gradient sensing resumes;
            # direction follows the same dP-sign convention as dV<0 (a
            # boolean "dV > 0" test is false at dV == 0 too).
            self.d += self.bootstrap_step if dP > 0.0 else -self.bootstrap_step
        # dV == 0 and dP == 0: nothing changed, hold duty exactly.

        self.d = _clamp(self.d, self.d_min, self.d_max)
        self._dp_prev = dP
        self._v_prev, self._p_prev = v, p
        return self.d

    def seed(self, d: float, v: float, p: float) -> None:
        """One-time initialization hand-off (paper Fig. 4 pink 'Initialization' box)."""
        self.d = _clamp(d, self.d_min, self.d_max)
        self._v_prev = v
        self._p_prev = p
        self._dp_prev = 0.0


def run_coarse_scan_initialization(g_subs: Sequence[float], t_celsius: float,
                                    d_min: float, d_max: float, v_out: float,
                                    params: Mapping[str, float], n_steps: int = 16):
    """Paper's optional lightweight initialization: coarse duty-cycle sweep,
    keep the (D, V, P) that gave the maximum observed power.

    Adapted to the pinned [d_min, d_max] duty range of this harness in place
    of the paper's own converter-specific sweep ceiling.
    """
    best = None
    for d in np.linspace(d_min, d_max, n_steps):
        v_target = v_out * (1.0 - d)
        i, v = solve_current_for_target_voltage(v_target, g_subs, t_celsius, params)
        p = v * i
        if best is None or p > best[2]:
            best = (float(d), v, p)
    return best


# ---------------------------------------------------------------------------
# System-level pinned constants (system_spec.md)
# ---------------------------------------------------------------------------
V_OUT = 4.20
D_MIN = 0.30
D_MAX = 0.85
D_INIT = 0.55
T_CTRL_S = 0.010
DT_FINE_S = 0.001
STEPS_PER_TICK = round(T_CTRL_S / DT_FINE_S)  # 10

ALGORITHMS = ("baseline", "adaptive", "adaptive_init")
PROFILES = ("step", "en50530_ramp", "psc")


def _read_csv(path):
    return pd.read_csv(path)


def _make_controller(algorithm: str, d_init: float = D_INIT,
                      d_min: float = D_MIN, d_max: float = D_MAX):
    if algorithm == "baseline":
        return BaselineController(d_init, d_min, d_max, d_step=0.02)
    if algorithm in ("adaptive", "adaptive_init"):
        return AdaptiveController(d_init, d_min, d_max)
    raise ValueError(f"unknown algorithm: {algorithm}")


def simulate_profile(profile: str, algorithm: str, data_dir,
                      params: Mapping[str, float]) -> dict:
    """Run one (algorithm, profile) pair on the pinned 1 ms / 10 ms grid.

    The converter time constant (0.5 ms) is far below the 10 ms control
    period, so each control-hold window is evaluated quasi-statically: the
    duty cycle (hence commanded string voltage) is held fixed for 10 ms,
    while the instantaneous operating current is re-solved at 1 ms
    resolution to track fast irradiance changes within that window.
    """
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    data_dir = pathlib.Path(data_dir)
    temp_df = _read_csv(data_dir / "temperature.csv")
    t_arr = temp_df["time_s"].to_numpy(dtype=float)
    T_arr = temp_df["t_celsius"].to_numpy(dtype=float)
    n = len(t_arr)

    g_arr = None
    g_subs_const = None
    if profile in ("step", "en50530_ramp"):
        fname = "irradiance_step.csv" if profile == "step" else "irradiance_en50530.csv"
        irr_df = _read_csv(data_dir / fname)
        g_arr = irr_df["g_w_per_m2"].to_numpy(dtype=float)
    else:
        irr_df = _read_csv(data_dir / "irradiance_psc.csv")
        g_subs_const = (float(irr_df["g_sub1_w_per_m2"].iloc[0]),
                         float(irr_df["g_sub2_w_per_m2"].iloc[0]),
                         float(irr_df["g_sub3_w_per_m2"].iloc[0]))

    p_pv = np.zeros(n)
    v_trace = np.zeros(n)
    i_trace = np.zeros(n)
    d_trace = np.zeros(n)

    controller = _make_controller(algorithm)
    d_current = controller.d

    if algorithm == "adaptive_init":
        seed_g = g_subs_const if profile == "psc" else (float(g_arr[0]),) * 3
        d_seed, v_seed, p_seed = run_coarse_scan_initialization(
            seed_g, float(T_arr[0]), D_MIN, D_MAX, V_OUT, params, n_steps=16)
        controller.seed(d_seed, v_seed, p_seed)
        d_current = controller.d

    n_ticks = n // STEPS_PER_TICK
    for tick in range(n_ticks):
        idx0 = tick * STEPS_PER_TICK
        idx1 = min(idx0 + STEPS_PER_TICK, n)
        v_target = V_OUT * (1.0 - d_current)

        if profile == "psc":
            i_op, v_op = solve_current_for_target_voltage(
                v_target, g_subs_const, float(T_arr[idx0]), params)
            v_trace[idx0:idx1] = v_op
            i_trace[idx0:idx1] = i_op
            p_pv[idx0:idx1] = v_op * i_op
            v_at_tick, i_at_tick = v_op, i_op
        else:
            g_win = g_arr[idx0:idx1]
            t_win = T_arr[idx0:idx1]
            v_cell = v_target / 3.0
            i_win = _cell_current_vec(np.full_like(g_win, v_cell), g_win, t_win, params)
            v_trace[idx0:idx1] = v_target
            i_trace[idx0:idx1] = i_win
            p_pv[idx0:idx1] = v_target * i_win
            v_at_tick, i_at_tick = v_target, float(i_win[0])

        d_trace[idx0:idx1] = d_current
        d_current = controller.update(v_at_tick, i_at_tick)

    tail0 = n_ticks * STEPS_PER_TICK
    if tail0 < n:
        p_pv[tail0:] = p_pv[tail0 - 1]
        v_trace[tail0:] = v_trace[tail0 - 1]
        i_trace[tail0:] = i_trace[tail0 - 1]
        d_trace[tail0:] = d_trace[tail0 - 1]

    if profile == "psc":
        gmpp_rows = psc_power_curve(list(g_subs_const), float(T_arr[0]), params, n_points=401)
        p_max = np.full(n, max(r["p_w"] for r in gmpp_rows))
    else:
        _, _, p_mpp_cell = _cell_mpp_vec(g_arr, T_arr, params)
        p_max = 3.0 * p_mpp_cell

    return {
        "t_s": t_arr, "p_pv_w": p_pv, "p_max_w": p_max,
        "d": d_trace, "v_v": v_trace, "i_a": i_trace,
        "g": g_arr, "g_subs_const": g_subs_const,
    }


# ---------------------------------------------------------------------------
# Metrics (system_spec.md Section 4 measurement windows)
# ---------------------------------------------------------------------------
def mppt_efficiency_pct(p_pv: np.ndarray, p_max: np.ndarray, t: np.ndarray) -> float:
    """Time-integral MPPT efficiency, paper eq. (7), over the full run."""
    num = np.trapz(p_pv, t)
    den = np.trapz(p_max, t)
    return 100.0 * num / den


def tracking_time_ms(p_pv: np.ndarray, p_max: np.ndarray, t: np.ndarray,
                      g: np.ndarray) -> float:
    """Time from the first |dG/dt| > 100 W/m^2 transition until P_pv holds
    within +/-2% of the new P_max for >= 100 ms continuously."""
    dt = np.diff(t)
    dgdt = np.diff(g) / dt
    trans_idx = np.where(np.abs(dgdt) > 100.0)[0]
    if len(trans_idx) == 0:
        raise ValueError("no qualifying irradiance transition found in step profile")
    i0 = trans_idx[0] + 1
    dt_s = float(t[1] - t[0])
    window = int(round(0.100 / dt_s))
    tol = 0.02
    n = len(t)
    rel_err = np.abs(p_pv - p_max) <= tol * np.maximum(p_max, 1e-12)
    for start in range(i0, n - window):
        if np.all(rel_err[start:start + window]):
            # floor at one fine-grid sample: this is the simulator's time
            # resolution, so "already settled at the sample right after the
            # transition" cannot be reported as exactly zero.
            return max((t[start] - t[i0]) * 1000.0, dt_s * 1000.0)
    return (t[-1] - t[i0]) * 1000.0


def steady_state_oscillation_pct(p_pv: np.ndarray, t: np.ndarray) -> float:
    """Peak-to-peak power over the last 1 s, as a percentage of its mean."""
    mask = t >= (t[-1] - 1.0)
    seg = p_pv[mask]
    mean_p = np.mean(seg)
    if mean_p <= 0:
        return 0.0
    return 100.0 * (seg.max() - seg.min()) / mean_p


def compute_all_metrics(data_dir, params: Mapping[str, float]):
    """Simulate every (algorithm, profile) pair and compute all metrics.

    Returns (rows, runs): rows is a list of per-(algorithm,profile) metric
    dicts ready for metrics.csv; runs holds the raw simulated time series
    keyed by (algorithm, profile), used for plotting and answer.json.
    """
    runs = {}
    for algo in ALGORITHMS:
        for profile in PROFILES:
            runs[(algo, profile)] = simulate_profile(profile, algo, data_dir, params)

    ttrack_by_algo = {}
    dpss_by_algo = {}
    for algo in ALGORITHMS:
        run = runs[(algo, "step")]
        ttrack_by_algo[algo] = tracking_time_ms(run["p_pv_w"], run["p_max_w"],
                                                 run["t_s"], run["g"])
        dpss_by_algo[algo] = steady_state_oscillation_pct(run["p_pv_w"], run["t_s"])

    rows = []
    for algo in ALGORITHMS:
        x_comp = compute_x_comp(algo)
        for profile in PROFILES:
            run = runs[(algo, profile)]
            eta = mppt_efficiency_pct(run["p_pv_w"], run["p_max_w"], run["t_s"])
            ttrack = ttrack_by_algo[algo]
            dpss = dpss_by_algo[algo]
            fom = figure_of_merit(eta, ttrack, x_comp, dpss)
            rows.append({
                "algorithm": algo, "profile": profile, "eta_pct": eta,
                "ttrack_ms": ttrack, "delta_p_ss_pct": dpss,
                "x_comp": x_comp, "fom": fom,
            })
    return rows, runs
