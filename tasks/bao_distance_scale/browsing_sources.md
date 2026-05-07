# Browsing Sources and Source Rationale

## Source type

Expert-designed synthetic mock dataset generated in 2026 for this task. The
fixed inputs are committed under `environment/data/` for the Agentic SciCode
task matrix and mirrored under `data/` for compatibility with the local GitHub
task template. The dataset is self-contained: there is no external dataset
landing page, leaderboard, download step, or public prior-solution archive
required to solve or grade the task.

Synthetic dataset release date: 2026-04-25.

## Public access and schema location

This task package is the canonical source location for the synthetic dataset.
The committed `data/` and `environment/data/` directories contain the complete
dataset. The schema is documented in `data/data_dictionary.md` and summarized
in `instruction.md`; no external dataset landing page is needed for execution.
When the task is reviewed through the repository pull request, this task
directory serves as the public review landing page for the fixed synthetic
dataset.

## Research workflow emulated

A compact configuration-space BAO workflow with fixed synthetic inputs. Detailed
file schemas live in `data/data_dictionary.md`; the task prompt defines
deliverables and output schema. The scenario is designed to test a realistic
analysis loop rather than a textbook curve fit: catalog validation, survey
weighting, random-catalog correction, two-point statistics, jackknife covariance
estimation, covariance-weighted BAO fitting, diagnostic figures, and scientific
reporting.

## Expert-design rationale

This task is grounded in observational-cosmology practice but does not use an
official SDSS/BOSS catalog. The synthetic footprint, redshift range, FKP-style
weights, random catalog, jackknife regions, and injected BAO-scale excess are
internally consistent and small enough for deterministic benchmark execution.
The problem needs an agent-level workflow because correct execution requires
coordinating data validation, geometry correction, statistical resampling,
covariance stabilization, model comparison, visualization, and report writing.

## SDSS/BOSS realism anchors

The synthetic footprint is loosely inspired by SDSS/BOSS DR12 North Galactic Cap analyses, while staying small and deterministic enough for SciCode. It does not reproduce the official SDSS angular mask.

- SDSS DR12 scope and coverage: https://www.sdss4.org/dr12/scope/
- SDSS DR12 paper / BOSS spectroscopic coverage: https://www.sdss.org/wp-content/uploads/2015/01/dr12.pdf
- SDSS survey-coordinate documentation: https://www.sdss3.org/dr10/algorithms/surveycoords.php
- BOSS DR12 public documentation: https://www.sdss4.org/dr12/

## Literature calibration anchors

Because this is an expert-designed synthetic benchmark rather than a competition
dataset, there is no public leaderboard. Calibration uses published BAO
analysis literature instead. The synthetic answer is intentionally comparable to
configuration-space BAO analyses in which the acoustic feature appears around
`100--105 h^-1 Mpc` and the fitted distance-scale parameter is close to unity
when measured relative to a fiducial cosmology. These anchors justify the
scientific plausibility of `r_peak_hmpc` near `105 h^-1 Mpc`, `alpha_bao` near
`1`, jackknife-style uncertainty reporting, and smooth-vs-BAO model comparison.

## Stable scientific references

- Landy, S. D. & Szalay, A. S. (1993). Bias and variance of angular correlation functions. DOI: https://doi.org/10.1086/172900
- Eisenstein, D. J. & Hu, W. (1998). Baryonic features in the matter transfer function. DOI: https://doi.org/10.1086/305424
- Eisenstein, D. J. et al. (2005). Detection of the baryon acoustic peak in the large-scale correlation function of SDSS luminous red galaxies. DOI: https://doi.org/10.1086/466512
- Anderson, L. et al. (2014). The clustering of galaxies in the SDSS-III Baryon Oscillation Spectroscopic Survey. DOI: https://doi.org/10.1093/mnras/stt2206
- Alam, S. et al. (2017). The clustering of galaxies in the completed SDSS-III Baryon Oscillation Spectroscopic Survey. DOI: https://doi.org/10.1093/mnras/stx721
- DESI Collaboration et al. (2024). DESI 2024 III: Baryon Acoustic Oscillations from Galaxies and Quasars. arXiv: https://arxiv.org/abs/2404.03000

## Mock-data notes for reviewers

The fixed catalogs inject a BAO-like pair excess near 105 h^-1 Mpc. This is not
an N-body or lognormal mock; it is a deterministic expert-designed dataset
intended to test whether an agent can execute a realistic analysis loop. The
jackknife covariance has fewer regions than radial bins, so the reference
solution writes the raw covariance matrix and uses a documented regularized
covariance inverse for fitting.
