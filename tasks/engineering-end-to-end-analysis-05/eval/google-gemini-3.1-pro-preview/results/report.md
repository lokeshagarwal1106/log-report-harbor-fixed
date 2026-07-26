# PV Hosting Capacity Engineering Report

## Data Cleaning
Loads were interpolated up to 2 steps and negative values were clipped to zero. PV measurements were similarly interpolated and unresolved edges were filled with zero.

## Power-flow Method
A Backward-Forward Sweep (BFS) algorithm was used, modeling a balanced, single-phase equivalent of the 12.47 kV network. Tolerance was set to 1e-10, with max 100 iterations.

## Nominal Hosting Decision
The selected nominal hosting capacity scale is 3.2. The binding constraint for the next larger scale was found to be `voltage_high`.
This implies that further expansion requires voltage-rise mitigation.

## Robust Stress-Scenario Decision
Under stress scenarios, the robust hosting capacity scale is 2.2. The limiting scenario (if any) was `cool_clear_high_voltage`.

## Model Validation
Validation voltages were corrected using calibration parameters. The root mean square error (RMSE) against modeled voltages at PV scale 1.0 is 0.00976 pu.

## Voltage Profile Evidence
The `voltage_profile.csv` output provides complete evidence by recording bus-level voltages across time and scales, confirming compliance with the `0.95` to `1.05` pu bounds.
