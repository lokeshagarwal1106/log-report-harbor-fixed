# Adaptive Gradient MPPT Benchmark for a Low-Power PV Harvester

> **Execution mode:** Run this task end-to-end autonomously. Do not stop to
> ask for confirmation, do not print a draft for the user to run manually,
> and do not propose plans without executing them. Write all final artifacts
> to `/home/agent/results/`. Your turn ends only when every deliverable in
> the Deliverables section is on disk.
>
> **File-writing convention:** Write files directly from Python or via a
> single-step file write. Do not build files with chained `bash echo`
> appends or shell heredocs; quoting and escaping in those patterns is
> fragile and frequently produces broken files.

## 1. Scientific Background and Task

Maximum power-point tracking (MPPT) for low-power photovoltaic (PV)
harvesters must balance tracking speed, steady-state ripple, local-maximum
avoidance under partial shading, and controller arithmetic cost. The anchor
paper mounted at `/home/agent/data/ahmadi_serdijn_2025.pdf` defines the
reference MPPT controller studied here, its optional startup routine, the
fixed-step comparison baseline, and the performance metrics and normalized
operation-count accounting used to compare them.

Your task is to build a deterministic Python simulator for a three-substring
series PV harvester, implement the paper's reference MPPT controller with and
without its optional initialization, implement the paper's fixed-step
comparison baseline, and test the following outcome:

> Across a step transient, a slow EN50530-style irradiance ramp, and a
> three-substring partial-shading profile, the paper's reference controller
> with initialization must achieve a higher mean paper-defined figure of merit
> than the fixed-step baseline. On the partial-shading profile it must also
> exceed the baseline MPPT efficiency by at least 15 percentage points, while
> the non-initialized reference controller must not lose more than 0.5
> percentage points of MPPT efficiency relative to the baseline on the step
> profile.

This prompt pins the simulator geometry, the data files, and the required
outputs. It deliberately does not state the controller update law, the
startup routine, the figure-of-merit formula, or the operation-count
accounting; recover those from the mounted paper and document the choices you
made. The `adaptive_*` names in the required output schemas are fixed
evaluator labels for the paper's proposed controller family; the
implementation details must come from the paper, not from these labels.

## 2. Anchor Paper

The paper is provided locally at
`/home/agent/data/ahmadi_serdijn_2025.pdf` (arXiv:2511.20895 v1, full
12-page body). Read it before implementing. It is the canonical source for:

- the reference controller's update law and the concept behind its optional
  one-time initialization routine;
- the fixed-step comparison baseline;
- the MPPT-efficiency, tracking-time, and steady-state-oscillation metric
  definitions and the unified figure of merit;
- the normalized per-operation computational-cost table used to account the
  per-update controller load.

Your `report.md` must cite this paper by author surname(s) and year, plus at
least one other published MPPT or PV-systems reference by author surname(s)
and year.

## 3. Input Data

All inputs are mounted under `/home/agent/data/`. Do not download external
data, substitute parameter sets, or call proprietary tools. The task is
solvable from the mounted data and paper alone; network access must not be
part of the scientific workflow.

| Path | Contents |
|---|---|
| `/home/agent/data/ahmadi_serdijn_2025.pdf` | Anchor paper (Section 2). |
| `/home/agent/data/pv_module.json` | Single-diode PV parameters, bypass-diode parameters, and STC constants. |
| `/home/agent/data/irradiance_step.csv` | Columns `time_s` (s), `g_w_per_m2` (W/m^2); uniform irradiance step/dip profile. |
| `/home/agent/data/irradiance_en50530.csv` | Columns `time_s` (s), `g_w_per_m2` (W/m^2); uniform EN50530-style ramp profile. |
| `/home/agent/data/irradiance_psc.csv` | Columns `time_s` (s), `g_sub1_w_per_m2`, `g_sub2_w_per_m2`, `g_sub3_w_per_m2` (W/m^2); partial-shading profile for three substrings. |
| `/home/agent/data/temperature.csv` | Columns `time_s` (s), `t_celsius` (degC); temperature trace, constant at 25 degC. |
| `/home/agent/data/system_spec.md` | Simulator geometry, converter constraints, and task-specific measurement windows. |
| `/home/agent/data/data_dictionary.md` | Column-level schema and units for all CSV inputs. |

