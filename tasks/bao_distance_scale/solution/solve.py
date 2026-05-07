#!/usr/bin/env python3
"""Reference solution for mini_bao_distance_scale.

The oracle runs this script to produce /home/agent/results/{code, figures,
report.md, answer.json}. It is deterministic and validates the input catalogs.
"""
from __future__ import annotations

import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
import sys
from pathlib import Path

import numpy as np
import pandas as pd

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from bao_utils import (
    apply_quality_cuts,
    combined_galaxy_weight,
    ensure_results_tree,
    load_and_validate_catalogs,
    radec_z_to_xyz,
    random_weight,
    weighted_effective_redshift,
)
from fit_models import covariance_inverse, fit_models_and_alpha, jackknife_covariance, jackknife_sigma
from pair_counts import estimate_xi
from plotting import make_bao_fit_plot, make_correlation_plot, make_jackknife_plot, make_sky_plot


def default_data_dir() -> Path:
    env = os.environ.get("SCI_DATA_DIR")
    if env:
        return Path(env)
    for candidate in [
        Path("/home/agent/data"),
        THIS_DIR.parent / "data",
        THIS_DIR.parent / "environment" / "data",
    ]:
        if candidate.exists():
            return candidate
    return THIS_DIR.parent / "data"


def default_results_dir() -> Path:
    env = os.environ.get("SCI_RESULTS_DIR")
    if env:
        return Path(env)
    return Path("/home/agent/results")


def copy_code_to_results(out_dir: Path) -> None:
    code_dir = out_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    for name in ["solve.py", "bao_utils.py", "pair_counts.py", "fit_models.py", "plotting.py"]:
        src = THIS_DIR / name
        if src.exists():
            shutil.copy2(src, code_dir / name)


def compute_correlation_outputs(galaxies: pd.DataFrame, randoms: pd.DataFrame, cosmo: dict, bins: np.ndarray, cov_inv: np.ndarray | None = None) -> dict:
    gal_w = combined_galaxy_weight(galaxies)
    rand_w = random_weight(randoms)
    gal_xyz = radec_z_to_xyz(galaxies["ra_deg"], galaxies["dec_deg"], galaxies["z"], cosmo)
    rand_xyz = radec_z_to_xyz(randoms["ra_deg"], randoms["dec_deg"], randoms["z"], cosmo)
    counts = estimate_xi(gal_xyz, gal_w, rand_xyz, rand_w, bins)
    centers = 0.5 * (bins[:-1] + bins[1:])
    fits = fit_models_and_alpha(centers, counts["xi"], cosmo["r_bao_fid_hmpc"], cov_inv=cov_inv)
    bao_window = (centers >= 90.0) & (centers <= 110.0)
    return {
        "centers": centers,
        "counts": counts,
        "fits": fits,
        "gal_w": gal_w,
        "rand_w": rand_w,
        "weighted_dd_pairs_90_110_hmpc": float(np.sum(counts["dd_raw"][bao_window])),
        "xi_at_105_hmpc": float(np.interp(105.0, centers, counts["xi"])),
    }


def compute_jackknife_summary(
    galaxies: pd.DataFrame,
    randoms: pd.DataFrame,
    cosmo: dict,
    bins: np.ndarray,
    cov_inv: np.ndarray | None = None,
) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    regions = sorted(set(galaxies["region_id"].astype(int)).intersection(set(randoms["region_id"].astype(int))))
    centers = 0.5 * (bins[:-1] + bins[1:])

    def one_region(region_id: int) -> tuple[dict, np.ndarray]:
        g_sub = galaxies.loc[galaxies["region_id"].astype(int) != region_id].reset_index(drop=True)
        r_sub = randoms.loc[randoms["region_id"].astype(int) != region_id].reset_index(drop=True)
        result = compute_correlation_outputs(g_sub, r_sub, cosmo, bins, cov_inv=cov_inv)
        xi_rep = result["counts"]["xi"]
        row = {
            "omitted_region_id": int(region_id),
            "alpha_bao": float(result["fits"]["alpha_bao"]),
            "r_peak_hmpc": float(result["fits"]["r_peak_hmpc"]),
            "xi_at_105_hmpc": float(np.interp(105.0, centers, xi_rep)),
        }
        return row, xi_rep

    # cKDTree.count_neighbors is implemented in C and benefits from modest
    # thread-level parallelism. Keeping the worker count capped avoids oversubscription
    # in the Harbor container while making the covariance calculation faster.
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(regions)))) as pool:
        outputs = list(pool.map(one_region, regions))

    rows = [row for row, _ in outputs]
    xi_reps = np.vstack([xi for _, xi in outputs])
    xi_mean = np.mean(xi_reps, axis=0)
    n = xi_reps.shape[0]
    xi_err = np.sqrt((n - 1.0) / n * np.sum((xi_reps - xi_mean) ** 2, axis=0))
    return pd.DataFrame(rows), xi_reps, xi_err


