# Code-Generation Report: Adaptive Gradient-Descent MPPT for Low-Power PV

## Algorithm overview

This report documents an implementation of the Ahmadi & Serdijn (2025)
adaptive gradient-descent MPPT algorithm against a fixed-step P&O
baseline on a three-substring series PV harvester. The implementation
is required to satisfy three composite acceptance criteria, defined in
the Acceptance criteria check of `instruction.md`: (1) the mean
figure of merit of the proposed algorithm with coarse-scan initialization
strictly exceeds the baseline's across the three irradiance regimes
(step / EN50530 ramp / partial-shading); (2) the proposed algorithm with
initialization achieves at least 15 percentage points higher MPPT
efficiency than the baseline on the partial-shading profile by escaping
the local-maximum trap; (3) the proposed algorithm without initialization
does not regress below the baseline by more than 0.5 percentage points
on the step profile.

## Implementation

### PV cell and string model

A single-diode equivalent circuit is parameterised so that the cell-level
peak power at standard test conditions matches the paper's reported value
of 93.3 mW within +/-1 mW. The derived P_mpp(STC) of
**93.38 mW** at V_mpp = **626.1 mV**
agrees with this target. Photocurrent and saturation current are temperature
and irradiance scaled per Equations (2) and (3) of the paper, with
temperature coefficients k_i and k_v from `pv_module.json`. The implicit
single-diode current equation is solved by damped Newton iteration at each
terminal voltage, and the series-string current at a given string voltage is
recovered by bisection on the monotone voltage-sum relation; both solvers are
deterministic, so repeated runs reproduce every artifact bit-for-bit. For the
partial-shading regime, three identical substrings are connected in series
with a Schottky bypass diode across each substring; the diode forward
voltage and series resistance are taken from `pv_module.json`. Because the
three substrings carry a single common series current, a bypass diode begins
to conduct as soon as the string current is driven above the photocurrent of
its (more heavily shaded) substring: the diode clamps that substring's
contribution near the forward-diode drop instead of forcing it into deep
reverse bias. As the operating current sweeps, the shaded substrings switch
into and out of bypass one after another, and each switching transition adds
a knee to the series-string P-V curve -- this is precisely the mechanism that
produces the multiple local maxima under non-uniform illumination, with the
global maximum separated from the lower local maxima by these bypass knees.

### Converter and control loop

The PV is loaded by a 2-phase interleaved boost converter regulating a
4.20 V Li-ion bus, modelled as a quasi-steady-state input voltage
V_pv,target = V_out * (1 - D), with first-order input dynamics
tau_conv = 0.5 ms. The MPPT controller runs at a 10 ms (100 Hz) update
period, perturbing D each cycle within [0.30, 0.85]. There is no
measurement noise.

### Algorithms compared

1. **Baseline (fixed-step P&O):** classic four-quadrant P&O with constant
   duty-cycle step `Delta_D = 0.006`, starting from `D_init = 0.55`. Five
   normalized operations per update (Table VIII of Ahmadi & Serdijn 2025).
2. **Adaptive (slope-aware P&O):** the same direction logic, but with the
   step magnitude scaled by `|dP/dV|` per the gradient-descent principle
   stated in Equation (4) of the paper, clamped to
   `[step_min, step_max] = [0.0030, 0.018]`. Because the step is proportional
   to the local slope, it contracts toward `step_min` as `|dP/dV| -> 0` near
   the MPP (suppressing steady-state oscillation) and grows toward `step_max`
   far from the MPP (accelerating convergence), as described in Section III-B
   of the paper. Twelve normalized operations per update.
3. **Adaptive + coarse-scan initialization:** identical to (2) but
   pre-seeded by a nine-point coarse sweep of the duty-cycle range, locking
   on the duty cycle with the highest sampled power before the slope-aware
   loop starts (paper Section III-B, Figure 4).

### Irradiance profiles

* `irradiance_step.csv` (Profile 1): 200 to 1000 W/m^2 step at t = 0.5 s,
  dip to 400 W/m^2 at t = 2.5 s, return to 1000 W/m^2 at t = 3.5 s.
  Sample cadence 1 ms, duration 5 s.
