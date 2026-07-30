from __future__ import annotations

from dataclasses import dataclass
import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True)
class Structure:
    cell: np.ndarray
    species: tuple[str, ...]
    cart: np.ndarray
    site_values: np.ndarray

    def __post_init__(self):
        cell = np.asarray(self.cell, dtype=float)
        cart = np.asarray(self.cart, dtype=float)
        values = np.asarray(self.site_values, dtype=float)
        if cell.shape != (3, 3) or abs(np.linalg.det(cell)) < 1e-9:
            raise ValueError("cell must be a finite nonsingular 3x3 row matrix")
        if cart.shape != (len(self.species), 3) or values.shape != (len(self.species),):
            raise ValueError("site arrays do not match species")
        if not np.isfinite(cell).all() or not np.isfinite(cart).all() or not np.isfinite(values).all():
            raise ValueError("non-finite structure data")


def minimum_image(delta_cart: np.ndarray, cell: np.ndarray) -> np.ndarray:
    """Return periodic displacements for a row-vector cell convention."""
    delta_cart = np.asarray(delta_cart, dtype=float)
    original_shape = delta_cart.shape
    flat = delta_cart.reshape(-1, 3)
    fractional = np.linalg.solve(np.asarray(cell, dtype=float).T, flat.T).T
    fractional -= np.rint(fractional)
    return (fractional @ cell).reshape(original_shape)


def coordination_signature(structure: Structure, cutoff: float) -> np.ndarray:
    n = len(structure.species)
    result = np.zeros(n, dtype=int)
    for i in range(n):
        delta = structure.cart - structure.cart[i]
        distances = np.linalg.norm(minimum_image(delta, structure.cell), axis=1)
        result[i] = int(np.count_nonzero((distances > 1e-10) & (distances < cutoff)))
    return result


def register(reference: Structure, candidate: Structure, tolerance: float, cutoff: float) -> dict:
    if len(reference.species) != len(candidate.species):
        return {"matched": False, "reason": "site_count", "mapping": None}
    delta = candidate.cart[None, :, :] - reference.cart[:, None, :]
    mismatch = np.not_equal(
        np.asarray(reference.species, dtype=object)[:, None],
        np.asarray(candidate.species, dtype=object)[None, :],
    )
    best = None
    for i, j in zip(*np.where(~mismatch)):
        wrapped = minimum_image(delta - delta[i, j], reference.cell)
        cost = np.linalg.norm(wrapped, axis=2)
        cost[mismatch] = 1e6
        rows, cols = linear_sum_assignment(cost)
        residuals = cost[rows, cols]
        trial = (float(np.max(residuals)), rows, cols, residuals)
        if best is None or trial[0] < best[0]:
            best = trial
    assert best is not None
    _, rows, cols, residuals = best
    matched = bool(np.max(residuals) <= tolerance)
    if not matched:
        return {
            "matched": False,
            "reason": "periodic_residual",
            "mapping": None,
            "max_residual": float(np.max(residuals)),
        }
    ref_cn = coordination_signature(reference, cutoff)
    cand_cn = coordination_signature(candidate, cutoff)
    mapping = cols[np.argsort(rows)]
    return {
        "matched": True,
        "reason": "ok",
        "mapping": mapping.astype(int).tolist(),
        "rms_residual": float(np.sqrt(np.mean(residuals**2))),
        "max_residual": float(np.max(residuals)),
        "coordination_preserved": bool(np.array_equal(ref_cn, cand_cn[mapping])),
        "transferred_value_checksum": float(np.dot(candidate.site_values[mapping], np.arange(1, len(mapping) + 1))),
    }


def audit_case(reference: Structure, candidate: Structure, tolerance: float, cutoff: float) -> dict:
    forward = register(reference, candidate, tolerance, cutoff)
    reverse = register(candidate, reference, tolerance, cutoff)
    return {"forward": forward, "reverse": reverse}
