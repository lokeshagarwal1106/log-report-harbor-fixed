# Distributed-PV Hosting Capacity Report

## Data cleaning

The pipeline rebuilt a complete load time series for every non-slack bus by linearly interpolating only interior gaps up to the protocol limit and clipping negative load values to zero. PV availability was interpolated the same way and any unresolved leading or trailing gaps were set to zero available generation. The script terminates with a nonzero exit status if any required cleaned load or PV value remains non-finite after these rules, or if the feeder input fails topology or network-value validation.

## Power-flow and hosting decision

The feeder is modeled as a balanced radial single-phase equivalent. For each candidate PV scale and each time step, the script solves an AC backward-forward sweep with the substation fixed at the protocol slack voltage and iterates until the maximum change in bus-voltage magnitude is within tolerance. A candidate is feasible only when every non-slack bus stays within the voltage band and every line loading fraction stays within the thermal limit for all modeled time steps.

The nominal hosting-capacity selection is 3.2 per unit of the protocol PV scale grid. The binding nominal constraint is `voltage_high`. The nominal limit is driven by voltage rise, so feeder hosting would most directly improve with voltage-control or impedance-mitigation measures near the critical high-voltage area.

The file `voltage_profile.csv` provides the bus-by-bus modeled voltage evidence behind that decision for every time step and every candidate scale, so the full voltage-feasibility margin can be inspected directly rather than only through aggregate extrema.

## Stress scenarios

The robust hosting-capacity scale, defined as the largest candidate that remains feasible in every protocol stress scenario, is 2.2. The scenario that first blocks the next larger robust candidate is `cool_clear_high_voltage`.

## Validation

At the protocol validation PV scale, modeled voltages were compared against the held-out measurements in `validation_voltage.csv`. The resulting RMSE is 0.00938020396330529 pu. The row-level residuals are reported in `validation_residuals.csv`.

## Limitations

This study uses a balanced single-phase equivalent, static time-step power flow, and the provided measurement-derived net-load and PV-availability traces. It does not represent phase imbalance, regulator or capacitor controller dynamics beyond the fixed slack-voltage scenario adjustments, or uncertainty outside the discrete candidate grid and stress scenarios supplied in the protocol.
