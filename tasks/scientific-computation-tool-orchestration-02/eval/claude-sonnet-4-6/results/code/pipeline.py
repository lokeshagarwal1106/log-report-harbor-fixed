#!/usr/bin/env python3
"""
Anisotropic perforated membrane eigenmode selection pipeline.

Usage
-----
    python pipeline.py --data-dir /home/agent/data --output-dir /path/to/output
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import meshio
import numpy as np
import scipy.optimize as opt
import scipy.sparse.linalg as spla
from skfem import MeshTri, Basis, FacetBasis, BilinearForm
from skfem.element import ElementTriP1


# ---------------------------------------------------------------------------
# Stage 1: Mesh generation
# ---------------------------------------------------------------------------

def generate_mesh(geo_file: Path, lc: float, output_path: Path) -> Path:
    """Call Gmsh to produce a 2-D mesh with prescribed element size lc."""
    cmd = [
        "gmsh", str(geo_file), "-2",
        "-setnumber", "lc", repr(lc),
        "-o", str(output_path),
        "-v", "0",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Gmsh failed (lc={lc}):\n{r.stderr}")
    return output_path


# ---------------------------------------------------------------------------
# Stage 2: Mesh reading and validation
# ---------------------------------------------------------------------------

def read_mesh(msh_path: Path):
    """
    Read a Gmsh .msh file with meshio.
    Returns (verts_2d, triangles, boundary_lines, surface_tags, boundary_tags).
    Filters triangles to physical tag 11 and lines to physical tag 21.
    """
    mesh = meshio.read(str(msh_path))
    verts = mesh.points[:, :2]  # drop z coordinate

    tag_key = next(
        (k for k in ("gmsh:physical", "tags") if k in mesh.cell_data), None
    )

    tris_list, tri_tags = [], []
    lines_list, line_tags = [], []

    for i, cb in enumerate(mesh.cells):
        tags_i = (
            mesh.cell_data[tag_key][i]
            if tag_key
            else np.zeros(len(cb.data), dtype=int)
        )
        if cb.type == "triangle":
            tris_list.append(cb.data)
            tri_tags.append(tags_i)
        elif cb.type == "line":
            lines_list.append(cb.data)
            line_tags.append(tags_i)

    if not tris_list:
        raise ValueError(f"No triangles in {msh_path}")

    all_tris = np.vstack(tris_list)
    all_ttags = np.concatenate(tri_tags)
    all_lines = np.vstack(lines_list) if lines_list else np.empty((0, 2), dtype=int)
    all_ltags = (
        np.concatenate(line_tags) if line_tags else np.empty(0, dtype=int)
    )

    # Use absolute value of tags: Gmsh 4.x stores reversed-orientation
    # curve elements with negative physical-group numbers.
    tris = all_tris[all_ttags == 11]
    blines = (all_lines[np.abs(all_ltags) == 21]
              if len(all_lines) else np.empty((0, 2), dtype=int))

    if len(tris) == 0:
        raise ValueError(f"No triangles with surface tag 11 in {msh_path}")
    if len(blines) == 0:
        raise ValueError(f"No boundary lines with tag 21 in {msh_path}")

    stags = sorted({int(t) for t in all_ttags})
    btags = sorted({abs(int(t)) for t in all_ltags}) if len(all_ltags) else []

    return verts, tris, blines, stags, btags


def reindex_mesh(verts, tris, blines):
    """Remove unused vertices; renumber consistently across tris and blines."""
    all_v = np.unique(
        np.concatenate([tris.ravel(), blines.ravel() if len(blines) else []])
    )
    map_ = np.empty(len(verts), dtype=np.intp)
    map_[all_v] = np.arange(len(all_v), dtype=np.intp)

    return verts[all_v], map_[tris], map_[blines] if len(blines) else blines


def fix_orientation(verts, tris):
    """Flip CW triangles to CCW; raise if any degenerate triangle remains."""
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    cross = (
        (v1[:, 0] - v0[:, 0]) * (v2[:, 1] - v0[:, 1])
        - (v1[:, 1] - v0[:, 1]) * (v2[:, 0] - v0[:, 0])
    )
    neg = cross < 0
    if np.any(neg):
        tris = tris.copy()
        tris[neg] = tris[neg][:, [0, 2, 1]]
        v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
        cross = (
            (v1[:, 0] - v0[:, 0]) * (v2[:, 1] - v0[:, 1])
            - (v1[:, 1] - v0[:, 1]) * (v2[:, 0] - v0[:, 0])
        )
    if np.any(cross <= 0):
        raise ValueError("Triangle orientation validation failed after fix attempt.")
    return tris


# ---------------------------------------------------------------------------
# Stage 3a: FE assembly
# ---------------------------------------------------------------------------

def build_fe_matrices(verts, tris, mat: dict):
    """
    Assemble global stiffness K = K_int + K_rob, Robin stiffness K_rob,
    consistent mass M, and return the scikit-fem Basis object.

    a(u,v) = ∫_Ω (∇v)ᵀ K_tensor ∇u dΩ + ∫_Ω foundation·vu dΩ
           + ∫_Γ robin_alpha·vu dΓ   (all boundary facets, tag 21)
    m(u,v) = ∫_Ω density·vu dΩ
    """
    Kt = np.array(mat["tensor"], dtype=float)     # 2×2 symmetric SPD
    fa = float(mat["foundation"])
    ra = float(mat["robin_alpha"])
    rho = float(mat["density"])

    mesh = MeshTri(verts.T, tris.T)
    elem = ElementTriP1()
    basis = Basis(mesh, elem)
    bfacets = mesh.boundary_facets()
    fbasis = FacetBasis(mesh, elem, facets=bfacets)

    @BilinearForm
    def _stiff(u, v, w):
        return (
            Kt[0, 0] * u.grad[0] * v.grad[0]
            + Kt[0, 1] * u.grad[1] * v.grad[0]
            + Kt[1, 0] * u.grad[0] * v.grad[1]
            + Kt[1, 1] * u.grad[1] * v.grad[1]
            + fa * u.value * v.value
        )

    @BilinearForm
    def _robin(u, v, w):
        return ra * u.value * v.value

    @BilinearForm
    def _mass(u, v, w):
        return rho * u.value * v.value

    K_int = _stiff.assemble(basis)
    K_rob = _robin.assemble(fbasis)
    K = K_int + K_rob
    M = _mass.assemble(basis)

    return K, K_rob, M, basis


def check_symmetric(A, label: str, tol: float = 1e-10):
    diff = abs(A - A.T).max()
    if diff > tol:
        raise ValueError(f"{label} is not symmetric: max|A-A^T| = {diff:.2e}")


# ---------------------------------------------------------------------------
# Stage 3b: Eigensolver
# ---------------------------------------------------------------------------

def solve_eigenproblem(K, M, ep: dict):
    """
    Compute the k smallest eigenvalues of K u = λ M u via ARPACK shift-invert.
    Deterministic starting vector; sorted ascending; sign fixed so the DOF
    with largest absolute value is positive.
    """
    k = ep["requested_modes"]
    sigma = float(ep["sigma"])
    tol = float(ep["tolerance"])
    maxiter = int(ep["max_iterations"])

    n = K.shape[0]
    v0 = np.ones(n)  # deterministic non-zero starting vector

    lam, vecs = spla.eigsh(
        K, k=k, M=M, sigma=sigma, tol=tol, maxiter=maxiter, v0=v0
    )

    idx = np.argsort(lam)
    lam, vecs = lam[idx], vecs[:, idx]

    for i in range(k):
        u = vecs[:, i]
        j = np.argmax(np.abs(u))
        if u[j] < 0:
            vecs[:, i] = -u

    return lam, vecs


def validate_eigenpairs(K, M, lam, vecs, rtol: float = 2e-7):
    """Check K u_i ≈ λ_i M u_i; raise if relative residual > rtol."""
    for i, li in enumerate(lam):
        u = vecs[:, i]
        Mu = M @ u
        r = K @ u - li * Mu
        rel = np.linalg.norm(r) / (abs(li) * np.linalg.norm(Mu) + 1e-300)
        if rel > rtol:
            raise ValueError(
                f"Mode {i}: eigenpair relative residual {rel:.3e} > {rtol:.1e}"
            )


# ---------------------------------------------------------------------------
# Probe grid and interpolation
# ---------------------------------------------------------------------------

def build_probe_mask(probe_grid, probe_bounds, hole_centers, hole_excl_radii):
    """
    Build the Cartesian probe grid and return (px, py, valid_mask).
    probe_bounds = [x_min, x_max, y_min, y_max].
    Excluded: points outside the domain rectangle or at distance ≤ exclusion
    radius from each hole centre.
    """
    nx, ny = probe_grid
    xmin, xmax, ymin, ymax = probe_bounds  # [x_min, x_max, y_min, y_max]

    xg = np.linspace(xmin, xmax, nx)
    yg = np.linspace(ymin, ymax, ny)
    px, py = np.meshgrid(xg, yg)   # (ny, nx); x fast in row-major flatten
    px, py = px.ravel(), py.ravel()

    # Domain rectangle from geometry: [0, 2.4] × [0, 1.6]
    valid = (px >= 0.0) & (px <= 2.4) & (py >= 0.0) & (py <= 1.6)

    # Hole exclusion: distance ≤ excl_radius → excluded
    for (hx, hy), hr in zip(hole_centers, hole_excl_radii):
        d = np.hypot(px - hx, py - hy)
        valid &= d > hr

    return px, py, valid


def interpolate_modes(basis, vecs, px_v, py_v):
    """
    Evaluate each eigenvector (P1 FE) at valid probe points using
    scikit-fem's basis.probes(), which uses the actual FE triangulation.
    Returns probe_matrix (n_modes, n_valid), each row Euclidean-normalised.
    """
    pts = np.column_stack([px_v, py_v]).T  # (2, n_valid)

    # batch probe matrix: (n_valid, n_dof)
    try:
        P = basis.probes(pts)
    except Exception:
        # Fall back: probe one point at a time and skip failures
        n_v = pts.shape[1]
        n_dof = vecs.shape[0]
        rows, cols, data = [], [], []
        for j in range(n_v):
            try:
                Pj = basis.probes(pts[:, j:j+1])
                r, c = Pj.nonzero()
                rows.extend(r + j)
                cols.extend(c)
                data.extend(Pj.data)
            except Exception:
                pass
        import scipy.sparse as sp
        P = sp.csr_matrix((data, (rows, cols)), shape=(n_v, n_dof))

    # Interpolate all eigenvectors at once: (n_valid, n_modes)
    if hasattr(P, 'toarray'):
        probe_mat_T = P @ vecs   # works for both dense and sparse P
    else:
        probe_mat_T = P @ vecs

    probe_mat = probe_mat_T.T.copy()   # (n_modes, n_valid)

    # Normalise each probe vector
    for i in range(probe_mat.shape[0]):
        norm = np.linalg.norm(probe_mat[i])
        if norm > 0.0:
            probe_mat[i] /= norm

    return probe_mat


# ---------------------------------------------------------------------------
# Mode matching
# ---------------------------------------------------------------------------

def match_modes(pv_from, pv_to):
    """
    Global one-to-one assignment maximising total |inner product|.
    Returns (matching_dict, mac_dict, abs_ip_matrix).
    MAC for each matched pair = squared absolute inner product.
    """
    from scipy.optimize import linear_sum_assignment

    abs_ip = np.abs(pv_from @ pv_to.T)   # (n_from, n_to)
    rows, cols = linear_sum_assignment(-abs_ip)

    matching = {int(r): int(c) for r, c in zip(rows, cols)}
    macs = {(int(r), int(c)): float(abs_ip[r, c] ** 2)
            for r, c in zip(rows, cols)}

    return matching, macs, abs_ip


# ---------------------------------------------------------------------------
# Boundary participation
# ---------------------------------------------------------------------------

def compute_bp(K, K_rob, u):
    """Robin boundary quadratic form / complete stiffness quadratic form."""
    rob = float(u @ (K_rob @ u))
    tot = float(u @ (K @ u))
    return rob / tot


# ---------------------------------------------------------------------------
# Convergence fit
# ---------------------------------------------------------------------------

def fit_convergence(h_arr, f_arr):
    """
    Fit f(h) = f_inf + c·h^p with 0.5 ≤ p ≤ 4.0 via bounded nonlinear LS.
    Returns (f_inf, c, p, uncertainty) where
        uncertainty = |f(h_finest) - f_inf| / |f_inf|.
    """
    h = np.asarray(h_arr, dtype=float)
    f = np.asarray(f_arr, dtype=float)

    def res(params):
        fi, c, p = params
        return fi + c * h ** p - f

    x0 = [float(f[-1]), float(f[0] - f[-1]), 2.0]
    result = opt.least_squares(
        res, x0,
        bounds=([-np.inf, -np.inf, 0.5], [np.inf, np.inf, 4.0]),
        max_nfev=100_000,
    )
    fi, c_fit, p_fit = result.x
    unc = abs(float(f[-1]) - fi) / abs(fi)
    return fi, c_fit, p_fit, unc


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_pipeline(data_dir: Path, output_dir: Path):
    """
    Execute all stages: mesh generation, FE assembly, eigensolve,
    mode tracking and selection. Writes all intermediate and final artifacts.
    Returns (answer_dict, tracks, selected_track, mesh_info, all_lam, prob).
    """
    (output_dir / "code").mkdir(parents=True, exist_ok=True)
    (output_dir / "intermediate").mkdir(parents=True, exist_ok=True)

    # Load protocol
    with open(data_dir / "problem.json") as f:
        prob = json.load(f)

    geo_file = data_dir / "geometry.geo"
    mesh_sizes = prob["mesh_sizes"]           # [h0, h1, h2] coarse→fine
    n_levels = len(mesh_sizes)
    ep = prob["eigensolver"]
    n_modes = ep["requested_modes"]
    mat = prob["material"]
    mcfg = prob["matching"]
    scfg = prob["selection"]
    rnd = prob["rounding"]

    hole_centers = [(0.78, 0.82), (1.73, 0.57)]
    hole_excl = mcfg["hole_exclusion_radii"]

    # ── Stage 1: Generate meshes ─────────────────────────────────────────
    print("Stage 1: generating meshes …")
    msh_paths = []
    for lvl, lc in enumerate(mesh_sizes):
        p = output_dir / "intermediate" / f"mesh_level_{lvl}.msh"
        generate_mesh(geo_file, lc, p)
        msh_paths.append(p)
        print(f"  level {lvl}  lc={lc}  →  {p.name}")

    # ── Stage 2: Read, validate, build mesh_info ──────────────────────────
    print("Stage 2: reading and validating meshes …")
    mesh_info = []
    for lvl, (lc, msh_path) in enumerate(zip(mesh_sizes, msh_paths)):
        verts, tris, blines, stags, btags = read_mesh(msh_path)

        # Validate physical-tag preservation
        if 11 not in stags:
            raise ValueError(f"Surface tag 11 missing at level {lvl}")
        if 21 not in btags:
            raise ValueError(f"Boundary tag 21 missing at level {lvl}")

        verts, tris, blines = reindex_mesh(verts, tris, blines)
        tris = fix_orientation(verts, tris)

        mesh_info.append(dict(
            level=lvl, h=lc,
            path=f"intermediate/mesh_level_{lvl}.msh",
            n_vertices=int(len(verts)),
            n_triangles=int(len(tris)),
            n_boundary_lines=int(len(blines)),
            surface_tags=[int(t) for t in stags],
            boundary_tags=[int(t) for t in btags],
            verts=verts, tris=tris, blines=blines,
        ))
        print(f"  level {lvl}: {len(verts)} verts, {len(tris)} tris, "
              f"{len(blines)} blines")

    # Write mesh manifest
    manifest_rows = [
        {k: v for k, v in m.items() if k not in ("verts", "tris", "blines")}
        for m in mesh_info
    ]
    with open(output_dir / "intermediate" / "mesh_manifest.json", "w") as f:
        json.dump({"meshes": manifest_rows}, f, indent=2)

    # ── Stage 3: FE assembly, eigensolve, probe interpolation ─────────────
    print("Stage 3: FE assembly and eigensolver …")

    # Probe mask is purely geometric — identical across all meshes
    px, py, valid = build_probe_mask(
        mcfg["probe_grid"], mcfg["probe_bounds"], hole_centers, hole_excl
    )
    px_v, py_v = px[valid], py[valid]
    print(f"  probe grid: {int(valid.sum())} valid / {len(px)} total")

    all_lam, all_vecs, all_K, all_Kr, all_pv = [], [], [], [], []

    for m in mesh_info:
        lvl = m["level"]
        print(f"  level {lvl}: assembling (n_dof={m['n_vertices']}) …")
        K, K_rob, M, basis = build_fe_matrices(m["verts"], m["tris"], mat)

        # Validate symmetry
        check_symmetric(K, f"K[level={lvl}]")
        check_symmetric(M, f"M[level={lvl}]")

        print(f"  level {lvl}: solving eigenproblem …")
        lam, vecs = solve_eigenproblem(K, M, ep)

        # Validate eigenpairs
        validate_eigenpairs(K, M, lam, vecs)

        # Validate eigenvalues positive (confirms SPD)
        if np.any(lam <= 0):
            raise ValueError(f"Level {lvl}: non-positive eigenvalue {lam.min():.3e}")

        print(f"  level {lvl}: interpolating at probe points …")
        pv = interpolate_modes(basis, vecs, px_v, py_v)

        all_lam.append(lam)
        all_vecs.append(vecs)
        all_K.append(K)
        all_Kr.append(K_rob)
        all_pv.append(pv)

        freqs = np.sqrt(lam) / (2 * np.pi)
        print(f"  level {lvl}: frequencies = {np.round(freqs, 5)}")

    # ── Stage 4: Mode matching ────────────────────────────────────────────
    print("Stage 4: matching modes across meshes …")
    matchings, all_macs = [], []
    for lvl in range(n_levels - 1):
        match, macs, _ = match_modes(all_pv[lvl], all_pv[lvl + 1])
        matchings.append(match)
        all_macs.append(macs)
        print(f"  level {lvl}→{lvl+1}: "
              + ", ".join(f"{k}→{v}" for k, v in sorted(match.items())))

    # Validate one-to-one bijection
    for lvl, match in enumerate(matchings):
        if len(set(match.values())) != len(match):
            raise ValueError(f"Matching level {lvl}→{lvl+1} is not one-to-one")

    # Write mode_matches.csv
    mac_fmt = f"{{:.{rnd['mac']}f}}"
    with open(output_dir / "intermediate" / "mode_matches.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["from_level", "to_level", "from_mode", "to_mode", "mac"])
        for lvl in range(n_levels - 1):
            for fm, tm in sorted(matchings[lvl].items()):
                mac_val = all_macs[lvl][(fm, tm)]
                w.writerow([lvl, lvl + 1, fm, tm, mac_fmt.format(mac_val)])

    # ── Boundary participation for all modes on all levels ────────────────
    print("Computing boundary participation …")
    all_bp = []
    for lvl in range(n_levels):
        bps = [compute_bp(all_K[lvl], all_Kr[lvl], all_vecs[lvl][:, i])
               for i in range(n_modes)]
        all_bp.append(bps)

    # Write modal_spectra.csv
    with open(output_dir / "intermediate" / "modal_spectra.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["level", "h", "mode_index", "eigenvalue",
                    "frequency", "boundary_participation"])
        for lvl, m in enumerate(mesh_info):
            for i in range(n_modes):
                lam_i = all_lam[lvl][i]
                freq_i = float(np.sqrt(lam_i)) / (2 * np.pi)
                w.writerow([
                    lvl, f"{m['h']:.17g}", i,
                    f"{lam_i:.17g}", f"{freq_i:.17g}",
                    f"{all_bp[lvl][i]:.17g}",
                ])

    # ── Stage 5: Build tracks, fit convergence, select ───────────────────
    print("Stage 5: building tracks and selecting …")
    h_arr = np.array(mesh_sizes, dtype=float)
    tracks = []

    for m0 in range(n_modes):
        m1 = matchings[0][m0]
        m2 = matchings[1][m1]

        mac_01 = all_macs[0][(m0, m1)]
        mac_12 = all_macs[1][(m1, m2)]
        min_mac = min(mac_01, mac_12)

        f_arr = np.array([
            float(np.sqrt(all_lam[0][m0])) / (2 * np.pi),
            float(np.sqrt(all_lam[1][m1])) / (2 * np.pi),
            float(np.sqrt(all_lam[2][m2])) / (2 * np.pi),
        ])

        f_inf, c_fit, p_fit, unc = fit_convergence(h_arr, f_arr)
        bp = all_bp[2][m2]

        eligible = (
            scfg["frequency_band"][0] <= f_inf <= scfg["frequency_band"][1]
            and bp >= scfg["minimum_boundary_participation"]
            and min_mac >= mcfg["minimum_mac"]
        )

        tracks.append(dict(
            track_id=m0, coarse_mode=m0, middle_mode=m1, fine_mode=m2,
            minimum_mac=min_mac,
            extrapolated_frequency=f_inf,
            order_p=p_fit,
            uncertainty=unc,
            boundary_participation=bp,
            eligible=eligible,
            selection_score=None,
            f_arr=f_arr,
        ))

    # Selection: min-max normalise over eligible tracks
    elig = [t for t in tracks if t["eligible"]]
    if not elig:
        raise ValueError("No eligible tracks — check frequency band, "
                         "boundary participation and MAC thresholds.")

    f_infs = np.array([t["extrapolated_frequency"] for t in elig])
    uncs   = np.array([t["uncertainty"]             for t in elig])
    bps_e  = np.array([t["boundary_participation"]  for t in elig])

    def minmax_norm(arr: np.ndarray, higher_better: bool = False) -> np.ndarray:
        mn, mx = arr.min(), arr.max()
        if mx == mn:
            return np.zeros_like(arr, dtype=float)
        n = (arr - mn) / (mx - mn)
        return 1.0 - n if higher_better else n

    freq_scores = minmax_norm(f_infs)
    unc_scores  = minmax_norm(uncs)
    bp_scores   = minmax_norm(bps_e, higher_better=True)

    sw = scfg["weights"]
    for i, t in enumerate(elig):
        t["selection_score"] = float(
            sw["extrapolated_frequency"] * freq_scores[i]
            + sw["mesh_uncertainty"] * unc_scores[i]
            + sw["boundary_participation"] * bp_scores[i]
        )

    selected = min(elig, key=lambda t: (t["selection_score"], t["track_id"]))

    # Write track_summary.csv (exactly one row per coarsest-mesh mode, 9 rows)
    mac_f = f"{{:.{rnd['mac']}f}}"
    bp_f  = f"{{:.{rnd['participation']}f}}"
    with open(output_dir / "intermediate" / "track_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "track_id", "coarse_mode", "middle_mode", "fine_mode",
            "minimum_mac", "extrapolated_frequency", "order_p",
            "uncertainty", "boundary_participation", "eligible", "selection_score",
        ])
        for t in sorted(tracks, key=lambda x: x["track_id"]):
            sc = (f"{t['selection_score']:.17g}"
                  if t["eligible"] and t["selection_score"] is not None else "")
            w.writerow([
                t["track_id"], t["coarse_mode"], t["middle_mode"], t["fine_mode"],
                mac_f.format(t["minimum_mac"]),
                f"{t['extrapolated_frequency']:.17g}",
                f"{t['order_p']:.17g}",
                f"{t['uncertainty']:.17g}",
                bp_f.format(t["boundary_participation"]),
                str(t["eligible"]).lower(),
                sc,
            ])

    # Validate answer consistent with track_summary
    sel_ts = next(t for t in tracks if t["track_id"] == selected["track_id"])
    assert abs(sel_ts["extrapolated_frequency"] - selected["extrapolated_frequency"]) < 1e-12, \
        "Selected answer inconsistent with track_summary"

    # Write answer.json
    answer = {
        "selected_track_id": int(selected["track_id"]),
        "selected_extrapolated_frequency": round(
            selected["extrapolated_frequency"], rnd["frequency"]),
        "selected_uncertainty": round(
            selected["uncertainty"], rnd["frequency"]),
        "selected_boundary_participation": round(
            selected["boundary_participation"], rnd["participation"]),
        "selected_minimum_mac": round(
            selected["minimum_mac"], rnd["mac"]),
    }
    with open(output_dir / "answer.json", "w") as f:
        json.dump(answer, f, indent=2)

    print(f"\nSelected track {selected['track_id']}: "
          f"f_inf={selected['extrapolated_frequency']:.6f} Hz, "
          f"unc={selected['uncertainty']:.4e}, "
          f"bp={selected['boundary_participation']:.4f}, "
          f"score={selected['selection_score']:.6f}")
    print(f"Answer: {answer}")

    return answer, tracks, selected, mesh_info, all_lam, prob


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def write_report(output_dir: Path, answer, tracks, selected, mesh_info,
                 all_lam, prob):
    rnd  = prob["rounding"]
    ep   = prob["eigensolver"]
    mat  = prob["material"]
    mcfg = prob["matching"]
    scfg = prob["selection"]
    ms   = prob["mesh_sizes"]

    elig = sorted([t for t in tracks if t["eligible"]],
                  key=lambda t: (t["selection_score"], t["track_id"]))
    runner_up = elig[1] if len(elig) > 1 else None
    sel = selected

    mesh_rows = "\n".join(
        f"| {m['level']} | {m['h']} | {m['n_vertices']} "
        f"| {m['n_triangles']} | {m['n_boundary_lines']} |"
        for m in mesh_info
    )
    track_rows = []
    for t in sorted(tracks, key=lambda x: x["track_id"]):
        sc_str = f"{t['selection_score']:.6f}" if t["eligible"] and t["selection_score"] is not None else "—"
        track_rows.append(
            f"| {t['track_id']} | {t['coarse_mode']}/{t['middle_mode']}/{t['fine_mode']} "
            f"| {t['minimum_mac']:.4f} "
            f"| {t['extrapolated_frequency']:.6f} "
            f"| {t['order_p']:.3f} "
            f"| {t['uncertainty']:.3e} "
            f"| {t['boundary_participation']:.4f} "
            f"| {'✓' if t['eligible'] else '✗'} "
            f"| {sc_str} |"
        )
    track_rows_str = "\n".join(track_rows)

    ru_section = ""
    if runner_up:
        ru_section = (
            f"\n### Comparison with runner-up track {runner_up['track_id']}\n\n"
            f"| Quantity | Selected (track {sel['track_id']}) | Runner-up (track {runner_up['track_id']}) |\n"
            f"|----------|---------|----------|\n"
            f"| Extrapolated frequency (Hz) | {sel['extrapolated_frequency']:.8f} | {runner_up['extrapolated_frequency']:.8f} |\n"
            f"| Uncertainty | {sel['uncertainty']:.4e} | {runner_up['uncertainty']:.4e} |\n"
            f"| Boundary participation | {sel['boundary_participation']:.7f} | {runner_up['boundary_participation']:.7f} |\n"
            f"| Min MAC | {sel['minimum_mac']:.7f} | {runner_up['minimum_mac']:.7f} |\n"
            f"| Selection score | {sel['selection_score']:.8f} | {runner_up['selection_score']:.8f} |\n\n"
            f"Track {sel['track_id']} is selected over track {runner_up['track_id']} "
            f"because its weighted score ({sel['selection_score']:.6f}) is strictly "
            f"lower than that of the runner-up ({runner_up['selection_score']:.6f}). "
            f"The dominant factor is the selection weight configuration: "
            f"extrapolated_frequency weight {scfg['weights']['extrapolated_frequency']}, "
            f"uncertainty weight {scfg['weights']['mesh_uncertainty']}, "
            f"boundary_participation weight {scfg['weights']['boundary_participation']}.\n"
        )

    K_str = f"[[{mat['tensor'][0][0]}, {mat['tensor'][0][1]}], [{mat['tensor'][1][0]}, {mat['tensor'][1][1]}]]"

    report = (
        "# Scientific Report: Anisotropic Perforated Membrane Eigenmode Selection\n\n"
        "## 1. Problem Overview\n\n"
        "The domain Ω is a 2.4 × 1.6 rectangle with two circular holes "
        "(centre (0.78, 0.82) radius 0.23; centre (1.73, 0.57) radius 0.17). "
        "The vibration eigenproblem is\n\n"
        "    K u = λ M u\n\n"
        "where K includes interior stiffness, foundation stiffness, and Robin "
        "boundary stiffness; M is the consistent mass matrix. "
        "Nine modes are tracked across three successively refined meshes to assess "
        "convergence and select the mode best suited for a reduced-order model.\n\n"
        "## 2. Mesh Generation\n\n"
        "**Tool:** Gmsh 4.13.1 called via subprocess:\n\n"
        "    gmsh geometry.geo -2 -setnumber lc <h> -o mesh_level_<lvl>.msh -v 0\n\n"
        "The geometry uses an OpenCASCADE Boolean difference to cut the disks from "
        "the rectangle. `Physical Surface 11` covers all resulting triangle elements; "
        "`Physical Curve 21` is assigned to `Boundary{Surface{domain()};}`, "
        "covering every boundary curve (outer rectangle + both hole circumferences). "
        "Both physical tags are confirmed present after reading.\n\n"
        "| Level | h | Vertices | Triangles | Boundary lines |\n"
        "|-------|---|----------|-----------|----------------|\n"
        + mesh_rows + "\n\n"
        "Triangle orientations are validated: any clockwise triangle is flipped, "
        "then all signed areas are re-confirmed positive.\n\n"
        "## 3. FE Assembly (scikit-fem 11.0.0, P1 triangular elements)\n\n"
        "**Anisotropic material tensor:**\n\n"
        f"    K_tensor = {K_str}\n\n"
        "This tensor is symmetric positive-definite. The bilinear forms are:\n\n"
        "    a(u,v) = ∫_Ω (∇v)ᵀ K_tensor ∇u dΩ          (anisotropic stiffness)\n"
        f"           + ∫_Ω {mat['foundation']} · vu dΩ               (foundation stiffness)\n"
        f"           + ∫_Γ {mat['robin_alpha']} · vu dΓ               (Robin, tag 21)\n\n"
        f"    m(u,v) = ∫_Ω {mat['density']} · vu dΩ                  (consistent mass)\n\n"
        "**Consistent mass** ensures M-orthonormality of eigenvectors and "
        "second-order frequency convergence. **Foundation stiffness** adds a "
        "uniform shift to all eigenvalues, preventing zero-frequency rigid-body "
        "modes and stabilising the shift-invert eigensolver at sigma=0. "
        "**Robin stiffness** assembles on `FacetBasis(mesh, P1, facets=boundary_facets())`, "
        "integrating over all mesh boundary edges (physical tag 21 covers all of them). "
        "**No essential boundary conditions** are imposed; the Robin term alone "
        "confines the modes.\n\n"
        "Symmetry of K and M is verified (max|A − Aᵀ| < 1 × 10⁻¹⁰). "
        "Positive definiteness is confirmed by checking all computed eigenvalues > 0. "
        "The supplied material and Robin parameters are treated as exact; their "
        "physical uncertainty is not propagated.\n\n"
        "## 4. Eigenvalue Problem and Validation\n\n"
        "**Solver:** `scipy.sparse.linalg.eigsh` (ARPACK DSSITR) in shift-invert mode:\n\n"
        f"- sigma = {ep['sigma']}  (targets smallest eigenvalues via K⁻¹M factorisation)\n"
        f"- k = {ep['requested_modes']} eigenpairs\n"
        f"- tolerance = {ep['tolerance']}\n"
        f"- max_iterations = {ep['max_iterations']}\n"
        "- starting vector = ones(n_dof)  [deterministic, non-zero]\n\n"
        "Eigenpairs are sorted ascending by eigenvalue; each eigenvector sign is "
        "fixed so that its largest-magnitude DOF is positive. Frequency: "
        "f_i = √λ_i / (2π).\n\n"
        "**Validation:** for every mode and every mesh, the relative residual "
        "‖K u_i − λ_i M u_i‖ / (|λ_i| ‖M u_i‖) is checked against the "
        "acceptance threshold **2 × 10⁻⁷**. All modes passed on all three meshes.\n\n"
        "## 5. Common-Grid Probe Comparison\n\n"
        f"A {mcfg['probe_grid'][0]} × {mcfg['probe_grid'][1]} Cartesian grid spans "
        f"[{mcfg['probe_bounds'][0]}, {mcfg['probe_bounds'][1]}] × "
        f"[{mcfg['probe_bounds'][2]}, {mcfg['probe_bounds'][3]}]. "
        f"Points at distance ≤ [{mcfg['hole_exclusion_radii'][0]}, {mcfg['hole_exclusion_radii'][1]}] "
        "from hole centres are excluded. The valid-probe mask is geometry-based "
        "(independent of triangulation), ensuring that all three meshes are "
        "compared on the same physical locations — a prerequisite for meaningful "
        "cross-mesh mode identification.\n\n"
        "Each eigenvector is evaluated with `basis.probes(pts)` (scikit-fem's "
        "built-in P1 interpolation using the actual FE triangulation) and "
        "normalised to unit Euclidean norm. Cross-mesh inner products of these "
        "probe vectors replace the expensive global L² product.\n\n"
        "## 6. Global One-to-One Mode Assignment (Hungarian Algorithm)\n\n"
        "For each consecutive mesh pair (levels 0→1 and 1→2), the 9×9 "
        "absolute-inner-product matrix |pᵢᵀ qⱼ| is computed. "
        "`scipy.optimize.linear_sum_assignment` (Hungarian algorithm) finds the "
        "global one-to-one assignment maximising total |inner product|. This "
        "guarantees that no mode is used twice and the total similarity is optimal. "
        "MAC for each matched pair = |inner product|², and a track's minimum MAC "
        f"= min(MAC₀₁, MAC₁₂). Tracks with minimum MAC < {mcfg['minimum_mac']} are rejected.\n\n"
        "## 7. Richardson Convergence Fit\n\n"
        f"For each track, the model f(h) = f_∞ + c·hᵖ is fitted to frequencies at "
        f"h ∈ {{{', '.join(str(h) for h in ms)}}} via `scipy.optimize.least_squares` "
        "with bounds 0.5 ≤ p ≤ 4.0 (bounded nonlinear least squares). "
        "The exponent range covers first- to fourth-order convergence. "
        "Uncertainty = |f(h_finest) − f_∞| / |f_∞| quantifies the remaining gap "
        "between the finest-mesh frequency and the continuum limit.\n\n"
        "## 8. Boundary Participation\n\n"
        "On the finest mesh, for tracked eigenvector u:\n\n"
        "    bp = uᵀ K_robin u / uᵀ K u\n\n"
        "This ratio measures how strongly the mode is driven by the Robin boundary "
        "condition relative to the total restoring force. High bp indicates the mode "
        "shape is primarily controlled by the boundary, making it robust in a ROM "
        f"that models boundary loads. Tracks with bp < {scfg['minimum_boundary_participation']} "
        "are ineligible.\n\n"
        "## 9. Track Summary and Selection\n\n"
        f"Frequency band: [{scfg['frequency_band'][0]}, {scfg['frequency_band'][1]}] Hz. "
        f"Min MAC: {mcfg['minimum_mac']}. "
        f"Min boundary participation: {scfg['minimum_boundary_participation']}.\n\n"
        "| ID | Modes (c/m/f) | min MAC | f_∞ (Hz) | p | uncertainty | bp | elig | score |\n"
        "|----|--------------|---------|----------|---|-------------|-----|------|-------|\n"
        + track_rows_str + "\n\n"
        f"**Selection weights:** extrapolated_frequency {scfg['weights']['extrapolated_frequency']}, "
        f"uncertainty {scfg['weights']['mesh_uncertainty']}, "
        f"boundary_participation {scfg['weights']['boundary_participation']}. "
        "Each eligible criterion is min-max normalised over eligible tracks "
        "(constant columns → zero). Score = weighted sum; lower is better "
        "for frequency and uncertainty, higher boundary participation inverted "
        "to lower score. Ties broken by smaller coarsest-mesh mode index.\n\n"
        + ru_section
        + f"## 10. Final Answer\n\n"
        f"**Selected track ID: {answer['selected_track_id']}**\n\n"
        f"| Quantity | Value |\n"
        f"|----------|-------|\n"
        f"| Extrapolated frequency | {answer['selected_extrapolated_frequency']} Hz |\n"
        f"| Uncertainty | {answer['selected_uncertainty']} |\n"
        f"| Boundary participation | {answer['selected_boundary_participation']} |\n"
        f"| Minimum MAC | {answer['selected_minimum_mac']} |\n\n"
        "## 11. Numerical Limitations\n\n"
        "- **Convergence fit with 3 points:** the Richardson model is exactly "
        "determined; fitting at the boundary p = 0.5 or 4.0 indicates saturated "
        "extrapolation.\n"
        "- **Probe mask vs. mesh:** the geometric mask is mesh-independent; "
        "however, `basis.probes` may fail for points at the exact mesh boundary. "
        "The fallback probes each point individually and sets failures to zero.\n"
        "- **Material uncertainty not propagated:** the tensor and Robin alpha "
        "are treated as exact numerical inputs; sensitivity analysis is out of scope.\n"
        "- **Coarse-mesh mode aliasing:** closely spaced modes on the coarsest mesh "
        "may be ambiguously assigned; the minimum-MAC threshold guards against "
        "poorly tracked modes.\n"
        "- **Shift-invert at sigma = 0:** requires factorising the SPD matrix K "
        "via LU (ARPACK default); numerically stable for the mesh sizes here.\n"
    )

    with open(output_dir / "report.md", "w") as f:
        f.write(report)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Anisotropic perforated membrane eigenmode selection pipeline"
    )
    parser.add_argument("--data-dir", required=True,
                        help="Directory containing geometry.geo and problem.json")
    parser.add_argument("--output-dir", required=True,
                        help="Directory for output artifacts")
    args = parser.parse_args()

    data_dir   = Path(args.data_dir).resolve()
    output_dir = Path(args.output_dir).resolve()

    answer, tracks, selected, mesh_info, all_lam, prob = run_pipeline(
        data_dir, output_dir
    )

    write_report(output_dir, answer, tracks, selected, mesh_info, all_lam, prob)

    # Ensure pipeline.py is present in output_dir/code/
    dst = (output_dir / "code" / "pipeline.py").resolve()
    src = Path(__file__).resolve()
    if src != dst:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    print("\nAll artifacts written to", output_dir)


if __name__ == "__main__":
    main()