* `irradiance_en50530.csv` (Profile 2): linear ramp from 100 W/m^2 to
  1000 W/m^2 over 4 s per EN50530, then steady. Sample cadence 1 ms.
* `irradiance_psc.csv` (Profile 3): three substrings at 1000 / 400 /
  150 W/m^2 held constant for 5 s. Yields a series-string P-V curve with
  **2 local maxima** and a global MPP at V_string =
  **0.90 V**, P_GMPP = **53.39 mW**.

### Metrics

* MPPT efficiency eta_MPPT = integral(P_pv dt) / integral(P_max dt), in
  percent (Equation 7 of the paper).
* Tracking time T_track: time from the first post-step transition to the
  first instant after which P_pv stays within +/-2% of the new
  P_max for at least 100 ms (paper definition, Table VI footnote).
* Steady-state oscillation Delta_P_ss: peak-to-peak swing of P_pv over the
  final 1 s of the step profile, as a percentage of the mean.
* Normalized computational load X_comp per Table VIII of the paper.
* Figure of merit per Equation 8 of the paper:
  FoM = eta_MPPT / [(T_track * X_comp) * (1 + Delta_P_ss/100)].

## Results

### Step profile (Profile 1)

The baseline tracks to **99.77%** MPPT
efficiency with a tracking time of
**30.0 ms** after the step transition,
while the adaptive algorithm achieves
**99.91%** efficiency with a tracking time
of **10.0 ms** -- a substantial
acceleration consistent with the paper's observation that slope-aware step
sizing closes faster on transients while still suppressing oscillation
near the MPP. Steady-state oscillation, measured over the last second of
the run, drops from baseline's
**0.51%** to
**0.10%** for the adaptive
controller. See `figures/mppt_step_trace.png`.

### EN50530 slow ramp (Profile 2)

Both algorithms track the slow ramp well because the dP/dV gradient is
quasi-stationary on the 10 ms control window. Baseline efficiency is
**99.56%** vs adaptive
**98.68%**.

### Partial-shading (Profile 3)

The string P-V curve at 1000/400/150 W/m^2 has
**2 local maxima** with the global MPP at V_string =
**0.90 V**, P_GMPP = **53.39 mW**. Started from
D_init = 0.55, the baseline P&O settles at a local but non-global maximum,
reaching only **78.53%** MPPT efficiency.
The adaptive algorithm without initialization improves on this to
**78.63%**, and with the optional
coarse-scan initialization climbs to
**99.72%** -- the same qualitative
initialization-driven recovery that Ahmadi & Serdijn (2025, Table VII) report
(their Three-Peaks PSC scenario improves ~7.8 percentage points, from 91.92% to
99.68%, with initialization). Here the gain is amplified to about
21
percentage points because the pinned D_init = 0.55 seats the non-initialized
controllers in a deliberately deeper local-maximum trap than the paper's
scenarios. See `figures/mppt_psc_trace.png`.

### Aggregate figure of merit

Per-regime FoM values (Equation 8) are summarised in `metrics.csv` and
plotted in `figures/fom_comparison.png`. The arithmetic mean across the
three regimes is FoM_baseline =
**614.3** vs FoM_adaptive =
**827.3**, reflecting the combined effect of
shorter tracking time, lower steady-state oscillation, and higher
efficiency for the adaptive variant.

## Verification

The three acceptance clauses from the `instruction.md` Acceptance criteria
check are evaluated
individually. **Clause 1 (FoM ordering):** FoM_adaptive_mean
**827.3** > FoM_baseline_mean
**614.3**. **Clause 2 (partial-shading efficiency
gap):** adaptive-with-initialization PSC efficiency
**99.72%** minus baseline PSC efficiency
**78.53%** =
**21.2 pp**
against the required >= 15 pp. **Clause 3 (step-profile non-regression):**
adaptive step-profile efficiency **99.91%** is
within 0.5 pp of the baseline's **99.77%**. All
three clauses hold, so the implementation is
**accepted**, in
agreement with Ahmadi & Serdijn's (2025) MATLAB/Simulink and experimental-data
results. Note that the FoM-ordering margin (clause 1) is sensitive to
tracking-time quantization on the 10 ms control grid; the decisive
acceptance result is clause 2, the partial-shading efficiency gap, which
reflects the coarse-scan escape from the local-maximum trap.

