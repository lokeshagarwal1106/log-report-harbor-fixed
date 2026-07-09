# Task record: 849__adaptive_gradient_mppt_pv_low_power

- Domain: SCI-12 (Engineering)
- Task type: code_generation
- Created: 2026-07-08 (migrated to the current layout from the earlier
  instruction/golden_solution/browsing_sources/source_dataset record)

## Source

### Primary source (shipped in `environment/data/`)

| Field | Value |
| --- | --- |
| Title | Adaptive Gradient Descent MPPT Algorithm With Complexity-Aware Benchmarking for Low-Power PV Systems |
| Authors | Kimia Ahmadi, Wouter A. Serdijn (Delft University of Technology) |
| Identifier / URL | arXiv:2511.20895 (v1), https://arxiv.org/abs/2511.20895 |
| Publication date | 25 November 2025 (arXiv v1) |
| License | CC BY 4.0 |
| Local file | `environment/data/ahmadi_serdijn_2025.pdf`, mounted at `/home/agent/data/ahmadi_serdijn_2025.pdf` |

License verification: the shipped PDF's embedded metadata declares
`/License (http://creativecommons.org/licenses/by/4.0/)` and the XMP
`dc:rights` field carries the same CC BY 4.0 URL (checked with `pdfinfo` and a
raw metadata scan during migration on 2026-07-08). CC BY satisfies the
CC0/CC-BY redistribution requirement, so the full 12-page PDF is shipped in
`environment/data/` and reaches the agent through the image `COPY`. The file
is the complete paper body: controller section, metric and figure-of-merit
definitions, partial-shading discussion, normalized operation-count table,
conclusion, and references were all verified extractable with `pdftotext`.

Canonical anchors the task design draws on:

- **Eq. (1)-(3)**: single-diode PV model with irradiance/temperature scaling;
  fixes the form of `pv_module.json` and the cell model in `solve.py`.
- **Eq. (4)**: the `dP/dV` gradient expression the proposed adaptive
  perturbation rule scales with.
- **Eq. (7)**: MPPT efficiency as the time-integral ratio of harvested to
  available power.
- **Eq. (8)**: the unified figure of merit
  `FoM = eta_MPPT / [(T_track * X_comp) * (1 + Delta_P_ss/100)]`.
- **Table I**: Delft PV cell electrical specifications (Pmpp = 93.3 mW,
  Voc = 721.4 mV, Isc = 157.4 mA). The single-diode parameters in
  `pv_module.json` were fitted so the derived STC Pmpp lies within 1 mW of
  this value.
- **Table II**: 2-phase interleaved boost converter specs (4.2 V bus);
  adopted in the quasi-steady-state converter model of `system_spec.md`.
- **Table VI**: tracking-time definition (post-step to within +/-2 percent of
  the new MPP); adopted in the `system_spec.md` measurement windows.
- **Table VII**: PSC efficiencies with and without initialization; motivates
  the >= 15 percentage-point acceptance clause.
- **Table VIII**: normalized 10-bit ASIC operation costs (1 X add/subtract,
  9 X multiply, 35 X divide, 1.5 X comparator, 2 X comparator+branch,
  0.2 X shift/bitwise, 20-40 X exp/log/LUT); the source of the `x_comp`
  accounting the agent must recover.
- **Section III-B**: the coarse-scan initialization routine (single sweep of
  the duty range, keep the duty with maximum observed power).
- **Section IV-A / Fig. 6**: the three reference irradiance profiles.

Secondary references used in the golden report (citations only, not shipped):
Esram & Chapman (2007) IEEE TEC 22(2); Femia et al. (2005) IEEE TPEL 20(4);
Ramli et al. (2017) RSER 67; EN 50530:2010.

## Eligibility

- Source type: published paper (paper-derived Code Generation task).
- Recency: arXiv v1 dated 2025-11-25, after the 2025-08-31 primary-paper
  cutoff.
- License: CC BY 4.0 (verified in the PDF metadata, see above), eligible for
  redistribution inside the task image.
- Why an AI agent is needed: the prompt pins only the simulator geometry and
  outputs; the controller update law, the startup routine, the
  figure-of-merit formula, and the operation-count accounting must be
  recovered from the paper. A naive fixed-step implementation or a wrong FoM
  convention produces measurably wrong metrics and fails the acceptance
  clauses, which is the intended failure surface for calibration.

## Data provenance (`environment/data/`)

All non-PDF inputs are deterministic synthetic artifacts generated for this
task; no external download happens at build or evaluation time.

