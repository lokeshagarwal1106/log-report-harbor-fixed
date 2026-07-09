# Data Dictionary

All four CSVs share the same time grid: `t = 0.0, 0.001, ..., 5.000 s`
(5001 samples, 1 ms cadence).

## irradiance_step.csv
| Column | Units | Description |
|---|---|---|
| `time_s` | s | sample time |
| `g_w_per_m2` | W/m^2 | global irradiance at the PV cell |

## irradiance_en50530.csv
| Column | Units | Description |
|---|---|---|
| `time_s` | s | sample time |
| `g_w_per_m2` | W/m^2 | global irradiance at the PV cell |

## irradiance_psc.csv
| Column | Units | Description |
|---|---|---|
| `time_s` | s | sample time |
| `g_sub1_w_per_m2` | W/m^2 | irradiance at substring 1 (fully lit) |
| `g_sub2_w_per_m2` | W/m^2 | irradiance at substring 2 (mid shaded) |
| `g_sub3_w_per_m2` | W/m^2 | irradiance at substring 3 (heavily shaded) |

## temperature.csv
| Column | Units | Description |
|---|---|---|
| `time_s` | s | sample time |
| `t_celsius` | degC | cell temperature |

`pv_module.json` lists the single-diode-model parameters. `system_spec.md`
defines the simulator, the control-loop period, and the tracking-time
tolerance window, and points to the paper sections that define the MPPT
efficiency integral, the figure-of-merit, and the normalized
computational-load weights (which must be recovered from the paper).
