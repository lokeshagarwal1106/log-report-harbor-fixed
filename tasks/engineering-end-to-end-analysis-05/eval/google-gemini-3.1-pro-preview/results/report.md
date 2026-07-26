# Engineering Report

## Data Cleaning
Loads and PV were interpolated up to 2 steps. Negative loads were clipped. Edges of PV were zeroed.

## Power Flow Method
Backward-forward sweep was implemented using the given protocol tolerance.

## Nominal Feasibility
Hosting capacity is 3.2.

## Robust Stress-Scenario Decision
Robust hosting capacity is 2.2.

## Binding Constraint
The binding constraint is voltage_high.

## Validation Result
Validation RMSE is 0.00938020396330529.

## Voltage Profile
The voltage_profile.csv provides modeled bus-level voltage-feasibility evidence.

## Limitations
Single phase approximation. Simplistic load models.