| File | Provenance |
|---|---|
| `pv_module.json` | Single-diode parameters hand-fitted so the cell-level STC Pmpp matches paper Table I within 1 mW (alpha=1.0, Rs=0.080 ohm, Rsh=300 ohm, Iph_STC=0.15744 A, Is_STC=1.179e-13 A). |
| `irradiance_step.csv` | Worst-case step profile motivated by paper Profile 1: 200 -> 1000 W/m^2 at t=0.5 s, dip to 400 at 2.5 s, back to 1000 at 3.5 s; 1 ms cadence, 5 s. |
| `irradiance_en50530.csv` | EN50530-style ramp: 100 W/m^2 for 0.5 s, linear ramp to 1000 W/m^2 over 4 s, hold 0.5 s; 1 ms cadence. |
| `irradiance_psc.csv` | Three-substring partial-shading scenario G = (1000, 400, 150) W/m^2 held for 5 s, chosen so the string P-V curve has two local maxima with the GMPP at the lower-voltage peak. |
| `temperature.csv` | Constant 25 degC. |
| `system_spec.md` | Authored; pins converter/control-loop geometry and the measurement windows while deferring controller law, FoM, and operation weights to the paper. |
| `data_dictionary.md` | Authored; CSV schemas. |

The paper's Profile 3 (rodent-locomotion-derived irradiance) is not
redistributable as a standalone CSV; the deterministic PSC profile substitutes
for it while preserving the scientific intent (a multi-peak operating regime).
The paper's five-scenario PSC battery (Table VII) is reduced to one
representative scenario to keep the task tractable on a 2 CPU container.

The task's `D_init = 0.55` (V_pv ~ 1.89 V at V_out = 4.2 V) deliberately
places the non-initialized controllers in the basin of the local (non-global)
maximum, producing a ~21 percentage-point PSC efficiency gap for the
initialized controller. This is a deeper trap than the paper's Table VII
scenarios (up to ~7.8 pp) so the >= 15 pp acceptance clause is met cleanly by
correct implementations and missed by implementations without the
initialization scan.

## Construction

The reference oracle is `solution/solve.py`. It is fully deterministic (no
randomness, no wall clock, no network), reads `/home/agent/data` (or
`SCI_DATA_DIR`, falling back to `environment/data/` in this layout), and
writes every golden artifact under `SCI_RESULTS_DIR`: `answer.json`,
`report.md`, `metrics.csv`, `iv_curve_stc.csv`, `pv_curve_psc.csv`, the four
figures, the self-test file, and copies of the code deliverables
(`code/mppt_benchmark.py` is the committed golden public-API module). All
golden values baked into `tests/check_programmatic.py`, including every
`HIDDEN_CASES` expectation, were produced by running `solve.py` and the golden
`mppt_benchmark.py`, never typed by hand. Re-running `solve.py` reproduces
`solution/answer.json` byte-for-byte.

## Reviewer notes

### Reference reasoning and golden numbers

1. **PV cell.** `solve.py::PVCell` inverts the implicit single-diode equation
   `I = Iph - Is (exp((V + I Rs)/(alpha Vt)) - 1) - (V + I Rs)/Rsh` with
   damped Newton iteration. Sweeping V on `[0, Voc]` at 1000 points gives
   `Pmpp(STC) = 93.376 mW` at `Vmpp = 626.08 mV`, within 0.1 mW of the
   paper's 93.3 mW. The Vmpp differs from the paper's 650.35 mV because the
   paper's high fill factor admits multiple plausible (alpha, Rs, Rsh)
   triples; the fit optimizes the Pmpp match, and the golden report flags
   this as a limitation.
2. **String.** `string_current(V_str, [G1, G2, G3], T)` solves for the common
   series current by bisection; each substring contributes
   `V_sub(I_str, G_sub)` clamped at `-(v_bypass_vf + I_str * v_bypass_rs)`.
   At G = (1000, 400, 150) W/m^2 the P-V curve has two local maxima at a
   5-percent-of-range prominence: the global maximum at `V_string ~ 0.90 V`
   (substring 3 bypassed) with `P_GMPP = 53.393 mW`, and a local maximum near
   `V_string ~ 1.85 V` (all substrings conducting).
3. **Converter.** Quasi-steady-state: `V_pv = V_out (1 - D)` on the 10 ms
   control grid, justified by `tau_conv = 0.5 ms << T_ctrl`. A continuous
   first-order integration is an accepted alternative per `system_spec.md`.
4. **Controllers.** Baseline: fixed-step P&O with `Delta_D = 0.006`, ~5 X per
   update from Table VIII (2 subtractions, 2 comparator/branch, 1 add).
   Adaptive: `step = clip(beta * |dP/dV|, 0.003, 0.018)` with `beta = 0.020`;
   the direction logic accounts for `dV/dD = -V_out`; ~12 X per update.
   Adaptive+init: identical adaptive law seeded once by a 9-point coarse scan
   over `[D_min, D_max]` at the t=0 irradiance.
5. **Metrics.** eta by trapezoid time-integral ratio over the full 5 s;
   T_track per the +/-2 percent / 100 ms hold window on the step profile;
   Delta_P_ss peak-to-peak over the last 1 s of the step profile; FoM per
   Eq. (8) with T_track in seconds, aggregated cross-profile with the
   step-profile T_track/X_comp/Pss of the same algorithm.
