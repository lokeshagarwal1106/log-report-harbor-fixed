"""Plotting helpers for the miniature BAO task."""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def make_sky_plot(galaxies: pd.DataFrame, randoms: pd.DataFrame, regions: pd.DataFrame, out_path: Path) -> None:
    plt.figure(figsize=(8.0, 5.5))
    if len(randoms) > 6000:
        rng = np.random.default_rng(123)
        idx = rng.choice(len(randoms), size=6000, replace=False)
        rplot = randoms.iloc[idx]
    else:
        rplot = randoms
    plt.scatter(rplot["ra_deg"], rplot["dec_deg"], s=2, alpha=0.22, label="random catalog sample")
    plt.scatter(galaxies["ra_deg"], galaxies["dec_deg"], s=4, alpha=0.55, label="galaxies")
    for _, row in regions.iterrows():
        xs = [row.ra_min_deg, row.ra_max_deg, row.ra_max_deg, row.ra_min_deg, row.ra_min_deg]
        ys = [row.dec_min_deg, row.dec_min_deg, row.dec_max_deg, row.dec_max_deg, row.dec_min_deg]
        plt.plot(xs, ys, linewidth=0.45, alpha=0.45)
    plt.gca().invert_xaxis()
    plt.xlabel("Right ascension (deg)")
    plt.ylabel("Declination (deg)")
    plt.title("SDSS/BOSS-like NGC mock footprint and jackknife regions")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(out_path, dpi=170)
    plt.close()


def make_correlation_plot(r: np.ndarray, xi: np.ndarray, xi_err: np.ndarray, out_path: Path) -> None:
    plt.figure(figsize=(7.5, 5.2))
    plt.axvspan(90.0, 110.0, alpha=0.15, label="BAO-scale window")
    plt.errorbar(r, xi, yerr=xi_err, fmt="o-", linewidth=1.1, markersize=4, capsize=2.5, label="Landy-Szalay xi(r) with jackknife errors")
    plt.axhline(0.0, linewidth=0.8)
    plt.xlabel("Separation r (h$^{-1}$ Mpc)")
    plt.ylabel(r"$\xi(r)$")
    plt.title("Weighted isotropic two-point correlation function")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(out_path, dpi=170)
    plt.close()


def make_bao_fit_plot(r: np.ndarray, xi: np.ndarray, xi_err: np.ndarray, smooth_model: np.ndarray, bao_model: np.ndarray, r_peak: float, out_path: Path) -> None:
    plt.figure(figsize=(7.5, 5.2))
    plt.errorbar(r, xi, yerr=xi_err, fmt="o", markersize=4, capsize=2.5, label="Measured xi(r) ± jackknife")
    plt.plot(r, smooth_model, "--", label="Smooth-only model")
    plt.plot(r, bao_model, "-", label="Smooth + BAO-bump model")
    plt.axvline(r_peak, linestyle=":", label=f"Fitted peak = {r_peak:.1f} h$^{{-1}}$ Mpc")
    plt.xlabel("Separation r (h$^{-1}$ Mpc)")
    plt.ylabel(r"$\xi(r)$")
    plt.title("BAO peak fit with jackknife error bars")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(out_path, dpi=170)
    plt.close()


def make_jackknife_plot(alpha_values: np.ndarray, alpha_central: float, out_path: Path) -> None:
    plt.figure(figsize=(7.5, 5.2))
    x = np.arange(len(alpha_values))
    plt.plot(x, alpha_values, "o-", label="leave-one-region-out alpha")
    plt.axhline(alpha_central, linestyle="--", label=f"central alpha = {alpha_central:.3f}")
    plt.xlabel("Jackknife region omitted")
    plt.ylabel(r"$\alpha_{BAO}$")
    plt.title("Jackknife distribution of BAO distance-scale estimates")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(out_path, dpi=170)
    plt.close()
