# Low-Power PV Harvester System Specification

This document pins the deterministic simulator geometry and task-specific
measurement windows. It does not define the MPPT controller update law, the
startup routine, the figure-of-merit expression, or the operation-count table;
those must be recovered from the mounted paper
`ahmadi_serdijn_2025.pdf`.

All inputs are local. Do not download external data or substitute parameter
tables. The time grid for `irradiance_step.csv`,
`irradiance_en50530.csv`, `irradiance_psc.csv`, and `temperature.csv` is
`0.0, 0.001, ..., 5.000 s` (5001 samples).

## 1. PV cell model

Each substring uses the single-diode PV model and irradiance/temperature
scaling described in the mounted paper. `pv_module.json` provides the fitted
parameters needed for this task:

- photocurrent and saturation-current reference values;
- ideality/thermal-voltage constants;
- series and shunt resistances;
- STC open-circuit and short-circuit references;
- temperature coefficients;
- bypass-diode forward drop and series resistance.

Use `k_B = 1.380649e-23 J/K` and `q_e = 1.602176634e-19 C`.
The parameter set is calibrated so the cell-level STC peak power is close to
the paper's 93.3 mW reference.

## 2. Three-substring series string

The harvester is always a series string of three identical substrings.
The single-irradiance files describe uniform illumination: every substring
receives the same `g_w_per_m2`. The partial-shading file provides
`g_sub1_w_per_m2`, `g_sub2_w_per_m2`, and `g_sub3_w_per_m2`, one irradiance
column per substring. The temperature file uses `t_celsius`.

At a common string current, each substring contributes its own terminal
voltage. The string terminal voltage is the sum of the three substring
contributions, with each substring clamped at its Schottky bypass-diode drop
when the substring would otherwise be reverse-biased. The partial-shading
profile is designed to produce multiple local maxima on the string P-V curve.

## 3. Converter and control-loop geometry

The PV is loaded by a two-phase interleaved boost converter regulating a
nominal `V_out = 4.20 V` Li-ion bus. The PV-side terminal-voltage target is
set by the duty cycle and must remain inside `[D_min, D_max] = [0.30, 0.85]`.
The useful string voltage range is covered by these duty-cycle limits.

The converter input-voltage response has time constant `tau_conv = 0.5 ms`.
Both the fixed-step baseline and the paper reference controller operate at
`T_ctrl = 10 ms` (100 Hz), sample `(V_pv, I_pv)` at each control update, and
hold the new duty cycle until the next control update. A quasi-steady-state
evaluation at the control updates is acceptable; a continuous first-order
integration on the same time grid is also acceptable.

Both non-initialized controllers start from `D_init = 0.55`. The initialized
paper-reference variant may replace that start value only through the
one-time initialization described by the paper.

## 4. Metric windows used by this task

The paper defines MPPT efficiency, tracking time, steady-state oscillation,
the unified figure of merit, and normalized computational load. This task uses
the following deterministic measurement windows when applying those paper
definitions:

- MPPT efficiency is integrated over the full 5 second simulation for each
  profile.
- Tracking time is measured on the step profile from the first irradiance
  transition with `|dG/dt| > 100 W/m^2` to the first instant after which
  harvested PV power remains within +/-2 percent of the new available maximum
  for at least 100 ms continuously.
- The single worst-case tracking-time value from the step profile is used for
  each algorithm's cross-profile figure-of-merit aggregation, matching the
  paper's convention for comparing controllers.
- Steady-state oscillation is measured over the last 1 second of the step
  profile, after the post-step steady state is reached.
- Normalized computational load counts only MPPT-controller arithmetic per
  control update. Do not charge the PV simulator, root finder, plotting code,
  or converter model to the controller load.

## 5. Partial-shading profile

`irradiance_psc.csv` holds the three substring irradiances constant for 5.0 s
at 25 degC. Starting from `D_init = 0.55` places a local-controller baseline
near a local maximum rather than the global maximum. The initialized
paper-reference controller is expected to identify the global operating
region before the main loop begins.

## 6. STC pre-condition

Before running any MPPT loop, derive the cell-level peak power at STC from
`pv_module.json` by sweeping voltage over the useful single-cell range and
solving the single-diode current equation at each sample. The derived value
must lie within 5 percent of 93.3 mW.