6. **Acceptance.** All three clauses hold for the golden run:
   `fom_adaptive_mean = 827.349 > fom_baseline_mean = 614.33`;
   `adaptive_init_eta_psc_pct - baseline_eta_psc_pct = 21.19 pp >= 15`;
   `adaptive_eta_step_pct = 99.905 >= 99.768 - 0.5`. Full golden scalars are
   in `solution/answer.json`.

### HIDDEN_CASES rationale

`tests/check_programmatic.py` imports the agent's
`results/code/mppt_benchmark.py` and exercises it on held-out inputs that
appear nowhere in the prompt; every expected value was baked from the golden
module:

- `hidden_cell_1` / `hidden_cell_2`: cell current at (0.52 V, 780 W/m^2) and
  (0.33 V, 240 W/m^2). The second point sits where the shunt-branch current
  is ~3 percent of the total, so the 2 percent band rejects a model that
  drops Rsh while admitting every valid Iph/Is convention (correct
  implementations agree to ~0.1 percent at 25 degC).
- `hidden_cell_scaled`: photocurrent/short-circuit parameters scaled by 0.81;
  catches modules that bake the mounted cell instead of computing from
  `params`.
- `hidden_psc_curve_max_power`: shading triple (850, 520, 210) W/m^2 with
  `n_points = 161`; catches curve functions hardcoded to the visible
  (1000, 400, 150) scenario.
- `hidden_fom_1` / `hidden_fom_2`: FoM at (83.4, 47 ms, 11 X, 2.6 percent)
  and (99.2, 12.5 ms, 5 X, 0.31 percent); a closed-form formula, so checked
  at 1e-6 relative.
- Behavioral consistency probes recompute the STC peak power (501-point sweep
  of the agent's own `cell_current`) and the visible-triple GMPP from the
  agent's own `psc_power_curve`; both must land within the 5 percent prompt
  band of the golden physics, so a hand-edited `answer.json` that contradicts
  the submitted code fails.
- The KeyError/ValueError contract is probed exactly as documented in
  instruction.md Section 4 (missing `rs_ohm`, negative voltage/irradiance,
  wrong substring count, `n_points < 3`, out-of-range efficiency, nonpositive
  tracking time/load, negative oscillation).

Every probe group is exception-isolated: a crash in one agent function zeroes
only that probe's weight, not the whole programmatic score.

### Tolerances (single-sourced)

instruction.md Section 6, task.toml `programmatic_tolerance = 0.05`, and the
checker CLI default all state the same bands: 5 percent relative on
pmpp/vmpp/p_gmpp and the behavioral power probes, 5.0 pp absolute on every
eta key, 100 ms absolute on tracking times, 30 percent relative on the FoM
means (operation-count accounting and tracking-time quantization enter
multiplicatively), exact on `n_local_maxima_psc` and
`acceptance_criteria_met`. The two documented overrides (2 percent hidden
cell-current band, 1e-6 FoM-formula band) are justified in the checker header.

### Valid alternative implementations that must pass

- A different slope-aware step rule (`step ~ |dP|`, `step ~ |dP/dV|^0.5`) or
  different `beta`/clamp constants; the eta/ttrack/FoM bands absorb these and
  rubric item 3 accepts any responsive slope-aware rule.
- A different coarse-scan grid size for the initialization, as long as it
  runs once and seeds the same main controller.
- Continuous first-order converter integration (e.g. `solve_ivp`) instead of
  the quasi-steady-state shortcut.
- Any deterministic 1-D solver for the diode equation: Newton, bisection,
  `brentq`, or the Lambert-W closed form.
- Iph from `iph_stc_a` or from `isc_stc_a` (they differ by 0.025 percent);
  Is from `is_stc_a` with `vt_ref_v` or derived from `voc_stc_v` at the
  physical thermal voltage; all agree inside the hidden-case bands at 25 degC.
- A bypass clamp at `-v_bypass_vf` alone or at
  `-(v_bypass_vf + I * v_bypass_rs)`; the difference is a few millivolts.
- X_comp accounting differences of a few X; the programmatic check only
  requires positive loads with the baseline mean strictly below the adaptive
  mean, and rubric item 10 grades the accounting discipline, not a number.

### Common failure modes to look for in review

- Skipping irradiance scaling of the photocurrent: Pmpp far from 93.3 mW and
  every efficiency wrong.
- Renamed fixed-step P&O submitted as the adaptive controller: rubric item 3
  and the FoM/ttrack bands catch it.
- Missing initialization: `adaptive_init_eta_psc_pct` collapses to the
  ~78.5 percent trapped value and the 15 pp clause fails.
- Inverted FoM (Eq. 8 numerator/denominator swapped) or T_track in ms: the
  FoM means land orders of magnitude off.
- Ignoring `dV/dD = -V_out` in the boost converter: P&O walks away from the
  MPP and step-profile efficiency collapses.
- `acceptance_criteria_met = true` asserted without the clauses holding: the
  clause slots recompute the inequalities from the reported values.
