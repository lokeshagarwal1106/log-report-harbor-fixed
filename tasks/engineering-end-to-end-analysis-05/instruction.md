# Engineering end-to-end analysis task

## Objective

Determine the distributed-PV hosting capacity for a radial medium-voltage distribution feeder from semi-raw measurements.

## Environment

All inputs are under `/home/agent/data/`. The feeder is a radial, balanced, single-phase equivalent of a 12.47 kV line-to-line distribution circuit. Complete the task offline.

## Analysis requirements

### 1. Data cleaning

Apply the cleaning rules from `analysis_protocol.json`:

- Interpolate short interior gaps (up to `cleaning.interpolate_limit_steps` consecutive missing values per bus) using linear interpolation within each bus series (`limit_area="inside"`).
- Fill unresolved PV edge gaps (leading/trailing NaN values with no valid neighbor on that side) with zero available generation.
- Clip negative load values to zero.
- If any required cleaned measurement remains non-finite after applying these rules, the pipeline must terminate with a nonzero exit status without creating any interpreted output files.

### 2. Power-flow solution

Solve the radial AC power flow using a backward-forward sweep for each candidate PV scale and every time step. Use the 12.47 kV line-to-line voltage base and treat protocol `base_mva` as a three-phase apparent-power base: `Z_base = V_LL^2 / S_3ph` and `I_base = S_3ph / (sqrt(3) * V_LL)`, with consistent SI units for the current-base calculation. The substation bus is the voltage reference at the protocol `slack_voltage_pu`. Iterate the backward-forward sweep until the maximum voltage-magnitude change between iterations is within the protocol `power_flow_tolerance`. A candidate PV scale is feasible only if every modeled non-slack bus voltage is within `[voltage_min_pu, voltage_max_pu]` and every line loading fraction is at most `thermal_limit_fraction` for every time step.

### 3. Hosting-capacity selection

Select the largest feasible candidate PV scale from the protocol `candidate_pv_scales` grid. If no candidate is feasible, select the candidate with the fewest total violations (voltage + thermal), breaking ties by the smallest scale, and set `binding_constraint` to `infeasible_at_minimum_scale`.

When the selected scale has a next larger candidate that fails, identify the binding constraint from that first failing candidate:

- `binding_constraint` must be exactly one of: `voltage_high`, `thermal`, `voltage_and_thermal`, `none_within_grid`, or `infeasible_at_minimum_scale`.
  - `voltage_high`: the next candidate has voltage violations but no thermal violations.
  - `thermal`: the next candidate has thermal violations but no voltage violations.
  - `voltage_and_thermal`: the next candidate has both voltage and thermal violations.
  - `none_within_grid`: the selected scale is the largest in the grid (no next candidate exists).

Count `voltage_violation_count` as the total number of individual (bus, time_step) pairs where the modeled non-slack bus voltage magnitude is strictly outside the inclusive protocol voltage range `[voltage_min_pu, voltage_max_pu]`. Count `thermal_violation_count` as the total number of individual (line, time_step) pairs where the loading fraction strictly exceeds `thermal_limit_fraction`.

The `critical_bus_id` in each hosting_summary row is the bus with the highest modeled voltage at that candidate scale (across all time steps). The `critical_line_id` in each row is the line with the highest loading fraction at that candidate scale (across all time steps).

For every nominal and stress candidate, also derive loss and reverse-flow evidence from the converged complex branch currents. For each line and time step, compute resistive loss as `|I_pu|^2 * R_pu * base_mva * 1000` kW and sending-end real power as `Re(V_from_pu * conj(I_pu)) * base_mva * 1000` kW, with branch current oriented from `from_bus` to `to_bus`. Sum line losses over all time steps after multiplying by protocol `time_step_hours` to obtain `total_loss_kwh`. Set `max_reverse_power_kw` to the largest `max(0, -sending_end_real_power_kw)` over all lines and time steps. The `minimum_loss_scale` is the nominal candidate with the smallest `total_loss_kwh`, breaking ties by the smaller scale. The `reverse_power_onset_scale` is the smallest nominal candidate whose `max_reverse_power_kw` exceeds `1e-9` kW.

### 4. Stress scenarios

For each stress scenario in `analysis_protocol.json`, multiply cleaned load `p_kw` and `q_kvar` by `load_multiplier`, multiply available PV by `pv_multiplier`, add `slack_voltage_delta_pu` to the slack voltage, and multiply every line ampacity by `ampacity_multiplier` for loading-fraction computation. Determine feasibility for every candidate PV scale under each scenario. Use the same per-row `critical_bus_id` and `critical_line_id` convention as `hosting_summary.csv`.

The robust hosting capacity is the largest candidate PV scale that remains feasible in every stress scenario. If no candidate is feasible in every scenario, set `robust_hosting_capacity_scale` to the minimum candidate scale.

`binding_scenario_id` is the scenario ID of the first stress scenario that makes the next larger robust candidate infeasible, ordered by increasing PV scale then lexicographic scenario ID. If no such scenario exists (all scenarios feasible at all scales, or robust scale is the grid maximum), set `binding_scenario_id` to exactly `none_within_grid`.

### 5. Sensitivity analysis

At the hosting-capacity scale's peak-voltage time step (the time step producing the maximum bus voltage across all non-slack buses at the hosting scale), compute per-bus voltage sensitivity to active power injection using a central finite difference with perturbation size `sensitivity_delta_kw` (read from `analysis_protocol.json`, default 0.001 kW if absent). For each non-slack bus, perturb its net real power injection and compute the resulting voltage change at that same bus. Report one row per non-slack bus (exclude `substation`). The `max_sensitivity_bus_id` is the bus with the largest absolute `dv_dp_pu_per_kw`.

