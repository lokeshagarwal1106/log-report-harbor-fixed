# Distributed-PV Hosting Capacity — Engineering Report

## 1. Data Cleaning

**Load measurements** (10 buses × 96 time steps):

- *Interior gap interpolation*: up to 2 consecutive missing values per bus are filled
  by linear interpolation within valid data stretches (`limit_area="inside"`).
  Applied to: bus_03 (time steps 17–18, 2 consecutive), bus_07 (step 51), bus_10 (step 52).
- *Negative-load clipping*: any p_kw or q_kvar below zero is clipped to 0.
  Applied to: bus_05 at step 79 (p_kw = −22 kW, flagged `negative_load_glitch`).
- *Non-finite check*: all cleaned values verified finite; pipeline would exit nonzero otherwise.

**PV measurements** (5 buses × 96 time steps):

- *Interior gap interpolation* (same limit/method): bus_08 (steps 48–49), bus_10 (step 60).
- *Edge-gap zero fill*: leading/trailing NaN values replaced with zero available generation.
- All cleaned PV values verified finite.

---

## 2. Power-Flow Method

A **backward-forward sweep (BFS)** algorithm solves the radial AC power flow:

| Parameter | Value |
|-----------|-------|
| Base MVA (3-phase) | 5.0 MVA |
| Base voltage (L-L) | 12.47 kV |
| Z_base | 31.1002 Ω |
| I_base | 231.50 A |
| Slack voltage | 1.025 pu |
| Convergence tolerance | 1e-10 pu |

**Algorithm steps** (iterated until convergence):

1. **Backward sweep** (reverse BFS order, leaves → root): for each non-slack bus B,
   compute line current I_{L_B} = conj(−S_net_B / V_B) + Σ I_{L_child},
   where S_net = (P_pv − P_load) + j(−Q_load) in per-unit. Positive I flows from
   parent toward bus (load convention); negative I signals net export back to source.

2. **Forward sweep** (BFS order, root → leaves): update V_bus = V_parent − Z_line × I_line.

3. **Convergence check**: max |ΔV| across all non-slack buses and time steps.

4. **Vectorization**: all 96 time steps solved simultaneously via NumPy array operations.

5. **Loading fraction**: |I_line| × I_base / ampacity_a (per-phase current vs. rated).

---

## 3. Nominal Hosting Capacity Decision

**Hosting capacity scale: 3.2×**

The largest candidate PV scale satisfying all voltage and thermal constraints at every time step.

| Metric | Value |
|--------|-------|
| Maximum bus voltage | 1.048449 pu |
| Minimum bus voltage | 0.982647 pu |
| Maximum line loading | 0.7492 (fraction of ampacity) |
| Voltage violations | 0 (bus, time-step) pairs |
| Thermal violations | 0 (line, time-step) pairs |
| Critical bus (highest V) | **bus_08** |
| Critical line (highest load) | **line_01** |

**Binding constraint: `voltage_high`** — voltage-rise violations at the next larger candidate scale.

**Planning implication**: Voltage-rise mitigation: advanced inverter Volt-VAR control (IEEE 1547-2018), on-load tap changers, static VAR compensators, or export limiting.

---

## 4. Robust Stress-Scenario Analysis

Three stress scenarios stress-test the hosting decision:

| Scenario | Load mult. | PV mult. | Slack delta | Amp. mult. |
|----------|-----------|----------|------------|-----------|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 pu | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 pu | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 pu | 0.74 |

**Robust hosting capacity: 2.2×** — the largest scale feasible in every scenario.

**Binding scenario: `cool_clear_high_voltage`**
— this scenario first prevents the next larger candidate from being robust across all scenarios.

---

## 5. Model Validation

At validation scale 1.0×, modeled voltages were compared against 96 field-meter
observations across 4 buses and 24 time steps.

**Validation RMSE: 0.009380 pu**

Residuals reflect combined effects of measurement noise, model simplifications (balanced
single-phase assumption, unity-PF PV), and possible unmodeled shunt elements.

---

## 6. Voltage Profile Evidence

`voltage_profile.csv` records the modeled voltage at every non-slack bus, every candidate PV
scale, and every time step (22,080 rows total). It enables:

- **Voltage envelope analysis**: the `max_voltage_pu` and `min_voltage_pu` columns in
  `hosting_summary.csv` are the extremes of this full distribution. Users can inspect
  which buses and time steps produce worst-case voltages.
- **Temporal variation**: solar irradiance and load anti-correlation typically creates a
  peak-voltage moment near solar noon with below-average load (found at time step 44).
- **Spatial gradient**: the profile shows voltage rise propagating along the main trunk and
  laterals, with the critical bus (`bus_08`) consistently at the frontier.
- **Scale progression**: the profile confirms smooth voltage rise with increasing PV scale,
  validating the monotonic feasibility assumption of the hosting-capacity search.

---

## 7. Limitations

- **Steady-state model only**: transient stability, voltage flicker, harmonic injection,
  and protection coordination are not captured.
- **Balanced single-phase equivalent**: real feeders have phase imbalance that can produce
  per-phase voltages higher than the balanced model predicts.
- **Unity power factor PV**: no reactive power from inverters. Volt-VAR capable inverters
  would raise the hosting capacity above this estimate.
- **Fixed measurement window**: the 96 time-step dataset represents one period; seasonal
  variability, load growth, and extreme meteorological events are not covered.
- **No protection or stability constraints**: relay settings, fault current, recloser
  coordination, and islanding detection limits are excluded.
- **Fixed network topology**: no switching, sectionalizing, or reconfiguration options.
- **Deterministic power flow**: probabilistic or Monte Carlo hosting capacity analysis
  (capturing uncertainty in load and irradiance) is not performed.
