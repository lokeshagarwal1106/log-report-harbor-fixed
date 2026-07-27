# Engineering end-to-end analysis 05

## Source record

- Domain: Engineering
- Subdomain: Electrical
- Task type: End-to-end Analysis
- Source URL: https://github.com/e2nIEE/pandapower
- Source role: provenance and engineering context for power-system analysis workflows. The graded task uses a mounted, synthetic but physically structured radial feeder fixture, so no live repository access is required.
- License note: pandapower is an open-source electrical power-system analysis project. The shipped task data are newly generated for this benchmark.

## Scientific framing

The task asks the agent to estimate distributed-PV hosting capacity for a radial electrical distribution feeder. This is an engineering analysis problem because the product is a defensible operating conclusion, not only code execution. The agent must clean semi-raw data, run a feeder model over a time series, validate against held-out voltage measurements, and explain limitations.

## Pipeline overview

1. Load the radial bus and line tables and verify that the feeder is connected and radial.
2. Clean semi-raw load and PV measurements by interpolating short gaps and clipping the known negative load glitch.
3. Convert line impedance data from ohms to per unit on the supplied base MVA and 12.47 kV line-to-line base.
4. Run radial complex power flow over every time step and candidate PV scale.
5. Summarize voltage and thermal constraints for each candidate scale.
6. Select the largest feasible PV scale and identify the first binding condition at the next failing candidate.
7. Derive resistive-loss energy and reverse-power-flow evidence from the converged complex branch currents, then identify the loss-minimizing and reverse-flow-onset candidates.
8. Apply the supplied gain/offset calibration to each held-out meter, preserve raw and corrected evidence, and compute voltage RMSE without feeding validation data back into hosting selection.

## Validation plan

Validation is load-bearing because it can change confidence in the hosting-capacity conclusion. Meter-specific gain and offset values create a second transformation that must be applied before residual analysis. The raw readings, calibration parameters, and corrected readings are auditable, while all validation data remain isolated from PV-scale selection.

## Golden result

The reference solution selects PV scale 3.2. The first larger candidate fails by high voltage. The selected scale's critical voltage bus is bus_08 and its maximum-loading line is line_01. The nominal loss-minimizing scale is 1.8, reverse flow first appears at scale 0.6, and the calibration-corrected validation RMSE is approximately 0.009760304 per unit.

## Data Provenance

### Fixture origin

This synthetic test fixture was constructed for the SCI-12 Engineering end-to-end analysis benchmark. It models a radial 12.47 kV distribution feeder with 10 load buses and 10 line segments, designed to exercise hosting-capacity analysis under realistic but controlled conditions.

### Data-generating mechanism

- **Network topology:** A manually designed radial feeder with trunk, lateral_a, lateral_b, and lateral_c sections. Line impedances and lengths were chosen to produce meaningful voltage drops (1-5%) and thermal loading (60-90% at base case).
- **Load measurements:** Synthetic time-series load profiles generated with realistic daily patterns, injected quality-flag markers, and controlled missing-data gaps (1-2 step interior gaps for interpolation testing, negative glitches for clipping testing).
- **PV measurements:** Synthetic available-generation profiles with bell-curve daily shape, controlled missing values at series edges (for zero-fill testing) and short interior gaps.
- **Validation voltage and calibration:** Held-out field-meter readings were computed from the reference solver at validation_pv_scale=1.0 with added measurement noise (~1% standard deviation). Small deterministic gain and offset terms were assigned per meter so the validation stage must distinguish raw readings from calibration-corrected measurements.

### Stress scenario design

- **cool_clear_high_voltage:** Low load (0.88x), high PV (1.18x), elevated slack (+0.006 pu) — stresses voltage-rise limit. Becomes infeasible at scale 2.4 due to voltage violations.
- **hot_peak_thermal_derate:** High load (1.12x), reduced PV (0.72x), lower slack (-0.004 pu), reduced ampacity (0.88x) — designed to stress thermal limits but tuned so all scales remain feasible (ampacity_multiplier was increased from 0.82 to 0.88 to ensure feasibility).
- **light_load_derated_lateral:** Low load (0.76x), moderate PV (1.05x), slightly elevated slack (+0.002 pu), significantly reduced ampacity (0.74x) — stresses lateral thermal capacity. Becomes infeasible at scale 2.8.

### Knife-edge construction

The candidate PV scale grid (0.6 to 5.0 in steps of 0.2) and the stress scenario parameters were calibrated so that:
- Nominal hosting capacity = 3.2 (voltage-limited at 3.4)
- Robust hosting capacity = 2.2 (limited by cool_clear_high_voltage at 2.4)
- The sensitivity analysis at scale 3.2 produces measurable dV/dP differences across buses
- Half-hour interval weighting produces a nontrivial loss-energy minimum at scale 1.8, distinct from the voltage/thermal hosting limit

### Ampacity retuning

The original hot_peak_thermal_derate scenario used ampacity_multiplier=0.82, which made all scales infeasible (loading >1.0 everywhere). This was corrected to 0.88 to ensure low scales are feasible, providing a meaningful robust hosting capacity rather than a degenerate fallback.
