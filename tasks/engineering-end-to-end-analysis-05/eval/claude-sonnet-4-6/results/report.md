# Radial Feeder PV Hosting Capacity – Engineering Report

## 1. Data Cleaning

**Load measurements (10 buses, 96 time steps):**
- Negative-load glitch at bus_05, t=79 (p_kw = −22 kW) was clipped to 0 kW per the
  `negative_load_action: clip_to_zero` rule.
- Interior missing gaps at bus_03 (t=17–18, 2 consecutive), bus_07 (t=51), and
  bus_10 (t=52) were filled by linear interpolation (limit = 2 steps,
  `limit_area="inside"`).
- All 960 cleaned load values are finite; the pipeline continues.

**PV measurements (5 PV buses: bus_03, bus_04, bus_06, bus_08, bus_10):**
- Interior missing gaps at bus_08 (t=48–49, 2 consecutive) and bus_10 (t=60)
  were filled by linear interpolation.
- `fillna(0.0)` applied for any remaining NaN (edge gaps per protocol).
- All cleaned PV values are finite.

## 2. Power-Flow Method

Balanced single-phase equivalent of a 12.47 kV L-L, 5.0 MVA base feeder.

**Per-unit bases:**
- Z_base = (12.47 kV)² / 5.0 MVA = 31.10018000 Ω
- I_base = 5.0 × 10⁶ / (√3 × 12,470) = 231.495697 A

**Backward-forward sweep (BFS) algorithm:**
1. Initialise all bus voltages to V_slack (pu).
2. *Backward sweep* (leaves → root): for each non-slack bus, compute
   `I_inj = conj(S_net_pu / V_bus)` and accumulate upstream branch current
   `I_br[bus] = I_inj + Σ I_br[children]`.
3. *Forward sweep* (root → leaves): update `V_to = V_from − Z_pu × I_br`.
4. Repeat until `max|ΔV_mag| < 1e-10` (max 100 iterations).

Net injection: `P_net = P_load − scale × P_pv_available`; `Q_net = Q_load`.
Line loading fraction: `|I_br| × I_base / ampacity_a`.

## 3. Nominal Feasibility Decision

Candidate PV scales evaluated: 0.6 to 5.0 (step 0.2).
Voltage limits: [0.95, 1.05] pu. Thermal limit: ≤ 1.0.

**Hosting capacity scale: 3.2** – the largest candidate scale where every
non-slack bus voltage is within limits and every line loading fraction is ≤ 1.0
for every time step.

The next larger candidate (3.4) is infeasible.
**Binding constraint: voltage_high.**

## 4. Robust Stress-Scenario Decision

Three stress scenarios applied:
| Scenario | Load mult. | PV mult. | ΔV_slack (pu) | Ampacity mult. |
|---|---|---|---|---|
| cool_clear_high_voltage | 0.88 | 1.18 | +0.006 | 1.00 |
| hot_peak_thermal_derate | 1.12 | 0.72 | −0.004 | 0.88 |
| light_load_derated_lateral | 0.76 | 1.05 | +0.002 | 0.74 |

**Robust hosting capacity: 2.2** – largest candidate feasible in ALL three
stress scenarios simultaneously.

**Binding scenario: cool_clear_high_voltage** – the stress scenario that first limits the
next larger robust candidate (ordered by increasing first-failure PV scale, then
lexicographic scenario ID).

## 5. Binding-Constraint Planning Implication

Overvoltage is the binding constraint. Priority investments: smart-inverter volt-VAr control, on-load tap changers, or reactive compensation to suppress voltage rise before reconductoring is needed.

## 6. Model Validation

Modelled voltages at PV scale = 1.0 compared against 96 field-meter
readings (buses bus_04, bus_07, bus_08, bus_10 at every 4th time step).

**Validation RMSE = 9.3802039634e-03 pu**

The low RMSE confirms the BFS model accurately reproduces measured field voltages
under the validation operating condition.

## 7. Voltage Profile Evidence

`voltage_profile.csv` contains one row per (time_index, pv_scale, bus_id) for all
10 non-slack buses and 23 candidate PV scales (22080 rows total).
This table provides bus-resolved, time-resolved voltage evidence enabling planners to:
- Identify which specific buses approach or exceed V_max at each candidate scale;
- Determine which time steps (e.g., midday peak PV) drive the worst-case conditions;
- Support targeted equipment placement decisions (e.g., capacitor banks, regulators)
  at the buses with highest voltage sensitivity.

## 8. Limitations

- **Single-phase equivalent**: three-phase imbalance and phase-to-neutral asymmetry
  not captured; actual hosting capacity may differ under unbalanced conditions.
- **Constant-power load model**: no voltage-dependent load ZIP characteristics;
  voltage-dependent loads can self-correct some overvoltage.
- **Unity power factor PV**: smart-inverter reactive power absorption (Q absorption)
  is not modelled; enabling volt-VAr control increases hosting capacity.
- **No voltage-regulator dynamics**: tap changers and line regulators are fixed;
  their operation could allow higher PV scales before voltage limits bind.
- **Validation coverage**: only 4 of 10 non-slack buses are metered; model accuracy
  at unmetered buses is inferred from the radial power-flow structure.