### 6. Model validation

Correct each held-out `validation_voltage.csv` measurement with the matching row in `meter_calibration.csv` as `corrected_voltage_pu = (voltage_pu - voltage_offset_pu) / voltage_gain`. Compare modeled voltages at the protocol `validation_pv_scale` against these corrected measurements. Compute `residual_pu = modeled_voltage_pu - corrected_voltage_pu` for each validation row and report RMSE over all validation rows. Calibration is part of post-decision validation only; neither raw nor corrected validation voltages may influence candidate feasibility or hosting selection.

### 7. Input validation

The pipeline must exit nonzero and produce no interpreted output files if any of these conditions are detected:

- Duplicate `bus_id` or `line_id` values.
- Non-radial topology (cycle) or disconnected network (bus unreachable from substation).
- Non-finite required network values (line impedance, length, or ampacity is NaN or infinite).

## Deliverables

Write exactly these artifacts under `/home/agent/results/`:

- `code/pipeline.py`: rerunnable script accepting `--data-dir` and `--output-dir` arguments that regenerates all outputs from inputs.
- `cleaned_load.csv`: columns `time_index,bus_id,p_kw,q_kvar,quality_flag`. One row for every input load bus and time index after cleaning.
- `hosting_summary.csv`: columns `pv_scale,max_voltage_pu,min_voltage_pu,max_line_loading_fraction,total_loss_kwh,max_reverse_power_kw,voltage_violation_count,thermal_violation_count,critical_bus_id,critical_line_id,feasible`. Exactly one row for every candidate PV scale in the protocol grid.
- `stress_summary.csv`: columns `scenario_id,pv_scale,max_voltage_pu,min_voltage_pu,max_line_loading_fraction,total_loss_kwh,max_reverse_power_kw,voltage_violation_count,thermal_violation_count,critical_bus_id,critical_line_id,feasible`. One row for every combination of protocol stress scenario and candidate PV scale.
- `voltage_profile.csv`: columns `time_index,pv_scale,bus_id,voltage_pu`. One row for every candidate PV scale, every time step, and every non-slack bus.
- `validation_calibration.csv`: columns `bus_id,voltage_gain,voltage_offset_pu,raw_mean_voltage_pu,corrected_mean_voltage_pu,mean_correction_pu`. Exactly one row for every validation meter. For each meter, compute `raw_mean_voltage_pu` as the arithmetic mean of its raw validation rows, compute `corrected_mean_voltage_pu` as the arithmetic mean after applying `(voltage_pu - voltage_offset_pu) / voltage_gain` to every row, and set `mean_correction_pu = corrected_mean_voltage_pu - raw_mean_voltage_pu`.
- `validation_residuals.csv`: columns `time_index,bus_id,raw_measured_voltage_pu,corrected_measured_voltage_pu,modeled_voltage_pu,residual_pu`. One row for every held-out validation measurement row.
- `sensitivity.csv`: columns `bus_id,dv_dp_pu_per_kw`. Exactly one row for every non-slack bus (exclude substation), sorted by `bus_id`.
- `answer.json`: strict JSON object containing exactly these ten keys and no others:
  - `hosting_capacity_scale`: numeric selected PV scale.
  - `robust_hosting_capacity_scale`: numeric robust PV scale.
  - `binding_constraint`: one of `voltage_high`, `thermal`, `voltage_and_thermal`, `none_within_grid`, or `infeasible_at_minimum_scale`.
  - `binding_scenario_id`: a protocol scenario ID string, or exactly `none_within_grid` if no scenario limits the next robust candidate.
  - `critical_bus_id`: string bus ID with highest voltage at selected scale.
  - `critical_line_id`: string line ID with highest loading at selected scale.
  - `validation_rmse_pu`: numeric RMSE in per unit.
  - `max_sensitivity_bus_id`: string bus ID with largest absolute sensitivity.
  - `minimum_loss_scale`: numeric nominal candidate PV scale with minimum total resistive loss energy.
  - `reverse_power_onset_scale`: numeric smallest nominal candidate PV scale with reverse real-power flow.
- `report.md`: engineering report explaining data cleaning; the power-flow method; how radial branch impedance and electrical distance affect downstream voltage deviations; line loading relative to ampacity and the overheating/protection significance of exceeding the thermal limit; why time-varying load and PV require screening every analyzed time step; the nominal hosting decision and planning implication of its binding constraint; loss-minimizing and reverse-power-onset decisions and their planning meaning; why the critical bus and critical line are the voltage and thermal planning-focus locations; the robust stress-scenario decision; the calibration-aware validation result as post-decision screening evidence rather than certification of an interconnection limit; how `voltage_profile.csv` provides modeled bus-level voltage-feasibility evidence; and limitations.

## Sorting and formatting

Sort `hosting_summary.csv` by increasing `pv_scale`. Sort `stress_summary.csv` by `scenario_id` then `pv_scale`. Sort `validation_calibration.csv` by `bus_id`. Sort `voltage_profile.csv` by `time_index`, `pv_scale`, `bus_id`. Sort `validation_residuals.csv` by `time_index`, `bus_id`. Sort `sensitivity.csv` by `bus_id`. Use lowercase `true`/`false` in feasible columns. Retain at least twelve significant digits. Programmatic evaluation compares categorical fields with exact string matching, scales with protocol-candidate matching, and numeric tables at `rtol=5e-8`, `atol=5e-10`.

The workflow must complete on one CPU with 2 GB RAM in 180 seconds.
