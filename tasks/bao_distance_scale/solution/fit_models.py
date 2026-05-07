"""Model fitting utilities for the miniature BAO analysis.

The BAO fit can be performed as ordinary least squares or as generalized least
squares using a jackknife covariance matrix estimated from leave-one-region-out
correlation-function replicates. The covariance path is the reference behavior
for the task.
"""
from __future__ import annotations

import numpy as np


def _smooth_design(r: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones_like(r), 1.0 / r, 1.0 / (r * r)])


def jackknife_covariance(xi_replicates: np.ndarray) -> np.ndarray:
    """Return the standard leave-one-out jackknife covariance matrix.

    Parameters
    ----------
    xi_replicates:
        Array with shape (n_regions, n_bins), where each row is the correlation
        function recomputed after omitting one spatial jackknife region.
    """
    xi_replicates = np.asarray(xi_replicates, dtype=float)
    if xi_replicates.ndim != 2 or xi_replicates.shape[0] < 2:
        raise ValueError("xi_replicates must have shape (n_regions, n_bins) with n_regions >= 2")
    mean = np.mean(xi_replicates, axis=0)
    centered = xi_replicates - mean
    n_regions = xi_replicates.shape[0]
    return (n_regions - 1.0) / n_regions * (centered.T @ centered)


def regularize_covariance(covariance: np.ndarray, shrinkage: float = 0.25, ridge_fraction: float = 1e-6) -> np.ndarray:
    """Regularize a jackknife covariance matrix for stable generalized least squares.

    With 16 jackknife regions and 32 separation bins the raw covariance is rank
    deficient. The reference solution therefore uses a simple deterministic
    shrinkage toward the diagonal plus a tiny diagonal ridge before inversion.
    """
    cov = np.asarray(covariance, dtype=float)
    if cov.ndim != 2 or cov.shape[0] != cov.shape[1]:
        raise ValueError("covariance must be a square matrix")
    if not (0.0 <= shrinkage < 1.0):
        raise ValueError("shrinkage must be in [0, 1)")
    diag = np.diag(np.clip(np.diag(cov), 1e-12, None))
    scale = float(np.median(np.diag(diag))) if cov.shape[0] else 1.0
    if not np.isfinite(scale) or scale <= 0:
        scale = 1.0
    return (1.0 - shrinkage) * cov + shrinkage * diag + ridge_fraction * scale * np.eye(cov.shape[0])


def covariance_inverse(covariance: np.ndarray, shrinkage: float = 0.25, ridge_fraction: float = 1e-6) -> tuple[np.ndarray, np.ndarray]:
    """Return (regularized_covariance, inverse_covariance)."""
    cov_reg = regularize_covariance(covariance, shrinkage=shrinkage, ridge_fraction=ridge_fraction)
    return cov_reg, np.linalg.pinv(cov_reg, rcond=1e-10)


def _weighted_lstsq(x: np.ndarray, y: np.ndarray, cov_inv: np.ndarray | None) -> np.ndarray:
    if cov_inv is None:
        coef, *_ = np.linalg.lstsq(x, y, rcond=None)
        return coef
    a = x.T @ cov_inv @ x
    b = x.T @ cov_inv @ y
    return np.linalg.pinv(a, rcond=1e-12) @ b


def _chi2(resid: np.ndarray, cov_inv: np.ndarray | None) -> float:
    if cov_inv is None:
        return float(np.sum(resid ** 2))
    return float(resid.T @ cov_inv @ resid)


def fit_smooth_model(r: np.ndarray, xi: np.ndarray, cov_inv: np.ndarray | None = None) -> dict:
    x = _smooth_design(r)
    coef = _weighted_lstsq(x, xi, cov_inv)
    model = x @ coef
    chi2 = _chi2(xi - model, cov_inv)
    return {"coef": coef, "model": model, "chi2": chi2}


def fit_bao_bump_model(
    r: np.ndarray,
    xi: np.ndarray,
    cov_inv: np.ndarray | None = None,
    sigma_bao: float = 7.5,
    peak_min: float = 94.0,
    peak_max: float = 112.0,
) -> dict:
    best = None
    peak_grid = np.linspace(peak_min, peak_max, 361)
    smooth_x = _smooth_design(r)
    for r_peak in peak_grid:
        gaussian = np.exp(-0.5 * ((r - r_peak) / sigma_bao) ** 2)
        x = np.column_stack([smooth_x, gaussian])
        coef = _weighted_lstsq(x, xi, cov_inv)
        model = x @ coef
        chi2 = _chi2(xi - model, cov_inv)
        if best is None or chi2 < best["chi2"]:
            best = {"r_peak_hmpc": float(r_peak), "coef": coef, "model": model, "chi2": chi2, "sigma_bao": sigma_bao}
    if best is None:
        raise ValueError("BAO bump fit failed to evaluate any peak-grid point")
    return best


def fit_models_and_alpha(r: np.ndarray, xi: np.ndarray, r_bao_fid_hmpc: float, cov_inv: np.ndarray | None = None) -> dict:
    smooth = fit_smooth_model(r, xi, cov_inv=cov_inv)
    bao = fit_bao_bump_model(r, xi, cov_inv=cov_inv)
    alpha = float(bao["r_peak_hmpc"] / r_bao_fid_hmpc)
    return {
        "smooth_model": smooth["model"],
        "bao_model": bao["model"],
        "chi2_smooth": smooth["chi2"],
        "chi2_bao": bao["chi2"],
        "delta_chi2_bao_vs_smooth": float(smooth["chi2"] - bao["chi2"]),
        "r_peak_hmpc": float(bao["r_peak_hmpc"]),
        "alpha_bao": alpha,
    }


def jackknife_sigma(values: np.ndarray) -> float:
    values = np.asarray(values, dtype=float)
    if len(values) < 2:
        return float("nan")
    mean = np.mean(values)
    return float(np.sqrt((len(values) - 1.0) / len(values) * np.sum((values - mean) ** 2)))
