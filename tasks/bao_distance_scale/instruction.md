# Mini-BAO Distance-Scale Inference from an SDSS/BOSS-like Mock NGC Galaxy Survey

## Background & Scientific Context

Baryon Acoustic Oscillations (BAO) provide a standard ruler feature in the large-scale distribution of galaxies. In a spectroscopic galaxy survey, one can estimate the galaxy two-point correlation function and use the BAO peak to infer a distance-scale parameter relative to a fiducial cosmology.

You are given a synthetic but SDSS/BOSS-like North Galactic Cap (NGC) mock survey generated in 2026 for this task. All required data are provided locally in the task; do not download or substitute external catalogs. The footprint is intentionally much larger than a toy sky patch: it spans approximately `120 <= RA <= 240 deg` and `-10 <= Dec <= 70 deg`, with an irregular declination envelope, mild sector completeness modulation, and small masked holes. The catalog is designed to emulate a realistic day-to-day cosmology workflow: validate survey catalogs, apply cuts and weights, use a random catalog to correct the selection function, estimate the weighted two-point correlation function, attach jackknife error bars to the binned correlation function, fit a simplified BAO model, quantify uncertainty, generate diagnostic figures, and write a scientific report.

## Input Data

All input files are located under `/home/agent/data/`.

### `galaxy_catalog.csv`

A mock galaxy catalog with 9,030 rows, including a small number of deliberately invalid rows that should be filtered. Columns:

| Column | Type | Units | Meaning |
|---|---|---|---|
| `galaxy_id` | string | none | Unique galaxy identifier |
| `ra_deg` | float | degrees | Right ascension |
| `dec_deg` | float | degrees | Declination |
| `z` | float | none | Spectroscopic redshift |
| `w_fkp` | float | none | FKP-style inverse-variance weight |
| `w_sys` | float | none | Multiplicative observational-systematics weight |
| `region_id` | integer | none | Spatial jackknife region label |

### `random_catalog.csv`

A random catalog with 30,024 rows, including a small number of deliberately invalid rows that should be filtered. The valid rows sample the same angular and radial selection function as the galaxy catalog. Columns:

| Column | Type | Units | Meaning |
|---|---|---|---|
| `random_id` | string | none | Unique random point identifier |
| `ra_deg` | float | degrees | Right ascension |
| `dec_deg` | float | degrees | Declination |
| `z` | float | none | Redshift sampled from the survey selection function |
| `w_fkp` | float | none | FKP-style inverse-variance weight |
| `region_id` | integer | none | Spatial jackknife region label |

### `survey_regions.csv`

A region table with 16 rectangular jackknife regions. Because the NGC-like footprint is irregular, some rectangles are only partially populated.

| Column | Type | Meaning |
|---|---|---|
| `region_id` | integer | Region label |
| `ra_min_deg` | float | Minimum RA boundary |
| `ra_max_deg` | float | Maximum RA boundary |
| `dec_min_deg` | float | Minimum Dec boundary |
| `dec_max_deg` | float | Maximum Dec boundary |

### `fiducial_cosmology.json`

The fiducial flat Lambda-CDM parameters to use for comoving-distance conversion:

```json
{
  "H0_km_s_Mpc": 70.0,
  "Omega_m": 0.30,
  "Omega_lambda": 0.70,
  "c_km_s": 299792.458,
  "r_bao_fid_hmpc": 105.0
}
```

The redshift interval to be used in the BAO analysis is `0.43 <= z <= 0.70`.

## Methodology

Using a weighted two-point correlation workflow, convert each valid object from `(RA, Dec, z)` to 3D comoving Cartesian coordinates using the fiducial cosmology. Compute the line-of-sight comoving distance in Mpc from `c/H0`, then express the coordinate radius and pair separations in `h^-1 Mpc` using `h = H0_km_s_Mpc / 100`, so the numerical coordinate value is `chi_hmpc = h * chi_Mpc`. Then apply galaxy weights as `w_fkp * w_sys`, random weights as `w_fkp`, and use the random catalog to correct for the survey selection function. Estimate the isotropic two-point correlation function on the fixed radial grid used by this task: 32 linear bins from `40` to `160 h^-1 Mpc`, i.e. 33 bin edges from `40` to `160` and bin centers at the midpoints. The `correlation_function.csv` and covariance matrices must have one row, or one row and column, for each of these 32 bins.

