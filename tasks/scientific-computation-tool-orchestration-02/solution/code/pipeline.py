#!/usr/bin/env python3
import argparse
import csv
import json
import math
import shutil
import subprocess
from pathlib import Path

import meshio
import numpy as np
from scipy.optimize import least_squares, linear_sum_assignment
from scipy.sparse.linalg import eigsh
from skfem import Basis, BilinearForm, FacetBasis, MeshTri, asm
from skfem.element import ElementTriP1
from skfem.helpers import dot, grad


def write_csv(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def gmsh_mesh(geo, h, output):
    cmd = [
        "gmsh", "-2", "-format", "msh2", "-setnumber", "lc",
        f"{h:.12g}", "-setnumber", "General.NumThreads", "1", "-o", str(output),
        str(geo),
    ]
    process = subprocess.run(cmd, text=True, capture_output=True)
    if process.returncode:
        raise RuntimeError(f"Gmsh failed for h={h}: {process.stderr[-2000:]}")


def read_tagged_mesh(path):
    raw = meshio.read(path)
    triangles = raw.get_cells_type("triangle")
    lines = raw.get_cells_type("line")
    tri_tags = raw.get_cell_data("gmsh:physical", "triangle")
    line_tags = raw.get_cell_data("gmsh:physical", "line")
    if len(triangles) == 0 or len(lines) == 0:
        raise ValueError("mesh lacks triangles or boundary lines")
    if set(np.unique(tri_tags)) != {11} or set(np.unique(line_tags)) != {21}:
        raise ValueError("physical tags were not preserved")
    points = np.asarray(raw.points[:, :2], dtype=float)
    used = np.unique(triangles)
    remap = -np.ones(len(points), dtype=int)
    remap[used] = np.arange(len(used))
    points = points[used]
    triangles = remap[triangles]
    signed = np.cross(
        points[triangles[:, 1]] - points[triangles[:, 0]],
        points[triangles[:, 2]] - points[triangles[:, 0]],
    )
    flip = signed < 0
    triangles[flip, 1], triangles[flip, 2] = (
        triangles[flip, 2].copy(), triangles[flip, 1].copy()
    )
    if np.any(np.abs(signed) < 1e-14):
        raise ValueError("degenerate triangle")
    mesh = MeshTri(points.T, triangles.T)
    boundary_pairs = {
        tuple(sorted(map(int, pair))) for pair in remap[lines] if np.all(remap[pair] >= 0)
    }
    mesh_boundary_pairs = {
        tuple(sorted(map(int, mesh.facets[:, index]))) for index in mesh.boundary_facets()
    }
    if boundary_pairs != mesh_boundary_pairs:
        raise ValueError("tag-21 lines do not equal all finite-element boundary facets")
    return mesh, len(points), len(triangles), len(lines)


def solve_modes(mesh, cfg):
    tensor = np.asarray(cfg["material"]["tensor"], dtype=float)
    rho = float(cfg["material"]["density"])
    foundation = float(cfg["material"]["foundation"])
    alpha = float(cfg["material"]["robin_alpha"])
    if not np.allclose(tensor, tensor.T) or np.linalg.eigvalsh(tensor).min() <= 0:
        raise ValueError("material tensor must be symmetric positive definite")
    basis = Basis(mesh, ElementTriP1(), intorder=4)
    fbasis = FacetBasis(mesh, ElementTriP1(), facets=mesh.boundary_facets(), intorder=4)

    @BilinearForm
    def stiffness(u, v, w):
        gu, gv = grad(u), grad(v)
        diffusion = (
            tensor[0, 0] * gu[0] * gv[0]
            + tensor[0, 1] * gu[1] * gv[0]
            + tensor[1, 0] * gu[0] * gv[1]
            + tensor[1, 1] * gu[1] * gv[1]
        )
        return diffusion + foundation * u * v

    @BilinearForm
    def mass(u, v, w):
        return rho * u * v

    @BilinearForm
    def robin(u, v, w):
        return alpha * u * v

    a_volume = asm(stiffness, basis)
    b_robin = asm(robin, fbasis)
    a = a_volume + b_robin
    m = asm(mass, basis)
    for name, matrix in (("stiffness", a), ("mass", m)):
        if np.max(np.abs((matrix - matrix.T).data), initial=0.0) > 1e-10:
            raise ValueError(f"assembled {name} is not symmetric")
        if eigsh(
            matrix, k=1, which="SA", return_eigenvectors=False, tol=1e-9,
            v0=np.linspace(1.0, 2.0, matrix.shape[0]),
        )[0] <= 0:
            raise ValueError(f"assembled {name} is not positive definite")
    nmode = int(cfg["eigensolver"]["requested_modes"])
    vals, vecs = eigsh(
        a,
        k=nmode,
        M=m,
        sigma=float(cfg["eigensolver"]["sigma"]),
        which="LM",
        tol=float(cfg["eigensolver"]["tolerance"]),
        maxiter=int(cfg["eigensolver"]["max_iterations"]),
        v0=np.linspace(1.0, 2.0, a.shape[0]),
    )
    order = np.argsort(vals)
    vals, vecs = vals[order], vecs[:, order]
    if np.any(vals <= 0):
        raise ValueError("nonpositive eigenvalue")
    for j in range(vecs.shape[1]):
        pivot = np.argmax(np.abs(vecs[:, j]))
        if vecs[pivot, j] < 0:
            vecs[:, j] *= -1
        residual = a @ vecs[:, j] - vals[j] * (m @ vecs[:, j])
        scale = np.linalg.norm(a @ vecs[:, j]) + vals[j] * np.linalg.norm(m @ vecs[:, j])
        if np.linalg.norm(residual) / scale > 2e-7:
            raise ValueError("eigenpair residual too large")
    participation = np.array([
        float(vecs[:, j] @ (b_robin @ vecs[:, j]) / (vecs[:, j] @ (a @ vecs[:, j])))
        for j in range(nmode)
    ])
    return basis, vals, vecs, participation


def probe_points(cfg):
    nx, ny = map(int, cfg["matching"]["probe_grid"])
    xmin, xmax, ymin, ymax = map(float, cfg["matching"]["probe_bounds"])
    radius1, radius2 = map(float, cfg["matching"]["hole_exclusion_radii"])
    xx, yy = np.meshgrid(
        np.linspace(xmin, xmax, nx),
        np.linspace(ymin,ymax, ny),
        indexing="xy",
    )
    p = np.vstack([xx.ravel(), yy.ravel()])
    holes = ((p[0] - 0.78) ** 2 + (p[1] - 0.82) ** 2 <= radius1 ** 2)
    holes |= ((p[0] - 1.73) ** 2 + (p[1] - 0.57) ** 2 <= radius2 ** 2)
    return p[:, ~holes]


def sampled_modes(basis, vecs, probes):
    values = np.column_stack([basis.interpolator(vecs[:, j])(probes) for j in range(vecs.shape[1])])
    norms = np.linalg.norm(values, axis=0)
    if np.any(norms <= 1e-12):
        raise ValueError("zero probe norm")
    return values / norms


def match_modes(left, right):
    similarity = np.abs(left.T @ right)
    row, col = linear_sum_assignment(-similarity)
    mapping = {int(i): (int(j), float(similarity[i, j] ** 2)) for i, j in zip(row, col)}
    return mapping


def fit_track(h, frequency):
    h = np.asarray(h, dtype=float)
    frequency = np.asarray(frequency, dtype=float)

    def residual(x):
        return x[0] + x[1] * h ** x[2] - frequency

    x0 = [frequency[-1], frequency[0] - frequency[-1], 2.0]
    scale = max(float(np.ptp(frequency)), 1e-5)
    fit = least_squares(
        residual,
        x0,
        bounds=([1e-12, -1000 * scale, 0.5], [10 * frequency.max(), 1000 * scale, 4.0]),
        xtol=1e-13,
        ftol=1e-13,
        gtol=1e-13,
        max_nfev=20000,
    )
    if not fit.success:
        raise ValueError("convergence fit failed")
    return float(fit.x[0]), float(fit.x[2])


def normalize(values, higher_better=False):
    x = np.asarray(values, dtype=float)
    span = np.ptp(x)
    z = np.zeros_like(x) if span == 0 else (x - x.min()) / span
    return 1.0 - z if higher_better and span != 0 else z


def run(data_dir, output_dir):
    data_dir, output_dir = Path(data_dir), Path(output_dir)
    cfg = json.loads((data_dir / "problem.json").read_text(encoding="utf-8"))
    intermediate = output_dir / "intermediate"
    intermediate.mkdir(parents=True, exist_ok=True)
    (output_dir / "code").mkdir(parents=True, exist_ok=True)
    own = Path(__file__).resolve()
    target = output_dir / "code" / "pipeline.py"
    if own != target.resolve():
        shutil.copy2(own, target)

    manifest, spectra, bases, vectors, samples, participations, frequencies = [], [], [], [], [], [], []
    probes = probe_points(cfg)
    mesh_sizes = [float(v) for v in cfg["mesh_sizes"]]
    for level, h in enumerate(mesh_sizes):
        mesh_path = intermediate / f"mesh_level_{level}.msh"
        gmsh_mesh(data_dir / "geometry.geo", h, mesh_path)
        mesh, nv, nt, nl = read_tagged_mesh(mesh_path)
        basis, vals, vecs, part = solve_modes(mesh, cfg)
        freq = np.sqrt(vals) / (2 * np.pi)
        bases.append(basis)
        vectors.append(vecs)
        samples.append(sampled_modes(basis, vecs, probes))
        participations.append(part)
        frequencies.append(freq)
        manifest.append({
            "level": level, "h": h, "path": f"intermediate/{mesh_path.name}",
            "n_vertices": nv, "n_triangles": nt, "n_boundary_lines": nl,
            "surface_tags": [11], "boundary_tags": [21],
        })
        for mode in range(len(vals)):
            spectra.append({
                "level": level, "h": f"{h:.12g}", "mode_index": mode,
                "eigenvalue": f"{vals[mode]:.15g}", "frequency": f"{freq[mode]:.15g}",
                "boundary_participation": f"{part[mode]:.15g}",
            })
    (intermediate / "mesh_manifest.json").write_text(
        json.dumps({"meshes": manifest}, indent=2) + "\n", encoding="utf-8"
    )
    write_csv(
        intermediate / "modal_spectra.csv",
        ["level", "h", "mode_index", "eigenvalue", "frequency", "boundary_participation"],
        spectra,
    )

    maps, match_rows = [], []
    for level in range(2):
        mapping = match_modes(samples[level], samples[level + 1])
        maps.append(mapping)
        for source in sorted(mapping):
            dest, mac = mapping[source]
            match_rows.append({
                "from_level": level, "to_level": level + 1, "from_mode": source,
                "to_mode": dest, "mac": f"{mac:.15g}",
            })
    write_csv(
        intermediate / "mode_matches.csv",
        ["from_level", "to_level", "from_mode", "to_mode", "mac"],
        match_rows,
    )

    tracks = []
    band = cfg["selection"]["frequency_band"]
    minimum_mac = float(cfg["matching"]["minimum_mac"])
    minimum_part = float(cfg["selection"]["minimum_boundary_participation"])
    for coarse in range(int(cfg["eigensolver"]["requested_modes"])):
        middle, mac01 = maps[0][coarse]
        fine, mac12 = maps[1][middle]
        minmac = min(mac01, mac12)
        fvals = [frequencies[0][coarse], frequencies[1][middle], frequencies[2][fine]]
        finf, p = fit_track(mesh_sizes, fvals)
        uncertainty = abs(fvals[-1] - finf) / finf
        part = float(participations[2][fine])
        eligible = minimum_mac <= minmac and float(band[0]) <= finf <= float(band[1]) and part >= minimum_part
        tracks.append({
            "track_id": coarse, "coarse_mode": coarse, "middle_mode": middle, "fine_mode": fine,
            "minimum_mac": minmac, "extrapolated_frequency": finf, "order_p": p,
            "uncertainty": uncertainty, "boundary_participation": part, "eligible": eligible,
            "selection_score": math.nan,
        })
    eligible = [r for r in tracks if r["eligible"]]
    if not eligible:
        raise ValueError("no eligible mode track")
    components = [
        normalize([r["extrapolated_frequency"] for r in eligible]),
        normalize([r["uncertainty"] for r in eligible]),
        normalize([r["boundary_participation"] for r in eligible], higher_better=True),
    ]
    weights = cfg["selection"]["weights"]
    for i, row in enumerate(eligible):
        row["selection_score"] = (
            float(weights["extrapolated_frequency"]) * components[0][i]
            + float(weights["mesh_uncertainty"]) * components[1][i]
            + float(weights["boundary_participation"]) * components[2][i]
        )
    selected = min(eligible, key=lambda r: (r["selection_score"], r["coarse_mode"]))
    track_rows = []
    for row in tracks:
        track_rows.append({
            **{k: row[k] for k in ("track_id", "coarse_mode", "middle_mode", "fine_mode")},
            "minimum_mac": f"{row['minimum_mac']:.15g}",
            "extrapolated_frequency": f"{row['extrapolated_frequency']:.15g}",
            "order_p": f"{row['order_p']:.15g}",
            "uncertainty": f"{row['uncertainty']:.15g}",
            "boundary_participation": f"{row['boundary_participation']:.15g}",
            "eligible": str(row["eligible"]).lower(),
            "selection_score": "" if not np.isfinite(row["selection_score"]) else f"{row['selection_score']:.15g}",
        })
    write_csv(
        intermediate / "track_summary.csv",
        ["track_id", "coarse_mode", "middle_mode", "fine_mode", "minimum_mac",
         "extrapolated_frequency", "order_p", "uncertainty", "boundary_participation",
         "eligible", "selection_score"],
        track_rows,
    )
    answer = {
        "selected_track_id": int(selected["track_id"]),
        "selected_extrapolated_frequency": round(selected["extrapolated_frequency"], int(cfg["rounding"]["frequency"])),
        "selected_uncertainty": round(selected["uncertainty"], int(cfg["rounding"]["frequency"])),
        "selected_boundary_participation": round(selected["boundary_participation"], int(cfg["rounding"]["participation"])),
        "selected_minimum_mac": round(selected["minimum_mac"], int(cfg["rounding"]["mac"])),
    }
    (output_dir / "answer.json").write_text(json.dumps(answer, indent=2) + "\n", encoding="utf-8")
    report_path = output_dir / "report.md"
    if not report_path.exists():
        comparison = sorted(eligible, key=lambda row: (row["selection_score"], row["coarse_mode"]))[1]
        report_path.write_text(
            f"""# Scientific objective

The workflow selected a mesh-stable anisotropic-membrane mode for reduced-order modeling. Cross-mesh tracking and convergence control prevent a one-mesh discretization artifact from being treated as a physical mode.

# Executed workflow

Gmsh 4.13.1 generated three tagged unstructured meshes at lc values {mesh_sizes}. Curved perforations require unstructured geometry, and physical tag 21 identifies outer and hole curves carrying Robin edge stiffness. meshio transferred triangle and line connectivity and validated tags 11 and 21. scikit-fem assembled P1 operators with fourth-order integration. The complete tensor retains directional off-diagonal coupling, consistent mass represents distributed inertia, the foundation supplies distributed restoring stiffness, and the Robin term supplies edge restoring stiffness.

SciPy shift-invert eigsh targeted nine lowest modes at sigma 0 with tolerance 1e-10 and deterministic nonzero starts. Both operators were checked for symmetry and positive definiteness, and every relative eigenpair residual was required to be at most 2e-7. Modes were sampled on the common endpoint-inclusive probe grid because coefficients from different meshes are not directly comparable. Hungarian assignment imposed a global bijection, avoiding duplicate greedy matches and raw-index errors. Bounded three-level fits modeled discretization uncertainty with 0.5 <= p <= 4.0.

# Handoff validation

All triangles were positive and nondegenerate. Tag-21 line pairs equaled the inferred finite-element boundary facets. Both assignments were unique at their source and destination endpoints. Boundary participation was computed as the Robin quadratic contribution divided by complete modal stiffness, measuring edge-restoration relevance.

# Results

Track {selected['track_id']} was selected with extrapolated frequency {selected['extrapolated_frequency']:.10g}, uncertainty {selected['uncertainty']:.10g}, participation {selected['boundary_participation']:.10g}, and minimum MAC {selected['minimum_mac']:.10g}. Frequency controls spectral location, uncertainty penalizes mesh sensitivity, and participation rewards the boundary mechanism. The next-ranked eligible track was {comparison['track_id']} with score {comparison['selection_score']:.10g}, compared with {selected['selection_score']:.10g} for the selected track.

# Limitations

Only three mesh levels constrain the asymptotic fit, so pre-asymptotic behavior can bias its order. The supplied material and Robin parameters are treated as exact; physical-parameter uncertainty is not propagated.
""",
            encoding="utf-8",
        )
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    run(args.data_dir, args.output_dir)


if __name__ == "__main__":
    main()
