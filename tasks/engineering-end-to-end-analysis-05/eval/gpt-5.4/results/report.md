# Hosting Capacity Report

The pipeline validates the radial feeder inputs, cleans the semi-raw load and PV measurements using the protocol rules, and solves a backward-forward sweep power flow at every candidate PV scale and every time step.

Load cleaning linearly interpolates interior gaps up to two consecutive steps within each bus, clips negative load values to zero, and aborts if any required cleaned load remains non-finite. PV cleaning applies the same short-gap interpolation and then zero-fills only unresolved edge gaps before the engineering calculation.

Under nominal protocol conditions, the selected hosting-capacity scale is `3.2`. At that scale the modeled voltage range is `0.982647` to `1.048449` pu and the maximum line loading fraction is `0.749199`. The next grid point is limited by `voltage_high`.

The robust hosting-capacity scale across all `3` stress scenarios is `2.2`. The binding stress scenario is `cool_clear_high_voltage`. The robust candidate remains feasible in every stress scenario at that scale.

Validation at PV scale `1.0` produces an RMSE of `0.009380` pu against the held-out field-meter voltages. `validation_residuals.csv` lists the modeled, measured, and residual values row by row.

`voltage_profile.csv` provides bus-level voltage-feasibility evidence for the nominal scan by recording every modeled non-slack bus voltage for every time step and candidate PV scale. That file can be filtered directly to inspect when and where voltage margins tighten near the selected hosting limit.

The peak-voltage sensitivity study at the selected hosting scale identifies `bus_10` as the bus with the largest absolute local dV/dP response. This is a local linearized indicator around the peak-voltage operating point, not a replacement for the full nonlinear time-series scan.

Limitations: the model is a balanced single-phase equivalent, PV is treated as real-power injection only, regulator and capacitor controls are not modeled, and feasibility is evaluated only on the candidate-scale grid supplied in the protocol rather than on a continuous PV range.