Fit two models to the binned correlation function using the jackknife covariance information:

1. A smooth no-BAO model with a low-order broadband baseline in `1`, `1/r`, and `1/r^2`.
2. The same smooth model plus a localized Gaussian BAO peak with a fitted peak location.

Use the fitted BAO peak location to estimate the dimensionless distance-scale parameter.

Estimate uncertainty using leave-one-region-out spatial jackknife resampling over `region_id`. Use the jackknife correlation-function replicates to estimate the full bin-to-bin covariance matrix of `xi(r)`. Because the number of jackknife regions is smaller than the number of radial bins, use a deterministic regularization or pseudo-inverse strategy before inverting the covariance. The smooth-only and BAO-bump fits must use this covariance information through a generalized chi-square or equivalent covariance-weighted least-squares objective.

The jackknife calculation must be used in three places:

1. to estimate the uncertainty on `alpha_bao`;
2. to compute bin-by-bin error bars for the measured correlation function; and
3. to provide the covariance matrix used for fitting the smooth-only and BAO-bump models.

Your `correlation_function.png` must show the binned correlation function with jackknife error bars. Your `bao_fit.png` should also show the measured data with jackknife error bars, together with the covariance-weighted smooth-only and BAO-bump model curves.

Your analysis must be deterministic. Use fixed random seeds if you use any stochastic method. All code should run inside the provided container using Python scientific libraries.

Required report sections, in order:

1. `Context`
2. `Data Validation`
3. `Methods`
4. `Results`
5. `Uncertainty`
6. `Limitations`

## Deliverables

- `/home/agent/results/code/` - Python pipeline code that reproduces all results.
- `/home/agent/results/figures/sky_coverage.png` - sky map of the galaxy and random catalogs with labeled axes, an NGC-like footprint, and visible jackknife regions.
- `/home/agent/results/figures/correlation_function.png` - measured correlation function with separation in $h^{-1}$ Mpc on the x-axis, `xi(r)` on the y-axis, and jackknife error bars on the binned measurements.
- `/home/agent/results/figures/bao_fit.png` - correlation function with jackknife error bars, both the smooth-only and BAO-bump fitted models overlaid, and a legend.
- `/home/agent/results/figures/jackknife_alpha.png` - jackknife distribution of `alpha_bao` with the central estimate marked.
- `/home/agent/results/correlation_function.csv` - binned correlation-function table with columns `r_hmpc`, `xi`, `xi_jackknife_err`, `dd_weighted_raw`, `dr_weighted_raw`, and `rr_weighted_raw`; these error bars must match the plotted correlation-function uncertainties.
- `/home/agent/results/jackknife_covariance.csv` - full raw jackknife covariance matrix for the binned correlation function, with one row/column per radial bin.
- `/home/agent/results/jackknife_covariance_regularized.csv` - regularized covariance matrix used for fitting, with the same 32-by-32 shape.
- `/home/agent/results/bao_fit_curve.csv` - table with columns `r_hmpc`, `xi`, `xi_jackknife_err`, `smooth_model`, and `bao_model`.
- `/home/agent/results/jackknife_alpha.csv` - table of leave-one-region-out BAO fits with columns `omitted_region_id`, `alpha_bao`, and `r_peak_hmpc`.
- `/home/agent/results/jackknife_correlation.csv` - table of leave-one-region-out correlation-function replicates, with one row per omitted region and 32 `xi_bin_*` columns plus `omitted_region_id`.
- `/home/agent/results/report.md` - at least 1200 words with the six required sections listed above and at least two real BAO / galaxy-clustering citations using author surname(s) and year.
- `/home/agent/results/answer.json` - a JSON object with the following exact schema:

```json
{
  "n_galaxies_used": "integer",
  "n_randoms_used": "integer",
  "z_eff": "float",
  "r_peak_hmpc": "float",
  "alpha_bao": "float",
  "sigma_alpha_jackknife": "float",
  "delta_chi2_bao_vs_smooth": "float",
  "xi_at_105_hmpc": "float",
  "mean_xi_jackknife_err_90_110_hmpc": "float",
  "jackknife_cov_trace": "float",
  "n_jackknife_regions": "integer",
  "weighted_dd_pairs_90_110_hmpc": "float"
}
```
