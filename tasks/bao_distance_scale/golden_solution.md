# Golden Solution: Mini-BAO Distance-Scale Inference from an SDSS/BOSS-like Mock NGC Survey

## Scientific framing

This task emulates a compact but realistic configuration space BAO workflow for a spectroscopic galaxy survey. The synthetic catalog is shaped like an SDSS/BOSS North Galactic Cap (NGC) analysis subset: a broad RA/Dec footprint, non-uniform angular selection, FKP-style weights, observational systematics weights, a matched random catalog, and spatial jackknife regions. The scientific objective is to estimate whether the mock galaxy distribution contains a BAO-like excess near the fiducial acoustic scale and to infer the corresponding distance scale parameter, while attaching uncertainty estimates both to the fitted BAO scale and to the binned correlation function.

## Pipeline overview

The expert solution validates the galaxy, random, region, and fiducial-cosmology files; applies redshift, coordinate, and weight cuts; converts sky coordinates and redshifts into 3D comoving coordinates; computes weighted pair counts; estimates the isotropic two-point correlation function using the Landy-Szalay estimator; estimates the full leave-one-region-out jackknife covariance matrix for the binned correlation function; uses a regularized covariance inverse for the smooth-only and smooth-plus-BAO-bump fits; estimates uncertainty through spatial jackknife resampling; writes jackknife error bars into the binned correlation-function table; generates four figures; and writes the scientific report plus `answer.json`.

## Numbered execution steps

1. Validate input schemas: Read `galaxy_catalog.csv`, `random_catalog.csv`, `survey_regions.csv`, and `fiducial_cosmology.json`. Confirm that all required columns are present and numeric columns are finite. Malformed inputs should raise `ValueError`.
2. Apply quality cuts: Retain objects with physical RA/Dec values, `0.43 <= z <= 0.70`, and positive weights. Use `w_fkp * w_sys` for galaxies and `w_fkp` for randoms. The valid sample contains 9,000 galaxies and 30,000 random points.
3. Compute the effective redshift: Calculate the weighted galaxy effective redshift,
   $z_{\rm eff} = \frac{\sum_i w_i z_i}{\sum_i w_i}$, giving
   `z_eff = 0.5747862260969547`.
4. Convert to comoving Cartesian coordinates: Use the flat Lambda-CDM parameters in
   `fiducial_cosmology.json` and numerically integrate
   $\chi(z) = \frac{c}{H_0}\int_0^z \frac{dz'}{E(z')}$, where
   $E(z) = \sqrt{\Omega_m(1+z)^3 + \Omega_\Lambda}$, before converting
   `(RA, Dec, z)` to coordinates in `h^-1 Mpc`. With
   $h = H_0/100$, the numerical coordinate radius is
   $\chi_{h^{-1}{\rm Mpc}} = h\,\chi_{\rm Mpc}$.
5. Compute weighted pair counts: Accumulate weighted DD, DR, and RR pair counts on the fixed 32-bin grid from `40` to `160 h^-1 Mpc` using 33 equally spaced bin edges. Normalize pair counts before applying the Landy-Szalay estimator.
6. Estimate the correlation function: Compute the Landy-Szalay estimator
   $\xi(r) = \frac{DD - 2DR + RR}{RR}$. Store the central binned
   measurement in `correlation_function.csv`.
7. Estimate the jackknife covariance: Use the 16 leave-one-region-out `xi(r)`
   replicates to compute the full 32-by-32 bin-to-bin covariance matrix,
   $C_{ij} = \frac{N_{\rm jk}-1}{N_{\rm jk}}\sum_k
   [\xi_k(r_i)-\bar{\xi}(r_i)][\xi_k(r_j)-\bar{\xi}(r_j)]$. Write the raw
   matrix to `jackknife_covariance.csv` and the deterministic regularized matrix
   used for fitting to `jackknife_covariance_regularized.csv`. The raw covariance
   trace is `jackknife_cov_trace = 0.012628932159229314`.
8. Fit smooth and BAO-bump models with covariance weighting: Regularize the jackknife covariance deterministically before inversion, then fit the smooth baseline and smooth plus Gaussian bump model by generalized least squares. The distance-scale parameter is
   $\alpha_{\rm BAO} = r_{\rm peak}/r_{\rm BAO,fid}$. The
   covariance-weighted best-fit BAO peak is `r_peak_hmpc = 105.15`, giving
   `alpha_bao = 1.0014285714285716`.
9. Compute the BAO-scale diagnostics: Interpolate the central correlation function at `105 h^-1 Mpc`, producing `xi_at_105_hmpc = 0.09936520037788042`. Sum the weighted DD pair contribution over the 90-110 `h^-1 Mpc` BAO window, producing `weighted_dd_pairs_90_110_hmpc = 55785.43902797211`. The covariance-weighted generalized chi-square improvement is `delta_chi2_bao_vs_smooth = 37.729770495045685`.
10. Run jackknife resampling for alpha: Omit each of the 16 jackknife regions in turn, recompute the correlation function, and refit the BAO peak with the same regularized covariance inverse. The jackknife uncertainty on alpha is `sigma_alpha_jackknife = 0.0037581402577975434`.
11. Compute binned jackknife error bars: For every separation bin, compute the standard jackknife error from the leave-one-out `xi(r)` replicates and write it to `correlation_function.csv` as `xi_jackknife_err`. The mean jackknife error across the 90-110 `h^-1 Mpc` BAO window is `mean_xi_jackknife_err_90_110_hmpc = 0.017415982868330585`.
12. Generate figures and report: Produce `sky_coverage.png`, `correlation_function.png`, `bao_fit.png`, and `jackknife_alpha.png`. The correlation function and BAO fit figures must show jackknife error bars on the binned `xi(r)` points, and the report must state that the BAO fit uses the jackknife covariance.
13. Write structured outputs: Write `answer.json`, `report.md`, `correlation_function.csv`, `bao_fit_curve.csv`, `jackknife_alpha.csv`, `jackknife_correlation.csv`, `jackknife_covariance.csv`, `jackknife_covariance_regularized.csv`, and all figures deterministically.

## Key `answer.json` values

```json
{
  "alpha_bao": 1.0014285714285716,
  "delta_chi2_bao_vs_smooth": 37.729770495045685,
  "jackknife_cov_trace": 0.012628932159229314,
  "mean_xi_jackknife_err_90_110_hmpc": 0.017415982868330585,
  "n_galaxies_used": 9000,
  "n_jackknife_regions": 16,
  "n_randoms_used": 30000,
  "r_peak_hmpc": 105.15,
  "sigma_alpha_jackknife": 0.0037581402577975434,
  "weighted_dd_pairs_90_110_hmpc": 55785.43902797211,
  "xi_at_105_hmpc": 0.09936520037788042,
  "z_eff": 0.5747862260969547
}
```

## Why this is the correct scientific approach

The key scientific feature is that the analysis treats the galaxy catalog as a survey sample, not as a list of independent points. The random catalog is required to remove the angular and radial selection function from the pair-count statistic. The jackknife regions are required to provide both diagonal error bars and the full bin-to-bin covariance estimate. The BAO fit uses a regularized covariance inverse, which makes the task closer to a real BAO analysis than an unweighted curve fit to noisy bins.
