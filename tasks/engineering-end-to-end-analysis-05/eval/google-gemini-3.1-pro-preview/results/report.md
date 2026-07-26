# Engineering Report

## Data Cleaning
Missing load measurements were interpolated (limit=2), and negative values clipped. Missing PV values were linearly interpolated, then edge gaps filled with 0. Finiteness and duplication checks passed.

## Power-Flow Method
A backward-forward sweep (BFS) algorithm was used. Base Z = 31.100 ohms. Base I = 231.50 A.

## Nominal Hosting Decision
Hosting capacity: 3.2
Binding constraint: voltage_high
Implication: Depending on the constraint, grid upgrades (e.g. thermal capacity for 'thermal', voltage regulation for 'voltage_high') may be needed to integrate larger PV capacities.

## Robust Stress-Scenario Decision
Robust hosting capacity: 2.2
Binding scenario: cool_clear_high_voltage

## Validation
Validation RMSE is 0.009380 pu at PV scale 1.0.

## Feasibility Evidence
The voltage_profile.csv file provides bus-level voltage values for all non-slack buses at every candidate PV scale and time step.

## Limitations
The analysis assumes balanced single-phase equivalents and does not model unbalanced 3-phase dynamics or secondary low-voltage networks.
