# Data Dictionary

This synthetic mock dataset was generated in 2026 for this Agentic SciCode task.
It emulates a larger SDSS/BOSS-like North Galactic Cap spectroscopic galaxy
survey for a miniature BAO analysis. All rows needed for the benchmark are
committed with the task; no external dataset, public leaderboard, or source
landing page is required.

## Footprint
The valid mock footprint is an NGC-like cap spanning approximately RA 120--240 deg and Dec -10--70 deg, with a smooth declination envelope, mild sector-completeness modulation, and three deterministic veto holes. The catalog is synthetic and should not be interpreted as a real SDSS sector mask.

## galaxy_catalog.csv
- `galaxy_id`: unique identifier.
- `ra_deg`: right ascension in degrees.
- `dec_deg`: declination in degrees.
- `z`: spectroscopic redshift. Valid analysis range: 0.43 <= z <= 0.70.
- `w_fkp`: FKP-style inverse-variance weight.
- `w_sys`: multiplicative observational-systematics weight.
- `region_id`: spatial jackknife region identifier.

## random_catalog.csv
- `random_id`: unique identifier.
- `ra_deg`: right ascension in degrees.
- `dec_deg`: declination in degrees.
- `z`: redshift sampled from the same angular and radial selection function.
- `w_fkp`: FKP-style random weight.
- `region_id`: spatial jackknife region identifier.

## survey_regions.csv
Sixteen rectangular sky bins used for leave-one-region-out jackknife resampling. Because the footprint is irregular, some rectangles are partially masked.

## fiducial_cosmology.json
Flat Lambda-CDM parameters used for comoving-distance conversion.

Distance convention for this task: first compute the comoving radial distance in Mpc using `c/H0`, then convert the numerical coordinate value to `h^-1 Mpc` as `chi_hmpc = h * chi_Mpc`, where `h = H0_km_s_Mpc / 100`.

The files contain a few deliberately invalid rows. A correct analysis filters rows outside the accepted redshift interval or with non-positive weights.