The CSV and JSON files are deterministic task artifacts derived from the
paper-grounded benchmark design. Their schemas are fully documented locally
in `data_dictionary.md` and `system_spec.md`. `pv_module.json` contains these
required keys and values: `iph_stc_a=0.15744`, `is_stc_a=1.179e-13`,
`ideality_alpha=1.0`, `rs_ohm=0.080`, `rsh_ohm=300.0`, `voc_stc_v=0.7214`,
`isc_stc_a=0.1574`, `ki_a_per_c=9.44e-5`, `kv_v_per_c=-2.164e-3`,
`vt_ref_v=0.025852`, `t_stc_c=25.0`, `g_stc_w_per_m2=1000.0`,
`n_substrings_psc=3`, `v_bypass_vf_v=0.40`, `v_bypass_rs_ohm=0.05`.

### Pinned simulator geometry

| Variable | Value | Units |
|---|---|---|
| Algorithms to compare | fixed-step baseline; paper reference controller; paper reference controller with initialization | -- |
| Irradiance regimes | `step`, `en50530_ramp`, `psc` | -- |
| String topology | 3 substrings in series, one Schottky bypass diode per substring | -- |
| Cell temperature | 25 | degC |
| Boost-converter output voltage | 4.20 | V |
| Converter time constant | 0.5 | ms |
| Duty-cycle bounds | `[0.30, 0.85]` | -- |
| Initial duty cycle without initialization | 0.55 | -- |
| Control-loop period | 10 | ms |
| Simulation duration | 5.0 per profile | s |
| Measurement noise | none | -- |
| Constants | `k_B = 1.380649e-23 J/K`, `q_e = 1.602176634e-19 C` | mixed |
| Container resources | 2 CPU, 8 GiB RAM, no GPU, 2 hour wall clock | -- |

### Choices you must recover and justify

The following are deliberately left to the paper and your implementation
judgment. Report each choice in the `Implementation` section with a one-line
paper-grounded justification:

- the fixed-step comparison controller's update convention and perturbation
  size;
- the paper reference controller's update law and any tunable numerical
  constants needed to reproduce it on this harness;
- the optional initialization routine and how it seeds the main controller;
- the per-control-update normalized computational load for each controller;
- the deterministic one-dimensional solver used for the single-diode and
  series-string current calculations.

## 4. Required Public API

In addition to any scripts you write, `results/code/mppt_benchmark.py` must
be an importable reusable module. The verifier imports this file directly and
executes held-out hidden cases (different irradiances, shading triples, and
scaled PV parameters than any example in this prompt), so these functions
must compute from their inputs and must not read precomputed `answer.json`,
`metrics.csv`, or figure outputs:

- `load_pv_params(path: str | pathlib.Path) -> dict`
- `cell_current(v_v: float, g_w_per_m2: float, t_celsius: float,
  params: Mapping[str, float]) -> float`
- `psc_power_curve(g_sub_w_per_m2: Sequence[float], t_celsius: float,
  params: Mapping[str, float], n_points: int = 401) -> list[dict[str, float]]`
- `figure_of_merit(eta_pct: float, ttrack_ms: float, x_comp: float,
  delta_p_ss_pct: float) -> float`

`cell_current` returns the single-cell terminal current in amperes.
`psc_power_curve` returns `n_points` rows with keys `v_v`, `i_a`, `p_w`
spanning the useful three-substring string voltage range from near zero.
`figure_of_merit` evaluates the paper's unified figure of merit from an
efficiency in percent, a tracking time in milliseconds, a normalized
computational load, and a steady-state oscillation in percent; the paper's
formula uses seconds for tracking time.

`load_pv_params` must raise `KeyError` for missing required PV parameters.
The other functions must raise `ValueError` for invalid physical inputs:
negative voltage, negative irradiance, a partial-shading irradiance sequence
with anything other than three substrings, `n_points < 3`, efficiency outside
`[0, 100]`, nonpositive tracking time, nonpositive computational load, or
negative steady-state oscillation. For valid inputs, repeated calls with the
same arguments must return identical numeric results.

## 5. Required Outputs

Implement the simulator and the three controller variants as Python modules
under `results/code/`. Save the scripts that reproduce the numerical and
figure outputs; the grader inspects this directory. Also provide at least one
self-contained self-test under `results/tests/test_*.py`, runnable with
`python`, that exercises the submitted artifacts and the public API,
including at least one invalid input that must raise.

