# Distributed-PV Hosting Capacity Engineering Report

## Executive Summary

- **Hosting capacity scale**: 3.2 × baseline PV
- **Binding constraint**: voltage_high
- **Robust hosting capacity scale**: 2.2 × baseline PV
- **Binding stress scenario**: cool_clear_high_voltage
- **Critical bus (highest voltage)**: bus_08
- **Critical line (highest loading)**: line_01
- **Validation RMSE**: 0.009760 pu

---

## 1. Data Cleaning

The raw dataset covered 96 fifteen-minute intervals (time indices 0–95) for 10 load buses and 5 PV buses. The cleaning protocol applied three ordered steps:

**Step 1 — Interior-gap interpolation.** Linear interpolation replaced up to 2 consecutive missing values per series, but only where both a preceding and a following valid measurement existed (pandas `limit_area="inside"`). Four load gaps were filled: bus_03 at t=17–18 (two consecutive), bus_07 at t=51, and bus_10 at t=52. Three PV gaps were filled: bus_08 at t=48–49 and bus_10 at t=60. Their quality flags were updated to `interpolated`.

**Step 2 — PV edge-gap zeroing.** Any remaining NaN in PV series (leading/trailing values with no valid neighbor on that side) were set to zero, representing no available generation. No edge gaps were present in this dataset.

**Step 3 — Negative-load clipping.** bus_05 at t=79 reported −22 kW (a meter glitch), clipped to 0 kW with flag updated to `clipped`. Reactive power was left unchanged.

If any required measurement remained non-finite after these steps, the pipeline would have exited with a non-zero status without producing outputs. All series passed the finite check.

---

## 2. Power-Flow Method

### Base quantities

The 12.47 kV line-to-line, 5 MVA three-phase base yields:

- Z_base = V_LL² / S_3ph = 12 470² / 5 000 000 = 31.100180 Ω
- I_base = S_3ph / (√3 · V_LL) = 5 000 000 / (√3 · 12 470) = 231.4957 A

All line impedances and bus injections were converted to this per-unit system before iteration.

### Backward-forward sweep

For each candidate PV scale and each of the 96 time steps, a backward-forward sweep was solved iteratively:

1. **Flat start**: All bus voltages initialised at the slack reference.
2. **Backward sweep** (post-order, leaves → substation): Net apparent power at each bus (load − PV) was accumulated up the tree. Branch currents were computed as I = conj(S_subtree / V_bus) using the current voltage estimate. Line losses (|I|² Z) were included in the upstream accumulation.
3. **Forward sweep** (pre-order, substation → leaves): Bus voltages updated as V_j = V_parent − Z_ij · I_ij.
4. **Convergence**: Iteration stopped when max|V_new_mag − V_prev_mag| < 1e-10.

The slack bus was held at 1.025 pu throughout. Each power flow converges in well under 100 iterations for this 10-bus lightly-loaded radial.

### Radial impedance and electrical distance

In a radial feeder, each downstream bus is reached through the series impedance of all upstream line sections. A bus far from the substation accumulates larger voltage drops under heavy load, but also larger voltage rises when PV generation exceeds local consumption. The cumulative R + jX of the path from source to bus determines how strongly that bus voltage responds to power-flow changes — buses at greater electrical distance (higher path impedance) show larger voltage deviations per unit of injected power. This is why the critical (highest-voltage) bus is typically at or near the end of the longest or highest-impedance lateral.

---

## 3. Line Loading and Thermal Limits

Each line's loading fraction is:

    loading = |I_branch| / I_ampacity

where I_ampacity is the conductor's continuous current rating in the same units. A fraction > 1.0 constitutes a violation. Sustained operation above the ampacity causes conductor heating beyond the design temperature, accelerating insulation degradation and shortening conductor life, and can trigger protective relay operations (overcurrent or differential elements), causing outages. Time-varying PV and load mean that peak line currents may occur at time steps with high PV and low load (reverse power flow) as well as high-load mornings — every time step must be screened to avoid missing transient thermal exceedances.

---

## 4. Hosting Capacity Decision

