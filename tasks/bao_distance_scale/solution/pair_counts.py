"""Weighted pair-counting and correlation-function utilities."""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree


def _auto_norm(weights: np.ndarray) -> float:
    sw = float(np.sum(weights))
    sw2 = float(np.sum(weights * weights))
    return max((sw * sw - sw2) / 2.0, 1e-30)


def _cross_norm(w1: np.ndarray, w2: np.ndarray) -> float:
    return max(float(np.sum(w1) * np.sum(w2)), 1e-30)


def weighted_auto_pair_counts(xyz: np.ndarray, weights: np.ndarray, bins: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Weighted auto-pair histogram using cKDTree.count_neighbors.

    count_neighbors(tree, tree, bins, cumulative=False) returns one shell for
    distances <= bins[0] and then one shell between each pair of bin edges. For
    auto-counts it double-counts i,j and j,i, so the requested science bins are
    counts[1:] / 2. This avoids materializing all pairs and is much faster for
    the jackknife covariance calculation.
    """
    tree = cKDTree(xyz)
    counts = tree.count_neighbors(tree, bins, weights=(weights, weights), cumulative=False)
    raw = np.asarray(counts[1:], dtype=float) / 2.0
    normed = raw / _auto_norm(weights)
    return raw, normed.astype(float)


def weighted_cross_pair_counts(xyz1: np.ndarray, w1: np.ndarray, xyz2: np.ndarray, w2: np.ndarray, bins: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Weighted cross-pair histogram using cKDTree.count_neighbors."""
    tree1 = cKDTree(xyz1)
    tree2 = cKDTree(xyz2)
    counts = tree1.count_neighbors(tree2, bins, weights=(w1, w2), cumulative=False)
    raw = np.asarray(counts[1:], dtype=float)
    normed = raw / _cross_norm(w1, w2)
    return raw, normed.astype(float)


def landy_szalay_xi(dd_norm: np.ndarray, dr_norm: np.ndarray, rr_norm: np.ndarray) -> np.ndarray:
    safe_rr = np.where(rr_norm > 1e-30, rr_norm, np.nan)
    xi = (dd_norm - 2.0 * dr_norm + rr_norm) / safe_rr
    return np.nan_to_num(xi, nan=0.0, posinf=0.0, neginf=0.0)


def estimate_xi(gal_xyz: np.ndarray, gal_w: np.ndarray, rand_xyz: np.ndarray, rand_w: np.ndarray, bins: np.ndarray) -> dict:
    dd_raw, dd_norm = weighted_auto_pair_counts(gal_xyz, gal_w, bins)
    dr_raw, dr_norm = weighted_cross_pair_counts(gal_xyz, gal_w, rand_xyz, rand_w, bins)
    rr_raw, rr_norm = weighted_auto_pair_counts(rand_xyz, rand_w, bins)
    xi = landy_szalay_xi(dd_norm, dr_norm, rr_norm)
    return {
        "dd_raw": dd_raw,
        "dr_raw": dr_raw,
        "rr_raw": rr_raw,
        "dd_norm": dd_norm,
        "dr_norm": dr_norm,
        "rr_norm": rr_norm,
        "xi": xi,
    }