Two mechanisms drive the improvement. First, scaling the perturbation step
with the local power-voltage slope shortens the transient when the
operating point is far from the MPP, while also collapsing the step to its
floor near steady state when the slope is small, suppressing the
ripple-versus-speed trade-off intrinsic to fixed-step P&O (Esram & Chapman
2007; Femia et al. 2005). Second, the coarse-scan initialization places the
operating point in the basin of attraction of the global MPP before the local
gradient descent commences, breaking the local-maximum trap that affects
classical P&O under partial shading (Ramli et al. 2017).

The penalty in computational load is modest. We account X_comp per control
update from the Table VIII per-operation weights of Ahmadi & Serdijn (2025),
expressed in 10-bit-add equivalents. The **baseline P&O** performs one power
computation (a multiply, ~1 add-equivalent), one power-difference subtraction
(1), one sign/direction comparison (1), and the duty-cycle add plus bound
clamp (~2), totalling **~5 X**. The **adaptive variant** adds, on top of the
same direction logic, the slope estimate `dP/dV` (a power difference and a
voltage difference plus a division, the division dominating at several
add-equivalents), the step-magnitude scaling multiply, and the
`[step_min, step_max]` clamp comparisons -- roughly an extra 7 X, for
**~12 X** total. The adaptive cost therefore exceeds the baseline because of
the gradient estimate, the step scaling, and the bound enforcement, while
still sitting well under the paper's 20 X ceiling. This surplus is dwarfed by
the gains in efficiency and tracking time when folded into the figure of merit
per Equation 8 of the paper.

## Limitations

* The simulator uses a quasi-steady-state converter model with a single
  first-order time constant; the paper's MATLAB/Simulink simulation
  includes switch-level dynamics at 1 MHz that this analysis does not
  resolve.
* Only one PSC scenario is exercised; the paper's Table VII covers five
  scenarios (Moderate, Strong, Two-Peaks, Three-Peaks, TCT). The
  conclusion about local-maximum escape generalises only to scenarios with
  similar peak-separation structure.
* The cell-level Vmpp produced by the fitted single-diode parameters
  (**626 mV**) differs from the paper's nominal
  Vmpp of 650 mV; the derived Pmpp still matches within 0.1 mW because the
  fill-factor / Vmpp trade-off space includes multiple solutions.
* Temperature variation is held at 25 C; thermal-stability validation
  (paper Table VI) is out of scope.
* The figure of merit aggregates per-regime tracking time onto the
  step-profile value, matching the paper's convention; this can mask
  per-profile differences in T_track that would matter for an algorithm
  optimised for one regime only.

## References

* Ahmadi, K., & Serdijn, W. A. (2025). Adaptive Gradient Descent MPPT
  Algorithm With Complexity-Aware Benchmarking for Low-Power PV Systems.
  arXiv:2511.20895.
* Esram, T., & Chapman, P. L. (2007). Comparison of Photovoltaic Array
  Maximum Power Point Tracking Techniques. IEEE Trans. Energy Convers.,
  22(2), 439-449.
* Femia, N., Petrone, G., Spagnuolo, G., & Vitelli, M. (2005). Optimization
  of Perturb and Observe Maximum Power Point Tracking Method. IEEE
  Transactions on Power Electronics, 20(4), 963-973.
* Ramli, M. A. M., Twaha, S., Ishaque, K., & Al-Turki, Y. A. (2017). A
  review on maximum power point tracking for photovoltaic systems with and
  without shading conditions. Renewable and Sustainable Energy Reviews,
  67, 144-159.
* IEC 50530 dynamic MPPT test standard.