def build_jackknife_fit_table(
    region_ids: np.ndarray,
    centers: np.ndarray,
    xi_reps: np.ndarray,
    cosmo: dict,
    cov_inv: np.ndarray,
) -> pd.DataFrame:
    rows = []
    for region_id, xi_rep in zip(region_ids, xi_reps):
        fits = fit_models_and_alpha(centers, xi_rep, cosmo["r_bao_fid_hmpc"], cov_inv=cov_inv)
        rows.append(
            {
                "omitted_region_id": int(region_id),
                "alpha_bao": float(fits["alpha_bao"]),
                "r_peak_hmpc": float(fits["r_peak_hmpc"]),
                "xi_at_105_hmpc": float(np.interp(105.0, centers, xi_rep)),
            }
        )
    return pd.DataFrame(rows)

def write_report(out_dir: Path, answer: dict) -> None:
    report = f"""# Mini-BAO Distance-Scale Inference from an SDSS/BOSS-like Mock NGC Galaxy Survey

## Context

This analysis is a compact, deterministic analogue of a galaxy-clustering baryon acoustic oscillation workflow. In a real spectroscopic survey, a cosmologist does not infer the BAO scale by looking at individual galaxies one at a time. The standard object of analysis is a summary statistic of the spatial galaxy distribution, commonly a two-point correlation function or a power spectrum. The use of random catalogs to control survey geometry follows the standard correlation-function logic associated with Landy and Szalay (1993), and the physical interpretation of the acoustic feature follows the BAO standard-ruler literature exemplified by Eisenstein et al. (2005). The BAO feature appears as a broad excess in galaxy clustering near the acoustic standard-ruler scale. This task uses a synthetic but larger SDSS/BOSS-like North Galactic Cap footprint so that the full workflow can be executed in a benchmark container while still resembling the analysis pattern a PhD student or postdoc would perform.

The input data are fixed synthetic mock catalogs rather than a production survey release. That choice is deliberate: it gives the benchmark deterministic, self-contained inputs and avoids requiring terabytes of survey products or a specialized clustering pipeline. Still, the catalogs include features that a researcher would expect in real analysis work: a broad NGC-like sky footprint, a CMASS-like redshift distribution, FKP-style weights, systematics weights, a random catalog sampling the same angular and radial selection function, spatial region labels for jackknife resampling, and deliberately invalid rows that must be removed before inference. The resulting problem is not a textbook curve-fitting exercise; it is an end-to-end data validation, survey correction, modeling, uncertainty, and reporting task.

## Data Validation

The pipeline first reads `galaxy_catalog.csv`, `random_catalog.csv`, `survey_regions.csv`, and `fiducial_cosmology.json`. It validates that all required columns are present and that all numeric columns can be parsed as finite values. The galaxy catalog must contain right ascension, declination, spectroscopic redshift, an FKP-style weight, a systematics weight, and a jackknife region label. The random catalog must contain the analogous angular coordinates, redshift, FKP-style weight, and region label. The validation step intentionally raises `ValueError` when required columns are missing or when numeric fields contain non-finite values. This is important because a malformed catalog can otherwise create apparently plausible but physically meaningless pair counts.

After schema validation, the analysis applies deterministic quality cuts. Valid objects must have right ascension in the physical range 0 to 360 degrees, declination between -90 and 90 degrees, redshift in the task's accepted interval 0.43 to 0.70, and positive weights. Galaxy weights are the product of the FKP-style inverse-variance weight and the multiplicative observational-systematics weight. Random weights use the FKP-style weight. After filtering, the analysis uses {answer['n_galaxies_used']} galaxies and {answer['n_randoms_used']} random points. The weighted effective redshift of the retained galaxy sample is z_eff = {answer['z_eff']:.6f}. These counts and the effective redshift are included in `answer.json` because they expose whether the agent performed the same validation and weighting steps as the reference solution.

## Methods

The main coordinate transformation converts each object's right ascension, declination, and redshift into a three-dimensional comoving Cartesian coordinate in units of h^-1 Mpc. The fiducial cosmology is the flat Lambda-CDM model specified in `fiducial_cosmology.json`. Comoving distance is computed by numerical integration of 1/E(z), where E(z) is determined by Omega_m and Omega_lambda. The conversion fixes the distance convention used by the pair-counting and BAO fit, avoiding hidden unit inconsistencies.

The pipeline estimates the isotropic two-point correlation function using the Landy-Szalay form, xi(r) = (DD - 2DR + RR) / RR, after normalizing the weighted galaxy-galaxy, galaxy-random, and random-random pair counts. This estimator is used here because it is a consensus choice for suppressing edge and selection-function bias in survey-like correlation measurements. The random catalog is essential. A galaxy-only histogram would confuse the survey footprint and redshift selection function with true clustering. The pair counts are accumulated in separation bins from 40 to 160 h^-1 Mpc. A KD-tree based implementation keeps the analysis tractable without changing the scientific definition of the estimator.

The reference solution then estimates the full jackknife covariance matrix of the binned correlation function from the leave-one-region-out xi(r) replicates. Because the number of jackknife regions is smaller than the number of radial bins, the covariance is deterministically regularized by shrinkage toward its diagonal before inversion. The smooth-only and BAO-bump models are fit with generalized least squares using this regularized covariance inverse, not by unweighted least squares. The smooth model is a low-order baseline a0 + a1/r + a2/r^2. The BAO model adds a localized Gaussian bump with a fixed width and a fitted peak location. This is intentionally simpler than a production cosmological likelihood, but it captures the scientific contrast needed in this benchmark: a smooth clustering background compared against a model that allows a localized acoustic feature. The fitted peak location is converted to the dimensionless distance-scale parameter alpha_bao = r_peak / 105.0, using the fiducial acoustic scale stated in the task.

## Results

The covariance-weighted central fit finds r_peak = {answer['r_peak_hmpc']:.3f} h^-1 Mpc and alpha_bao = {answer['alpha_bao']:.6f}. The interpolated correlation function value at 105 h^-1 Mpc is xi(105) = {answer['xi_at_105_hmpc']:.8f}. The weighted galaxy-galaxy pair contribution in the 90 to 110 h^-1 Mpc window is {answer['weighted_dd_pairs_90_110_hmpc']:.6f}. The covariance-weighted model-comparison statistic delta_chi2_bao_vs_smooth = {answer['delta_chi2_bao_vs_smooth']:.8f} is positive when the BAO-bump model improves the generalized chi-square relative to the smooth-only model. The trace of the raw jackknife covariance matrix is {answer['jackknife_cov_trace']:.8f}, and the covariance itself is written to `jackknife_covariance.csv`.

The updated task also reports jackknife error bars on the binned correlation function. The mean jackknife error across the BAO-scale bins from 90 to 110 h^-1 Mpc is {answer['mean_xi_jackknife_err_90_110_hmpc']:.8f}. The `correlation_function.csv` file contains both the central xi(r) estimate and the jackknife error for each separation bin. The `jackknife_correlation.csv` table stores the 16 leave-one-region-out xi(r) replicates used to construct the raw covariance matrix and the plotted error bars. The four figures summarize the workflow. `sky_coverage.png` shows the larger NGC-like galaxy and random angular footprint together with jackknife regions. `correlation_function.png` shows the measured weighted correlation function with jackknife error bars and highlights the BAO-scale window. `bao_fit.png` overlays the measured xi(r), the smooth-only model, and the smooth-plus-bump model, again showing the binned jackknife uncertainties. `jackknife_alpha.png` shows the variation in fitted alpha when different spatial regions are omitted.

## Uncertainty

Uncertainty is estimated using spatial jackknife resampling over the region labels. For each jackknife replicate, one region is omitted from both the galaxy and random catalogs, the correlation function is recomputed, and the BAO peak fit is repeated. The resulting leave-one-region-out alpha values are summarized using the standard jackknife scale factor. The analysis uses {answer['n_jackknife_regions']} jackknife regions and obtains sigma_alpha_jackknife = {answer['sigma_alpha_jackknife']:.6f}. This uncertainty is not a production covariance matrix from hundreds or thousands of mocks, but it tests whether the agent recognizes that a single best-fit peak location is insufficient for a scientific conclusion.

The binned xi(r) error bars are the square roots of the diagonal entries of the raw jackknife covariance matrix. For each separation bin, the pipeline takes the jackknife replicate values, subtracts their mean, applies the usual (N-1)/N jackknife prefactor, and stores the resulting standard error. The full matrix is retained because neighboring radial bins are correlated; using only independent error bars for the fit would be less realistic. Since the raw jackknife covariance is rank deficient in this compact benchmark, the fit uses a documented regularized covariance inverse while still reporting the raw covariance matrix. This makes the correlation-function figure more realistic than a noiseless line plot and makes the BAO fit closer to the workflow used in real survey analyses. A common weak solution would fit a peak without using the covariance structure; this task now penalizes that failure mode through programmatic, structural, and rubric checks.

## Limitations

This task deliberately avoids claiming that the synthetic result is a cosmological measurement. The data are generated to be physically plausible and internally consistent, but they are not drawn from a full N-body simulation, a lognormal density field, or a real SDSS sector mask. The BAO template is a simple smooth background plus Gaussian bump rather than a full theory correlation function convolved with survey window functions and corrected for nonlinear damping. The covariance treatment is jackknife-based rather than a large ensemble of mocks. The random catalog is much smaller than a production random catalog relative to the galaxy sample, although it is large enough for this benchmark. These limitations are acceptable because the goal is to evaluate end-to-end scientific execution, not to produce a publishable cosmological constraint.

A stronger follow-up task could fit anisotropic BAO parameters, estimate covariance from many independent mocks, compare configuration-space and Fourier-space estimators, or generate the mock catalogs from a documented lognormal density field. For the present benchmark, the correct conclusion is that the agent has completed a reproducible miniature BAO analysis on fixed synthetic mock catalogs: it validated data, corrected selection effects with randoms, measured a weighted two-point statistic, fit a BAO-scale feature, quantified uncertainty in both the fitted distance scale and binned xi(r), created diagnostic figures, and reported the numerical inference in a machine-checkable form.
"""
    (out_dir / "report.md").write_text(report, encoding="utf-8")