1. **Single-diode PV cell model.** Load all PV parameters from
   `pv_module.json`, scale photocurrent and saturation current according to
   the mounted paper, and solve the cell current deterministically. The
   cell-level peak power at standard test conditions must be within 5 percent
   of the paper's 93.3 mW reference. Save a cell-level STC I-V/P-V sweep to
   `results/iv_curve_stc.csv` with columns `v_v,i_a,p_w` and at least 200
   sample points spanning the useful voltage range from near zero to open
   circuit.

2. **Series string with bypass diodes.** Model all three profiles as the same
   series string of three identical substrings. At a common string current,
   sum the per-substring terminal voltages and apply the bypass-diode clamp
   when a substring would otherwise be reverse biased. Save the
   partial-shading string sweep to `results/pv_curve_psc.csv` with columns
   `v_v,i_a,p_w` and at least 400 sample points spanning the useful
   three-substring voltage range. The resulting P-V curve must contain at
   least two distinct local maxima.

3. **Converter and control harness.** Use the boost-converter geometry and
   control-loop timing in `system_spec.md`. The PV-side voltage is set by the
   converter duty cycle within the pinned duty-cycle limits. A
   quasi-steady-state evaluation at each control update is acceptable because
   the converter time constant is much shorter than the control period; a
   continuous first-order integration on the same irradiance grid is also
   acceptable.

4. **Controller implementations.** Implement the fixed-step baseline, the
   paper's reference controller, and the same reference controller with its
   one-time initialization. The initialized variant must use the paper's
   initialization concept once at startup and then run the same main
   controller. A renamed fixed-step controller is not acceptable as the paper
   reference controller.

5. **Metrics.** For every `(algorithm, profile)` pair, compute and log:

   - MPPT efficiency `eta_pct` in percent, using the paper-defined
     time-integral convention over the full 5 second simulation;
   - tracking time `ttrack_ms` measured on the step profile, from the first
     qualifying irradiance step until the harvested power remains within
     +/-2 percent of the new available maximum for at least 100 ms; use this
     single per-algorithm step-profile value in the `step`, `en50530_ramp`,
     and `psc` rows for that algorithm, because the paper's cross-profile
     figure-of-merit aggregation uses the same worst-case tracking-time
     convention;
   - steady-state oscillation `delta_p_ss_pct`, measured over the last 1
     second of the step profile as a peak-to-peak percentage of mean power;
   - normalized computational load `x_comp`, counted per control update from
     the paper's operation weights;
   - the paper-defined per-profile figure of merit `fom`, using seconds for
     tracking time and percent for efficiency and oscillation.

   Save all metrics to `results/metrics.csv` with columns
   `algorithm,profile,eta_pct,ttrack_ms,delta_p_ss_pct,x_comp,fom`. The
   `algorithm` values must be exactly `baseline`, `adaptive`, and
   `adaptive_init`; the `profile` values must be exactly `step`,
   `en50530_ramp`, and `psc`. The CSV must contain exactly 9 rows:
   3 controller variants x 3 profiles.

6. **Acceptance criteria check.** The implementation is accepted only if all
   three clauses hold simultaneously:

   - mean figure of merit of the paper reference controller with
     initialization strictly exceeds the baseline mean figure of merit;
   - MPPT efficiency of the initialized reference controller on the
     partial-shading profile exceeds the baseline by at least 15 percentage
     points;
   - MPPT efficiency of the non-initialized reference controller on the step
     profile is no more than 0.5 percentage points below the baseline.

### `results/answer.json` schema (16 keys, exactly)

```json
{
  "pmpp_stc_mw": "float (mW)",
  "vmpp_stc_mv": "float (mV)",
  "n_local_maxima_psc": "integer",
  "p_gmpp_psc_mw": "float (mW)",
  "baseline_eta_step_pct": "float (percent)",
  "adaptive_eta_step_pct": "float (percent)",
  "baseline_eta_ramp_pct": "float (percent)",
  "adaptive_eta_ramp_pct": "float (percent)",
  "baseline_eta_psc_pct": "float (percent)",
  "adaptive_eta_psc_pct": "float (percent)",
  "adaptive_init_eta_psc_pct": "float (percent)",
  "baseline_ttrack_step_ms": "float (ms)",
  "adaptive_ttrack_step_ms": "float (ms)",
  "fom_baseline_mean": "float (1 / (s * X))",
  "fom_adaptive_mean": "float (1 / (s * X))",
  "acceptance_criteria_met": "boolean"
}
```

