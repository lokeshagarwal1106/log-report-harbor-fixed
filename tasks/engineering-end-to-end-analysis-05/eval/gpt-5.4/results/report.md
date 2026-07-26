# Distributed-PV Hosting Capacity Report

## Data cleaning

The pipeline applied the protocol cleaning rules exactly: short interior gaps up to the interpolation limit were linearly interpolated within each bus series, unresolved PV edge gaps were set to zero available generation, and negative load values were clipped to zero. The cleaned load time series are documented in `cleaned_load.csv`. The workflow is fail-fast: if required cleaned load or PV measurements remain non-finite after these steps, it exits nonzero without committing interpreted outputs.

## Power-flow and nominal hosting result

A radial backward-forward sweep AC power flow was solved at every time step for every candidate PV scale on the balanced single-phase feeder equivalent, using the 12.47 kV line-to-line base and the protocol three-phase apparent-power base for per-unit impedance and current conversion. The selected nominal hosting-capacity scale is **3.2**, with critical voltage at bus **bus_08** and critical loading on line **line_01**. The binding constraint is **voltage_high**. The limiting next-higher candidate is driven by voltage-rise violations, so practical mitigation would focus on voltage control, inverter Volt/VAR or Volt/Watt behavior, or feeder voltage-regulation changes before additional PV is added.

`hosting_summary.csv` reports the per-scale extrema, violation counts, critical elements, and feasibility flags. `voltage_profile.csv` provides the bus-level evidence behind that decision by recording every modeled non-slack bus voltage for every time step and candidate scale.

## Stress scenarios and robust decision

Each stress scenario scaled load, PV availability, slack voltage, and effective ampacity per the protocol before rerunning the same feasibility screen across the full candidate grid. The robust hosting-capacity scale, defined as the largest candidate feasible in every stress scenario, is **2.2**. The stress scenario that first binds the next-higher robust candidate is **cool_clear_high_voltage**. Scenario-by-scenario feasibility results are in `stress_summary.csv`.

## Validation and sensitivity

Validation voltages were corrected meter-by-meter using `(voltage_pu - voltage_offset_pu) / voltage_gain` before comparing them with modeled voltages at the protocol validation PV scale. The resulting RMSE is **0.00976030393499983 pu**. Calibration summary statistics are in `validation_calibration.csv`, and row-level modeled-versus-measured residuals are in `validation_residuals.csv`.

Voltage sensitivity at the hosting-capacity scale was computed at the peak-voltage time step using a central finite difference on active-power injection. The highest absolute local sensitivity occurs at bus **bus_10**; the full per-bus sensitivities are listed in `sensitivity.csv`.

## Limitations

The study uses a balanced single-phase feeder equivalent, fixed load power at each time step, and active-power-only PV injection. It screens only the candidate scales in the protocol grid, so a feasible value between grid points is not searched. Validation is post-decision only by design and does not influence the hosting-capacity selection.