The analysis screened 23 candidate PV scales from 0.6 to 5.0 × baseline. The largest scale at which all 96 time-steps satisfied the voltage band [0.95, 1.05] pu and all line loadings remained ≤ 1.0 was selected as the **hosting capacity: 3.2×**.

**Binding constraint: voltage_high.** This identifies which physical limit was hit first as the PV scale was increased beyond the feasible range. The hosting capacity study gives planners the quantitative threshold at which new PV interconnection requests require mitigation (voltage regulation, reactive support, or line upgrades).

**Critical bus: bus_08** — the bus with the highest modelled voltage magnitude across all time steps at the hosting-capacity scale. This is the primary voltage-planning focus for any future capacity increase: voltage-regulation equipment or reactive-power support should be sited to suppress the rise at this location.

**Critical line: line_01** — the line with the highest loading fraction. This is the thermal-planning focus: conductor replacement, reconfiguration, or curtailment agreements should target this section first.

---

## 5. Time-Varying Screening

Load demand and PV output both vary over the day and season. A static (peak-load or peak-PV) analysis would miss violations at intermediate operating points. The pipeline evaluates every one of the 96 time steps for each candidate scale, ensuring that any exceedance — whether at high-PV midday or high-load evening — is captured. A single infeasible (bus, time-step) or (line, time-step) pair is sufficient to disqualify that scale.

---

## 6. Robust Stress-Scenario Analysis

Three stress scenarios perturb load, PV output, slack voltage, and conductor ampacity simultaneously to bound operating uncertainty:

| Scenario | Load mult | PV mult | ΔV_slack | Amp mult |
|---|---|---|---|---|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 pu | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 pu | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 pu | 0.74 |

The **robust hosting capacity (2.2×)** is the largest scale that remains simultaneously feasible across all three scenarios. It is the conservative planning recommendation that accounts for foreseeable worst-case operating conditions. The **binding stress scenario (cool_clear_high_voltage)** is the first scenario to render the next-larger candidate infeasible, indicating the physical or operational condition that limits further PV integration.

---

## 7. Voltage Sensitivity

At the peak-voltage time step (t = 44) for the hosting-capacity scale, central finite differences (±0.001 kW net injection perturbation) quantify how strongly each bus voltage responds to local active-power injection. Higher sensitivity buses are the most effective locations for reactive-compensation or storage control aimed at voltage management. The **maximum-sensitivity bus is bus_10**, indicating that a small additional PV or load change there has the largest per-kW voltage impact.

---

## 8. Calibration-Aware Model Validation

Four field meters (bus_04, bus_07, bus_08, bus_10) provided 96 held-out voltage measurements. Each raw reading was corrected using meter-specific gain and offset parameters from `meter_calibration.csv`:

    corrected_voltage_pu = (raw_voltage_pu − offset) / gain

The modelled voltages at the validation PV scale (1.0×) were compared to corrected measurements, yielding:

    RMSE = 0.009760 pu

This figure represents post-decision validation evidence — evidence that the power-flow model reproduces field conditions with reasonable fidelity. It is not a certification of the interconnection limit; the hosting capacity was determined entirely from the model without using measured voltages in the feasibility check.

---

## 9. Voltage Profile Evidence

`voltage_profile.csv` provides the full spatial (per-bus) and temporal (per-time-step) voltage record at every candidate scale. It enables:
- Identification of time steps where voltages approach the limit band.
- Visualization of the voltage gradient from substation to endpoint buses.
- Verification that the selected hosting-capacity scale has comfortable margin at every bus and every time step.

---

## 10. Limitations

- The single-phase balanced equivalent ignores phase imbalance and neutral/ground effects present on real multi-phase distribution feeders.
- Load and PV data cover only 96 time steps; a full annual dataset would improve confidence in worst-case identification.
- Tap-changer and voltage-regulator dynamics are not modelled; their discrete step behaviour may shift the effective hosting limit.
- The model uses fixed impedances; temperature-dependent conductor resistance is not included (partially addressed by the `hot_peak_thermal_derate` scenario).
- Validation on four buses and 96 observations is insufficient to certify model accuracy across the full network; additional field measurements at the critical bus and line would strengthen confidence.