def main() -> None:
    data_dir = default_data_dir()
    out_dir = default_results_dir()
    ensure_results_tree(out_dir)

    galaxies_raw, randoms_raw, regions, cosmo = load_and_validate_catalogs(data_dir)
    galaxies, randoms = apply_quality_cuts(galaxies_raw, randoms_raw)

    bins = np.linspace(40.0, 160.0, 33)
    corr = compute_correlation_outputs(galaxies, randoms, cosmo, bins)
    centers = corr["centers"]
    xi = corr["counts"]["xi"]

    # Estimate the full bin-to-bin jackknife covariance from leave-one-region-out
    # correlation-function replicates. The central smooth and BAO models are then
    # fit with generalized least squares using a regularized covariance inverse.
    jk_uncov, xi_reps, xi_err = compute_jackknife_summary(galaxies, randoms, cosmo, bins)
    xi_cov = jackknife_covariance(xi_reps)
    xi_cov_reg, xi_cov_inv = covariance_inverse(xi_cov, shrinkage=0.25, ridge_fraction=1e-6)

    fits = fit_models_and_alpha(centers, xi, cosmo["r_bao_fid_hmpc"], cov_inv=xi_cov_inv)
    corr["fits"] = fits
    jk = build_jackknife_fit_table(jk_uncov["omitted_region_id"].to_numpy(int), centers, xi_reps, cosmo, xi_cov_inv)
    sigma_alpha = jackknife_sigma(jk["alpha_bao"].to_numpy(float))
    bao_window = (centers >= 90.0) & (centers <= 110.0)

    answer = {
        "n_galaxies_used": int(len(galaxies)),
        "n_randoms_used": int(len(randoms)),
        "z_eff": float(weighted_effective_redshift(galaxies, corr["gal_w"])),
        "r_peak_hmpc": float(fits["r_peak_hmpc"]),
        "alpha_bao": float(fits["alpha_bao"]),
        "sigma_alpha_jackknife": float(sigma_alpha),
        "delta_chi2_bao_vs_smooth": float(fits["delta_chi2_bao_vs_smooth"]),
        "xi_at_105_hmpc": float(corr["xi_at_105_hmpc"]),
        "mean_xi_jackknife_err_90_110_hmpc": float(np.mean(xi_err[bao_window])),
        "jackknife_cov_trace": float(np.trace(xi_cov)),
        "n_jackknife_regions": int(len(jk)),
        "weighted_dd_pairs_90_110_hmpc": float(corr["weighted_dd_pairs_90_110_hmpc"]),
    }

    pd.DataFrame({
        "r_hmpc": centers,
        "xi": xi,
        "xi_jackknife_err": xi_err,
        "dd_weighted_raw": corr["counts"]["dd_raw"],
        "dr_weighted_raw": corr["counts"]["dr_raw"],
        "rr_weighted_raw": corr["counts"]["rr_raw"],
    }).to_csv(out_dir / "correlation_function.csv", index=False)
    pd.DataFrame({
        "r_hmpc": centers,
        "xi": xi,
        "xi_jackknife_err": xi_err,
        "smooth_model": fits["smooth_model"],
        "bao_model": fits["bao_model"],
    }).to_csv(out_dir / "bao_fit_curve.csv", index=False)
    jk.to_csv(out_dir / "jackknife_alpha.csv", index=False)
    pd.DataFrame(xi_reps, columns=[f"xi_bin_{i:02d}" for i in range(xi_reps.shape[1])]).assign(
        omitted_region_id=jk["omitted_region_id"].to_numpy(int)
    ).to_csv(out_dir / "jackknife_correlation.csv", index=False)
    cov_labels = [f"bin_{i:02d}" for i in range(xi_cov.shape[0])]
    pd.DataFrame(xi_cov, index=cov_labels, columns=cov_labels).to_csv(out_dir / "jackknife_covariance.csv", index_label="bin_id")
    pd.DataFrame(xi_cov_reg, index=cov_labels, columns=cov_labels).to_csv(out_dir / "jackknife_covariance_regularized.csv", index_label="bin_id")

    fig_dir = out_dir / "figures"
    make_sky_plot(galaxies, randoms, regions, fig_dir / "sky_coverage.png")
    make_correlation_plot(centers, xi, xi_err, fig_dir / "correlation_function.png")
    make_bao_fit_plot(centers, xi, xi_err, fits["smooth_model"], fits["bao_model"], fits["r_peak_hmpc"], fig_dir / "bao_fit.png")
    make_jackknife_plot(jk["alpha_bao"].to_numpy(float), answer["alpha_bao"], fig_dir / "jackknife_alpha.png")

    write_report(out_dir, answer)
    copy_code_to_results(out_dir)
    with open(out_dir / "answer.json", "w", encoding="utf-8") as f:
        json.dump(answer, f, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()
