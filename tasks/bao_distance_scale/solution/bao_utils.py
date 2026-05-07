"""Utility functions for the mini BAO distance-scale reference solution."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.integrate import cumulative_trapezoid

GALAXY_REQUIRED = {"galaxy_id", "ra_deg", "dec_deg", "z", "w_fkp", "w_sys", "region_id"}
RANDOM_REQUIRED = {"random_id", "ra_deg", "dec_deg", "z", "w_fkp", "region_id"}
Z_MIN, Z_MAX = 0.43, 0.70


def load_cosmology(data_dir: Path) -> dict:
    with open(data_dir / "fiducial_cosmology.json", "r", encoding="utf-8") as f:
        return json.load(f)


def _require_columns(df: pd.DataFrame, required: set[str], name: str) -> None:
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"{name} is missing required columns: {missing}")


def _require_numeric_finite(df: pd.DataFrame, cols: list[str], name: str) -> None:
    for col in cols:
        values = pd.to_numeric(df[col], errors="coerce")
        if not np.isfinite(values.to_numpy()).all():
            raise ValueError(f"{name}.{col} contains non-finite or non-numeric values")


def load_and_validate_catalogs(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    galaxy_path = data_dir / "galaxy_catalog.csv"
    random_path = data_dir / "random_catalog.csv"
    regions_path = data_dir / "survey_regions.csv"
    if not galaxy_path.exists() or not random_path.exists() or not regions_path.exists():
        raise ValueError("Expected galaxy_catalog.csv, random_catalog.csv, and survey_regions.csv in data directory")

    galaxies = pd.read_csv(galaxy_path)
    randoms = pd.read_csv(random_path)
    regions = pd.read_csv(regions_path)
    cosmo = load_cosmology(data_dir)

    _require_columns(galaxies, GALAXY_REQUIRED, "galaxy_catalog.csv")
    _require_columns(randoms, RANDOM_REQUIRED, "random_catalog.csv")
    _require_columns(regions, {"region_id", "ra_min_deg", "ra_max_deg", "dec_min_deg", "dec_max_deg"}, "survey_regions.csv")

    _require_numeric_finite(galaxies, ["ra_deg", "dec_deg", "z", "w_fkp", "w_sys", "region_id"], "galaxy_catalog.csv")
    _require_numeric_finite(randoms, ["ra_deg", "dec_deg", "z", "w_fkp", "region_id"], "random_catalog.csv")
    _require_numeric_finite(regions, ["region_id", "ra_min_deg", "ra_max_deg", "dec_min_deg", "dec_max_deg"], "survey_regions.csv")

    return galaxies, randoms, regions, cosmo


def apply_quality_cuts(galaxies: pd.DataFrame, randoms: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    g = galaxies.copy()
    r = randoms.copy()

    g_mask = (
        g["ra_deg"].between(0.0, 360.0)
        & g["dec_deg"].between(-90.0, 90.0)
        & g["z"].between(Z_MIN, Z_MAX)
        & (g["w_fkp"] > 0.0)
        & (g["w_sys"] > 0.0)
    )
    r_mask = (
        r["ra_deg"].between(0.0, 360.0)
        & r["dec_deg"].between(-90.0, 90.0)
        & r["z"].between(Z_MIN, Z_MAX)
        & (r["w_fkp"] > 0.0)
    )
    g = g.loc[g_mask].reset_index(drop=True)
    r = r.loc[r_mask].reset_index(drop=True)
    if len(g) < 100 or len(r) < 100:
        raise ValueError("Too few valid galaxies or randoms after quality cuts")
    return g, r


def comoving_distance_hmpc(z: np.ndarray, cosmo: dict) -> np.ndarray:
    z = np.asarray(z, dtype=float)
    if np.any(z < 0):
        raise ValueError("Redshifts must be non-negative")
    z_grid = np.linspace(0.0, max(1.0, float(np.max(z)) + 0.05), 4096)
    inv_e = 1.0 / np.sqrt(cosmo["Omega_m"] * (1.0 + z_grid) ** 3 + cosmo["Omega_lambda"])
    dc_mpc = cosmo["c_km_s"] / cosmo["H0_km_s_Mpc"] * cumulative_trapezoid(inv_e, z_grid, initial=0.0)
    h = cosmo["H0_km_s_Mpc"] / 100.0
    return np.interp(z, z_grid, dc_mpc * h)


def radec_z_to_xyz(ra_deg: np.ndarray, dec_deg: np.ndarray, z: np.ndarray, cosmo: dict) -> np.ndarray:
    r = comoving_distance_hmpc(np.asarray(z, dtype=float), cosmo)
    ra = np.deg2rad(np.asarray(ra_deg, dtype=float))
    dec = np.deg2rad(np.asarray(dec_deg, dtype=float))
    return np.column_stack([
        r * np.cos(dec) * np.cos(ra),
        r * np.cos(dec) * np.sin(ra),
        r * np.sin(dec),
    ])


def combined_galaxy_weight(galaxies: pd.DataFrame) -> np.ndarray:
    return (galaxies["w_fkp"].to_numpy(float) * galaxies["w_sys"].to_numpy(float)).astype(float)


def random_weight(randoms: pd.DataFrame) -> np.ndarray:
    return randoms["w_fkp"].to_numpy(float).astype(float)


def weighted_effective_redshift(galaxies: pd.DataFrame, weights: np.ndarray) -> float:
    return float(np.average(galaxies["z"].to_numpy(float), weights=weights))


def ensure_results_tree(out_dir: Path) -> None:
    (out_dir / "code").mkdir(parents=True, exist_ok=True)
    (out_dir / "figures").mkdir(parents=True, exist_ok=True)