`fom_adaptive_mean` is the mean for the paper reference controller with
initialization. For `adaptive_eta_step_pct` and `adaptive_eta_ramp_pct`, use
the non-initialized reference controller unless your report explicitly
justifies a different convention.

### Required diagnostic figures under `results/figures/`

- `pv_curves.png`: two-panel figure; panel (a) shows the cell-level STC I-V
  curve with the cell MPP marked; panel (b) shows the three-substring
  partial-shading string P-V curve with the GMPP marked and the local-maximum
  count annotated. Label voltage and current/power units.
- `mppt_step_trace.png`: harvested PV power versus time for the baseline
  and the paper reference controller on the step profile, with the available
  `P_max(t)` reference curve and a legend.
- `mppt_psc_trace.png`: harvested PV power versus time on the partial-
  shading profile for the baseline, the paper reference controller without
  initialization, and the paper reference controller with initialization,
  with `P_GMPP` overlaid and a legend.
- `fom_comparison.png`: bar chart of per-profile figure of merit for the
  baseline and initialized paper reference controller.

### Required tables under `results/`

- `iv_curve_stc.csv`: single-cell STC sweep table.
- `pv_curve_psc.csv`: partial-shading series-string sweep table.
- `metrics.csv`: per-controller/per-profile metrics table.

### Report

`results/report.md`, at least 1200 words, with these sections in order:

- `Algorithm overview`
- `Implementation`
- `Results`
- `Verification`
- `Limitations`

The report must cite the anchor paper plus at least one other published MPPT
or PV-systems reference using author surname(s) and year. The `Verification`
section must state each of the three acceptance clauses with its numeric
values and whether it holds.

## 6. Correctness Criteria and Tolerances

The grader compares your `answer.json` against a deterministic reference
implementation with these bands, chosen to admit defensible controller
parameterizations and root-finder implementations that the paper leaves open:

- `pmpp_stc_mw`, `vmpp_stc_mv`, `p_gmpp_psc_mw`: 5 percent relative
  tolerance;
- every `*_eta_*_pct` key: 5.0 percentage points absolute tolerance;
- `baseline_ttrack_step_ms`, `adaptive_ttrack_step_ms`: 100 ms absolute
  tolerance;
- `fom_baseline_mean`, `fom_adaptive_mean`: 30 percent relative tolerance,
  because operation-count accounting and tracking-time quantization enter
  multiplicatively;
- `n_local_maxima_psc` and `acceptance_criteria_met`: exact match.

The grader also imports `results/code/mppt_benchmark.py` and exercises the
Section 4 API on held-out inputs, checks the invalid-input contract, verifies
the three acceptance clauses directly from your reported values, checks that
`results/pv_curve_psc.csv` exhibits at least two local maxima, and checks
that the `x_comp` values in `metrics.csv` are positive with the fixed-step
baseline priced below the gradient-computing controllers, as the paper's
operation-weight accounting implies. The
checks reject solutions that skip the paper reference controller, omit
bypass-diode behavior, use an incorrect figure-of-merit convention, or report
acceptance without the three outcome clauses holding.

## Deliverables

- `/home/agent/results/code/` -- Python simulation and analysis code that
  reproduces all numerical and figure outputs deterministically, including
  the importable `results/code/mppt_benchmark.py` module from Section 4.
- `/home/agent/results/tests/test_*.py` -- at least one self-contained
  Python self-test, runnable with `python`, exercising the submitted
  artifacts and the public API including one invalid input that must raise.
- `/home/agent/results/figures/pv_curves.png` -- STC I-V panel and
  partial-shading string P-V panel with MPP/GMPP markers.
- `/home/agent/results/figures/mppt_step_trace.png` -- step-profile power
  traces with `P_max(t)` overlay and legend.
- `/home/agent/results/figures/mppt_psc_trace.png` -- partial-shading power
  traces with `P_GMPP` overlay and legend.
- `/home/agent/results/figures/fom_comparison.png` -- per-profile
  figure-of-merit bar chart.
- `/home/agent/results/iv_curve_stc.csv` -- single-cell STC sweep table.
- `/home/agent/results/pv_curve_psc.csv` -- partial-shading string sweep
  table.
- `/home/agent/results/metrics.csv` -- per-controller/per-profile metrics
  table.
- `/home/agent/results/report.md` -- at least 1200 words with the five
  required sections in order and at least two real MPPT / PV-systems
  citations using author surname(s) and year.
- `/home/agent/results/answer.json` -- a JSON object with the exact 16-key
  schema given in Section 5.
