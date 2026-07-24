#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import meshio
import numpy as np
import scipy.optimize as opt
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from skfem import Basis, BilinearForm, ElementTriP1, FacetBasis, MeshTri, asm
from skfem.helpers import grad


SURFACE_TAG = 11
BOUNDARY_TAG = 21
RESIDUAL_TOL = 2.0e-7


@dataclass
class GeometrySpec:
    x0: float
    y0: float
    width: float
    height: float
    hole_centers: tuple[tuple[float, float], tuple[float, float]]


@dataclass
class MeshLevel:
    level: int
    h: float
    path: Path
    rel_path: str
    points: np.ndarray
    triangles: np.ndarray
    triangle_tags: np.ndarray
    boundary_lines: np.ndarray
    boundary_tags: np.ndarray
    mesh: MeshTri
    boundary_facets: np.ndarray
    n_vertices: int
    n_triangles: int
    n_boundary_lines: int
    surface_tags: list[int]
    boundary_tag_values: list[int]


@dataclass
class SpectralLevel:
    level: int
    h: float
    eigenvalues: np.ndarray
    frequencies: np.ndarray
    vectors: np.ndarray
    residuals: np.ndarray
    probe_vectors: np.ndarray
    boundary_participation: np.ndarray
    local_relative_gaps: np.ndarray


def fail(message: str) -> None:
    raise RuntimeError(message)


def finite_scalar(value: object, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        fail(f"{name} must be finite.")
    return value


def finite_array(values: object, name: str) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if not np.all(np.isfinite(arr)):
        fail(f"{name} must contain only finite values.")
    return arr


def format_float(value: float | None) -> str:
    if value is None:
        return ""
    return f"{float(value):.16g}"


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="ascii")


def parse_geometry(geometry_path: Path) -> GeometrySpec:
    text = geometry_path.read_text(encoding="ascii")
    rect_match = re.search(
        r"Rectangle\(\d+\)\s*=\s*\{\s*([^,]+),\s*([^,]+),\s*[^,]+,\s*([^,]+),\s*([^}]+)\s*\};",
        text,
    )
    disk_matches = re.findall(
        r"Disk\(\d+\)\s*=\s*\{\s*([^,]+),\s*([^,]+),\s*[^,]+,\s*([^,]+),\s*([^}]+)\s*\};",
        text,
    )
    if rect_match is None or len(disk_matches) < 2:
        fail("Unable to parse the rectangle and two disks from geometry.geo.")

    x0, y0, width, height = (finite_scalar(v, "rectangle parameter") for v in rect_match.groups())
    hole_centers: list[tuple[float, float]] = []
    for cx, cy, _, _ in disk_matches[:2]:
        hole_centers.append((finite_scalar(cx, "disk center x"), finite_scalar(cy, "disk center y")))
    return GeometrySpec(x0=x0, y0=y0, width=width, height=height, hole_centers=tuple(hole_centers))  # type: ignore[arg-type]


def copy_self(output_dir: Path) -> None:
    src = Path(__file__).resolve()
    dst = (output_dir / "code" / "pipeline.py").resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src == dst:
        return
    shutil.copy2(src, dst)


def load_problem(problem_path: Path) -> dict:
    problem = json.loads(problem_path.read_text(encoding="ascii"))

    mesh_sizes = finite_array(problem["mesh_sizes"], "mesh_sizes")
    if mesh_sizes.shape != (3,):
        fail("mesh_sizes must contain exactly three values.")
    if np.any(mesh_sizes <= 0.0):
        fail("mesh_sizes must be positive.")

    material = problem["material"]
    tensor = finite_array(material["tensor"], "material.tensor")
    if tensor.shape != (2, 2):
        fail("material.tensor must be 2x2.")
    if not np.allclose(tensor, tensor.T, rtol=0.0, atol=1.0e-13):
        fail("material.tensor must be symmetric.")
    eigvals = np.linalg.eigvalsh(tensor)
    if np.min(eigvals) <= 0.0:
        fail("material.tensor must be positive-definite.")

    density = finite_scalar(material["density"], "material.density")
    if density <= 0.0:
        fail("material.density must be positive.")
    foundation = finite_scalar(material["foundation"], "material.foundation")
    robin_alpha = finite_scalar(material["robin_alpha"], "material.robin_alpha")
    if foundation < 0.0 or robin_alpha < 0.0:
        fail("foundation and robin_alpha must be nonnegative.")

    eigensolver = problem["eigensolver"]
    requested_modes = int(eigensolver["requested_modes"])
    if requested_modes <= 0:
        fail("requested_modes must be positive.")
    sigma = finite_scalar(eigensolver["sigma"], "eigensolver.sigma")
    tolerance = finite_scalar(eigensolver["tolerance"], "eigensolver.tolerance")
    max_iterations = int(eigensolver["max_iterations"])
    if tolerance <= 0.0 or max_iterations <= 0:
        fail("Invalid eigensolver tolerance or max_iterations.")

    matching = problem["matching"]
    probe_grid = np.asarray(matching["probe_grid"], dtype=int)
    if probe_grid.shape != (2,) or np.any(probe_grid <= 1):
        fail("matching.probe_grid must contain two integers greater than one.")
    probe_bounds = finite_array(matching["probe_bounds"], "matching.probe_bounds")
    if probe_bounds.shape != (4,):
        fail("matching.probe_bounds must contain four values.")
    hole_exclusion_radii = finite_array(matching["hole_exclusion_radii"], "matching.hole_exclusion_radii")
    if hole_exclusion_radii.shape != (2,) or np.any(hole_exclusion_radii < 0.0):
        fail("matching.hole_exclusion_radii must contain two nonnegative values.")
    minimum_mac = finite_scalar(matching["minimum_mac"], "matching.minimum_mac")
    cluster_relative_gap = finite_scalar(matching["cluster_relative_gap"], "matching.cluster_relative_gap")
    if not (0.0 <= minimum_mac <= 1.0):
        fail("matching.minimum_mac must be in [0, 1].")
    if cluster_relative_gap < 0.0:
        fail("matching.cluster_relative_gap must be nonnegative.")

    selection = problem["selection"]
    frequency_band = finite_array(selection["frequency_band"], "selection.frequency_band")
    if frequency_band.shape != (2,) or frequency_band[0] > frequency_band[1]:
        fail("selection.frequency_band must contain [min, max].")
    minimum_boundary_participation = finite_scalar(
        selection["minimum_boundary_participation"],
        "selection.minimum_boundary_participation",
    )
    weights = selection["weights"]
    weight_frequency = finite_scalar(weights["extrapolated_frequency"], "weights.extrapolated_frequency")
    weight_uncertainty = finite_scalar(weights["mesh_uncertainty"], "weights.mesh_uncertainty")
    weight_boundary = finite_scalar(weights["boundary_participation"], "weights.boundary_participation")

    return {
        "mesh_sizes": mesh_sizes,
        "material": {
            "tensor": tensor,
            "density": density,
            "foundation": foundation,
            "robin_alpha": robin_alpha,
        },
        "eigensolver": {
            "requested_modes": requested_modes,
            "sigma": sigma,
            "tolerance": tolerance,
            "max_iterations": max_iterations,
        },
        "matching": {
            "probe_grid": probe_grid,
            "probe_bounds": probe_bounds,
            "hole_exclusion_radii": hole_exclusion_radii,
            "minimum_mac": minimum_mac,
            "cluster_relative_gap": cluster_relative_gap,
        },
        "selection": {
            "frequency_band": frequency_band,
            "minimum_boundary_participation": minimum_boundary_participation,
            "weights": {
                "extrapolated_frequency": weight_frequency,
                "mesh_uncertainty": weight_uncertainty,
                "boundary_participation": weight_boundary,
            },
        },
        "raw": problem,
    }


def run_gmsh(geometry_path: Path, mesh_size: float, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "gmsh",
        "-setnumber",
        "lc",
        format_float(mesh_size),
        "-2",
        str(geometry_path),
        "-format",
        "msh4",
        "-o",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        fail(f"Gmsh failed for h={mesh_size}: {result.stderr or result.stdout}")


def signed_triangle_areas(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    p0 = points[triangles[:, 0]]
    p1 = points[triangles[:, 1]]
    p2 = points[triangles[:, 2]]
    return 0.5 * (
        (p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
        - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])
    )


def load_mesh_level(level: int, mesh_size: float, mesh_path: Path, output_dir: Path) -> MeshLevel:
    msh = meshio.read(mesh_path)
    points = np.asarray(msh.points[:, :2], dtype=float)
    if points.shape[1] != 2:
        fail(f"{mesh_path} does not contain 2D point coordinates.")

    triangles_all = np.asarray(msh.get_cells_type("triangle"), dtype=np.int32)
    lines_all = np.asarray(msh.get_cells_type("line"), dtype=np.int32)
    triangle_tags_all = np.abs(np.asarray(msh.get_cell_data("gmsh:physical", "triangle"), dtype=np.int32))
    line_tags_all = np.abs(np.asarray(msh.get_cell_data("gmsh:physical", "line"), dtype=np.int32))

    if triangles_all.size == 0 or lines_all.size == 0:
        fail(f"{mesh_path} is missing triangle or line cells.")
    if triangle_tags_all.shape[0] != triangles_all.shape[0] or line_tags_all.shape[0] != lines_all.shape[0]:
        fail(f"{mesh_path} has inconsistent physical-tag lengths.")

    surface_tags = sorted(int(v) for v in np.unique(triangle_tags_all))
    boundary_tags = sorted(int(v) for v in np.unique(line_tags_all))
    if SURFACE_TAG not in surface_tags or BOUNDARY_TAG not in boundary_tags:
        fail(f"{mesh_path} did not preserve physical tags {SURFACE_TAG} and {BOUNDARY_TAG}.")

    triangles = triangles_all[triangle_tags_all == SURFACE_TAG].copy()
    boundary_lines = lines_all[line_tags_all == BOUNDARY_TAG].copy()
    triangle_tags = triangle_tags_all[triangle_tags_all == SURFACE_TAG].copy()
    boundary_line_tags = line_tags_all[line_tags_all == BOUNDARY_TAG].copy()
    if triangles.size == 0 or boundary_lines.size == 0:
        fail(f"{mesh_path} does not contain cells with required physical tags.")

    areas = signed_triangle_areas(points, triangles)
    if np.any(np.isclose(areas, 0.0)):
        fail(f"{mesh_path} contains degenerate triangles.")
    negative = areas < 0.0
    if np.any(negative):
        triangles[negative, [1, 2]] = triangles[negative, [2, 1]]
        areas = signed_triangle_areas(points, triangles)
    if np.any(areas <= 0.0):
        fail(f"{mesh_path} contains non-positive triangle orientations after reorientation.")

    mesh = MeshTri(points.T, triangles.T, sort_t=False).oriented()
    if np.any(mesh.orientation() <= 0):
        fail(f"{mesh_path} contains invalid triangle orientations in scikit-fem.")

    facet_lookup = {tuple(sorted((int(a), int(b)))): i for i, (a, b) in enumerate(mesh.facets.T)}
    boundary_facets: list[int] = []
    for edge in boundary_lines:
        key = tuple(sorted((int(edge[0]), int(edge[1]))))
        if key not in facet_lookup:
            fail(f"{mesh_path} boundary edge {key} is not present in the triangle connectivity.")
        boundary_facets.append(facet_lookup[key])
    boundary_facets_arr = np.asarray(boundary_facets, dtype=np.int32)
    if len(np.unique(boundary_facets_arr)) != boundary_facets_arr.size:
        fail(f"{mesh_path} has duplicate physical-boundary facets.")

    mesh_boundary = np.sort(mesh.boundary_facets())
    if not np.array_equal(np.sort(boundary_facets_arr), mesh_boundary):
        fail(f"{mesh_path} physical boundary tag {BOUNDARY_TAG} does not cover the full mesh boundary.")

    rel_path = str(mesh_path.relative_to(output_dir))
    return MeshLevel(
        level=level,
        h=float(mesh_size),
        path=mesh_path,
        rel_path=rel_path,
        points=points,
        triangles=triangles,
        triangle_tags=triangle_tags,
        boundary_lines=boundary_lines,
        boundary_tags=boundary_line_tags,
        mesh=mesh,
        boundary_facets=boundary_facets_arr,
        n_vertices=int(points.shape[0]),
        n_triangles=int(triangles.shape[0]),
        n_boundary_lines=int(boundary_lines.shape[0]),
        surface_tags=surface_tags,
        boundary_tag_values=boundary_tags,
    )


def sparse_symmetry_error(matrix: sp.spmatrix) -> float:
    diff = matrix - matrix.T
    return float(spla.norm(diff))


def validate_spd(matrix: sp.spmatrix, name: str) -> None:
    symmetry_error = sparse_symmetry_error(matrix)
    matrix_norm = float(spla.norm(matrix))
    if symmetry_error > 1.0e-10 * max(1.0, matrix_norm):
        fail(f"{name} is not symmetric enough: error={symmetry_error:.3e}.")
    smallest = float(
        spla.eigsh(matrix, k=1, which="SA", return_eigenvectors=False, tol=1.0e-10, maxiter=20000)[0]
    )
    if not math.isfinite(smallest) or smallest <= 0.0:
        fail(f"{name} is not positive-definite; smallest eigenvalue={smallest}.")


def assemble_operators(level: MeshLevel, material: dict) -> tuple[sp.csr_matrix, sp.csr_matrix, sp.csr_matrix]:
    basis = Basis(level.mesh, ElementTriP1())
    facet_basis = FacetBasis(level.mesh, ElementTriP1(), facets=level.boundary_facets)
    tensor = material["tensor"]
    foundation = material["foundation"]
    density = material["density"]
    robin_alpha = material["robin_alpha"]

    @BilinearForm
    def stiffness_grad(u, v, _):
        gu = grad(u)
        gv = grad(v)
        return gv[0] * (tensor[0, 0] * gu[0] + tensor[0, 1] * gu[1]) + gv[1] * (
            tensor[1, 0] * gu[0] + tensor[1, 1] * gu[1]
        )

    @BilinearForm
    def stiffness_foundation(u, v, _):
        return foundation * u * v

    @BilinearForm
    def mass_form(u, v, _):
        return density * u * v

    @BilinearForm
    def robin_form(u, v, _):
        return robin_alpha * u * v

    grad_matrix = asm(stiffness_grad, basis).tocsr()
    foundation_matrix = asm(stiffness_foundation, basis).tocsr()
    robin_matrix = asm(robin_form, facet_basis).tocsr()
    stiffness = (grad_matrix + foundation_matrix + robin_matrix).tocsr()
    mass = asm(mass_form, basis).tocsr()

    validate_spd(stiffness, f"stiffness matrix on mesh level {level.level}")
    validate_spd(mass, f"mass matrix on mesh level {level.level}")
    return stiffness, mass, robin_matrix


def solve_modes(
    level: MeshLevel,
    material: dict,
    eigensolver: dict,
) -> tuple[SpectralLevel, sp.csr_matrix, sp.csr_matrix, sp.csr_matrix]:
    stiffness, mass, robin_matrix = assemble_operators(level, material)
    n = stiffness.shape[0]
    k = eigensolver["requested_modes"]
    if n <= k + 1:
        fail(f"Mesh level {level.level} has too few degrees of freedom ({n}) for {k} sparse modes.")

    v0 = np.linspace(1.0, 2.0, n, dtype=float)
    eigvals, eigvecs = spla.eigsh(
        stiffness,
        k=k,
        M=mass,
        sigma=eigensolver["sigma"],
        which="LM",
        tol=eigensolver["tolerance"],
        maxiter=eigensolver["max_iterations"],
        v0=v0,
    )
    eigvals = np.real_if_close(eigvals, tol=1000)
    eigvecs = np.real_if_close(eigvecs, tol=1000)
    if np.iscomplexobj(eigvals) or np.iscomplexobj(eigvecs):
        fail(f"Mesh level {level.level} returned complex eigenpairs.")
    eigvals = np.asarray(eigvals, dtype=float)
    eigvecs = np.asarray(eigvecs, dtype=float)

    order = np.argsort(eigvals)
    eigvals = eigvals[order]
    eigvecs = eigvecs[:, order]
    if np.any(eigvals <= 0.0):
        fail(f"Mesh level {level.level} has non-positive eigenvalues.")

    for j in range(eigvecs.shape[1]):
        vec = eigvecs[:, j]
        anchor = int(np.argmax(np.abs(vec)))
        if vec[anchor] < 0.0:
            eigvecs[:, j] = -vec

    frequencies = np.sqrt(eigvals) / (2.0 * math.pi)
    residuals = np.empty(k, dtype=float)
    boundary_participation = np.empty(k, dtype=float)
    for j in range(k):
        vec = eigvecs[:, j]
        au = stiffness @ vec
        mu = mass @ vec
        residual = au - eigvals[j] * mu
        denom = np.linalg.norm(au) + abs(eigvals[j]) * np.linalg.norm(mu)
        residuals[j] = np.linalg.norm(residual) / max(denom, np.finfo(float).tiny)
        if residuals[j] > RESIDUAL_TOL:
            fail(
                f"Eigenpair residual on mesh level {level.level}, mode {j} exceeds tolerance: "
                f"{residuals[j]:.3e} > {RESIDUAL_TOL:.3e}."
            )
        stiffness_energy = float(vec @ au)
        robin_energy = float(vec @ (robin_matrix @ vec))
        if stiffness_energy <= 0.0:
            fail(f"Mode {j} on mesh level {level.level} has non-positive stiffness energy.")
        boundary_participation[j] = robin_energy / stiffness_energy

    gaps = local_relative_gaps(frequencies)
    return (
        SpectralLevel(
            level=level.level,
            h=level.h,
            eigenvalues=eigvals,
            frequencies=frequencies,
            vectors=eigvecs,
            residuals=residuals,
            probe_vectors=np.empty((k, 0), dtype=float),
            boundary_participation=boundary_participation,
            local_relative_gaps=gaps,
        ),
        stiffness,
        mass,
        robin_matrix,
    )


def local_relative_gaps(values: np.ndarray) -> np.ndarray:
    out = np.full(values.shape, np.inf, dtype=float)
    for i in range(values.size):
        gaps = []
        if i > 0:
            gaps.append(abs(values[i] - values[i - 1]) / values[i])
        if i + 1 < values.size:
            gaps.append(abs(values[i + 1] - values[i]) / values[i])
        if gaps:
            out[i] = min(gaps)
    return out


def build_probe_points(problem: dict, geometry: GeometrySpec, levels: Iterable[MeshLevel]) -> np.ndarray:
    bounds = problem["matching"]["probe_bounds"]
    nx, ny = problem["matching"]["probe_grid"]
    radii = problem["matching"]["hole_exclusion_radii"]
    xs = np.linspace(bounds[0], bounds[1], int(nx))
    ys = np.linspace(bounds[2], bounds[3], int(ny))
    xx, yy = np.meshgrid(xs, ys, indexing="xy")
    points = np.column_stack([xx.ravel(), yy.ravel()])

    inside_rect = (
        (points[:, 0] >= geometry.x0)
        & (points[:, 0] <= geometry.x0 + geometry.width)
        & (points[:, 1] >= geometry.y0)
        & (points[:, 1] <= geometry.y0 + geometry.height)
    )
    outside_holes = np.ones(points.shape[0], dtype=bool)
    for center, radius in zip(geometry.hole_centers, radii, strict=True):
        dx = points[:, 0] - center[0]
        dy = points[:, 1] - center[1]
        outside_holes &= dx * dx + dy * dy > radius * radius
    candidate = points[inside_rect & outside_holes]
    if candidate.size == 0:
        fail("Probe grid has no usable points after geometric exclusion.")

    common_mask = np.ones(candidate.shape[0], dtype=bool)
    for level in levels:
        finder = level.mesh.element_finder()
        for i, (x, y) in enumerate(candidate):
            if not common_mask[i]:
                continue
            try:
                finder(np.array([x]), np.array([y]))
            except ValueError:
                common_mask[i] = False
    probes = candidate[common_mask]
    if probes.size == 0:
        fail("No common probe points remain after mesh-domain validation.")
    return probes


def sample_modes(level: MeshLevel, spectral: SpectralLevel, probes: np.ndarray) -> SpectralLevel:
    basis = Basis(level.mesh, ElementTriP1())
    probe_op = basis.probes(probes.T).tocsr()
    values = probe_op @ spectral.vectors
    values = np.asarray(values.T, dtype=float)
    for i in range(values.shape[0]):
        norm = float(np.linalg.norm(values[i]))
        if norm <= 0.0:
            fail(f"Mode {i} on mesh level {level.level} has zero probe norm.")
        values[i] /= norm
    spectral.probe_vectors = values
    return spectral


def match_levels(left: SpectralLevel, right: SpectralLevel) -> list[dict]:
    correlation = np.abs(left.probe_vectors @ right.probe_vectors.T)
    row_ind, col_ind = opt.linear_sum_assignment(-correlation)
    if row_ind.size != left.probe_vectors.shape[0] or col_ind.size != right.probe_vectors.shape[0]:
        fail(f"Mode assignment between levels {left.level} and {right.level} is not one-to-one.")
    if not np.array_equal(np.sort(row_ind), np.arange(left.probe_vectors.shape[0])):
        fail(f"Level {left.level} assignment is incomplete.")
    if not np.array_equal(np.sort(col_ind), np.arange(right.probe_vectors.shape[0])):
        fail(f"Level {right.level} assignment is incomplete.")

    matches: list[dict] = []
    for from_mode, to_mode in sorted(zip(row_ind.tolist(), col_ind.tolist(), strict=True)):
        inner = float(correlation[from_mode, to_mode])
        matches.append(
            {
                "from_level": left.level,
                "to_level": right.level,
                "from_mode": from_mode,
                "to_mode": to_mode,
                "mac": inner * inner,
            }
        )
    return matches


def fit_track(mesh_sizes: np.ndarray, frequencies: np.ndarray) -> tuple[float, float, float]:
    lower = np.array([np.finfo(float).tiny, -np.inf, 0.5], dtype=float)
    upper = np.array([np.inf, np.inf, 4.0], dtype=float)

    def residual(params: np.ndarray) -> np.ndarray:
        f_inf, c, p = params
        return f_inf + c * np.power(mesh_sizes, p) - frequencies

    best_result: opt.OptimizeResult | None = None
    span = float(mesh_sizes[0] ** 2 - mesh_sizes[-1] ** 2)
    base_c = float((frequencies[0] - frequencies[-1]) / span) if abs(span) > 0.0 else 0.0
    for p0 in (0.75, 1.5, 2.5, 3.5):
        x0 = np.array([max(frequencies[-1] * 0.98, np.finfo(float).tiny), base_c, p0], dtype=float)
        result = opt.least_squares(residual, x0=x0, bounds=(lower, upper), method="trf")
        if not result.success:
            continue
        if best_result is None or result.cost < best_result.cost:
            best_result = result
    if best_result is None:
        fail("Bounded nonlinear least-squares fit failed for a track.")

    f_inf, _, p = (float(v) for v in best_result.x)
    if not (0.5 <= p <= 4.0):
        fail("Fitted convergence order p violated the protocol bounds.")
    if f_inf <= 0.0:
        fail("Fitted extrapolated frequency is non-positive.")
    uncertainty = abs(float(frequencies[-1]) - f_inf) / f_inf
    return f_inf, p, uncertainty


def normalize_column(values: np.ndarray, lower_better: bool) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    vmin = float(np.min(values))
    vmax = float(np.max(values))
    if math.isclose(vmin, vmax, rel_tol=0.0, abs_tol=0.0):
        return np.zeros_like(values)
    scaled = (values - vmin) / (vmax - vmin)
    return scaled if lower_better else 1.0 - scaled


def write_manifest(path: Path, levels: list[MeshLevel]) -> None:
    payload = {
        "meshes": [
            {
                "level": level.level,
                "h": level.h,
                "path": level.rel_path,
                "n_vertices": level.n_vertices,
                "n_triangles": level.n_triangles,
                "n_boundary_lines": level.n_boundary_lines,
                "surface_tags": level.surface_tags,
                "boundary_tags": level.boundary_tag_values,
            }
            for level in levels
        ]
    }
    write_json(path, payload)


def write_modal_spectra(path: Path, spectra: list[SpectralLevel]) -> None:
    with path.open("w", newline="", encoding="ascii") as handle:
        writer = csv.writer(handle)
        writer.writerow(["level", "h", "mode_index", "eigenvalue", "frequency", "boundary_participation"])
        for spectral in spectra:
            for i in range(spectral.eigenvalues.size):
                writer.writerow(
                    [
                        spectral.level,
                        format_float(spectral.h),
                        i,
                        format_float(float(spectral.eigenvalues[i])),
                        format_float(float(spectral.frequencies[i])),
                        format_float(float(spectral.boundary_participation[i])),
                    ]
                )


def write_matches(path: Path, matches: list[dict]) -> None:
    with path.open("w", newline="", encoding="ascii") as handle:
        writer = csv.writer(handle)
        writer.writerow(["from_level", "to_level", "from_mode", "to_mode", "mac"])
        for row in matches:
            writer.writerow(
                [
                    row["from_level"],
                    row["to_level"],
                    row["from_mode"],
                    row["to_mode"],
                    format_float(row["mac"]),
                ]
            )


def write_track_summary(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="ascii") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "track_id",
                "coarse_mode",
                "middle_mode",
                "fine_mode",
                "minimum_mac",
                "extrapolated_frequency",
                "order_p",
                "uncertainty",
                "boundary_participation",
                "eligible",
                "selection_score",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    row["track_id"],
                    row["coarse_mode"],
                    row["middle_mode"],
                    row["fine_mode"],
                    format_float(row["minimum_mac"]),
                    format_float(row["extrapolated_frequency"]),
                    format_float(row["order_p"]),
                    format_float(row["uncertainty"]),
                    format_float(row["boundary_participation"]),
                    "true" if row["eligible"] else "false",
                    "" if row["selection_score"] is None else format_float(row["selection_score"]),
                ]
            )


def choose_track(rows: list[dict], weights: dict) -> tuple[dict, list[dict]]:
    eligible_rows = [row for row in rows if row["eligible"]]
    if not eligible_rows:
        fail("No eligible tracks survived the MAC, frequency-band, and boundary-participation filters.")

    freq_values = np.array([row["extrapolated_frequency"] for row in eligible_rows], dtype=float)
    unc_values = np.array([row["uncertainty"] for row in eligible_rows], dtype=float)
    bnd_values = np.array([row["boundary_participation"] for row in eligible_rows], dtype=float)

    freq_norm = normalize_column(freq_values, lower_better=True)
    unc_norm = normalize_column(unc_values, lower_better=True)
    bnd_norm = normalize_column(bnd_values, lower_better=False)

    for row, nf, nu, nb in zip(eligible_rows, freq_norm, unc_norm, bnd_norm, strict=True):
        row["selection_score"] = (
            weights["extrapolated_frequency"] * float(nf)
            + weights["mesh_uncertainty"] * float(nu)
            + weights["boundary_participation"] * float(nb)
        )

    selected = min(eligible_rows, key=lambda row: (row["selection_score"], row["coarse_mode"]))
    return selected, eligible_rows


def write_answer(path: Path, selected: dict) -> dict:
    answer = {
        "selected_track_id": int(selected["track_id"]),
        "selected_extrapolated_frequency": float(selected["extrapolated_frequency"]),
        "selected_uncertainty": float(selected["uncertainty"]),
        "selected_boundary_participation": float(selected["boundary_participation"]),
        "selected_minimum_mac": float(selected["minimum_mac"]),
    }
    write_json(path, answer)
    return answer


def generate_report(
    path: Path,
    geometry_path: Path,
    levels: list[MeshLevel],
    spectra: list[SpectralLevel],
    probes: np.ndarray,
    matches01: list[dict],
    matches12: list[dict],
    rows: list[dict],
    selected: dict,
    eligible_rows: list[dict],
    problem: dict,
) -> None:
    second = None
    ordered_eligible = sorted(eligible_rows, key=lambda row: (row["selection_score"], row["coarse_mode"]))
    if len(ordered_eligible) > 1:
        second = ordered_eligible[1]

    gmsh_lines = [
        f"`gmsh -setnumber lc {format_float(level.h)} -2 {geometry_path} -format msh4 -o {level.path}`"
        for level in levels
    ]
    residual_max = max(float(np.max(s.residuals)) for s in spectra)
    mac_threshold = problem["matching"]["minimum_mac"]
    gap_threshold = problem["matching"]["cluster_relative_gap"]
    selected_level2 = spectra[2]
    selected_gap = float(selected_level2.local_relative_gaps[selected["fine_mode"]])

    comparison_line = (
        f"Track {selected['track_id']} was chosen with score {selected['selection_score']:.6g}. "
        f"The next eligible competitor was track {second['track_id']} with score {second['selection_score']:.6g}."
        if second is not None
        else f"Track {selected['track_id']} was the only eligible track."
    )

    text = "\n".join(
        [
            "# Tracked membrane eigenmodes",
            "",
            "## Workflow",
            f"- Gmsh calls: {gmsh_lines[0]}, {gmsh_lines[1]}, {gmsh_lines[2]}.",
            "- `meshio.read` imported each `.msh` file, preserved triangle connectivity for physical surface tag `11`, preserved line connectivity for physical boundary tag `21`, and the pipeline canonicalized boundary physical tags by absolute value before validation because Gmsh-orientated line entities may carry a negative sign in `gmsh:physical`.",
            "- `scikit-fem` assembled continuous P1 triangular operators: the full anisotropic tensor term `grad(v)^T K grad(u)`, the foundation term, the Robin boundary term on every tag-`21` facet, and the consistent mass matrix with no essential boundary conditions.",
            (
                "- `scipy.sparse.linalg.eigsh` solved the sparse generalized eigenproblem with "
                f"`sigma={problem['eigensolver']['sigma']}`, `which='LM'`, "
                f"`tol={problem['eigensolver']['tolerance']}`, `maxiter={problem['eigensolver']['max_iterations']}`, "
                "and deterministic `v0 = np.linspace(1.0, 2.0, n)`."
            ),
            (
                "- The common comparison grid used "
                f"{probes.shape[0]} probe points after keeping the protocol endpoints, excluding the two hole radii, "
                "and intersecting the evaluable points across all three unstructured meshes."
            ),
            "",
            "## Validation",
            "- Triangle signed areas were reoriented to positive orientation and checked again after constructing the `scikit-fem` mesh.",
            "- Physical tags `11` and `21` were required in every mesh, and the tag-`21` lines had to match the full discrete boundary exactly.",
            "- The assembled stiffness and consistent mass operators were checked for symmetry and positive definiteness before eigensolving.",
            (
                "- Every eigenpair satisfied the relative residual criterion "
                f"`||Au - lambda Mu|| / (||Au|| + |lambda| ||Mu||) <= {RESIDUAL_TOL}`; "
                f"the maximum observed residual was `{residual_max:.3e}`."
            ),
            "- Consecutive-mesh matching used `scipy.optimize.linear_sum_assignment` on the absolute probe inner-product matrix and was validated as a global one-to-one assignment.",
            "- Each three-mesh frequency track was fit with bounded nonlinear least squares for `f(h) = f_inf + c h^p` under `0.5 <= p <= 4.0`, and the selected answer was checked against its `track_summary.csv` row.",
            "",
            "## Decision",
            (
                f"- The selected track is `{selected['track_id']}` "
                f"(coarse/middle/fine modes `{selected['coarse_mode']}/{selected['middle_mode']}/{selected['fine_mode']}`)."
            ),
            (
                f"- Extrapolated frequency `{selected['extrapolated_frequency']:.10f}`, "
                f"uncertainty `{selected['uncertainty']:.6e}`, "
                f"boundary participation `{selected['boundary_participation']:.6f}`, "
                f"minimum MAC `{selected['minimum_mac']:.6f}`."
            ),
            f"- {comparison_line}",
            (
                "- The selection quantities play distinct roles: extrapolated frequency ranks the asymptotic low-frequency preference, "
                "mesh uncertainty penalizes poor three-level convergence, and boundary participation rewards modes whose stiffness energy is materially concentrated on the Robin boundary."
            ),
            "",
            "## Limitations",
            (
                f"- The finest-mesh local relative spectral gap for the selected mode was `{selected_gap:.6f}`; "
                f"the protocol cluster diagnostic threshold was `{gap_threshold:.6f}`. "
                "This gap is reported as a tracking-stability diagnostic and is not itself part of the eligibility score."
            ),
            "- The common-grid tracking suppresses sign ambiguity and gives a mesh-independent comparison basis, but it does not remove all risk from genuinely clustered modes or from geometric approximation error near curved holes.",
            "- The supplied material tensor, density, foundation stiffness, and Robin parameter are treated as exact inputs; their physical uncertainty is not propagated into the mode-selection score.",
        ]
    )
    path.write_text(text + "\n", encoding="ascii")


def validate_answer(selected: dict, answer: dict, rows: list[dict]) -> None:
    row = rows[selected["track_id"]]
    if row["track_id"] != answer["selected_track_id"]:
        fail("Selected answer track_id does not match track_summary.csv.")
    checks = {
        "selected_extrapolated_frequency": row["extrapolated_frequency"],
        "selected_uncertainty": row["uncertainty"],
        "selected_boundary_participation": row["boundary_participation"],
        "selected_minimum_mac": row["minimum_mac"],
    }
    for key, ref in checks.items():
        value = float(answer[key])
        if not math.isclose(value, float(ref), rel_tol=0.0, abs_tol=1.0e-14):
            fail(f"{key} does not agree with the selected track row.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Tracked anisotropic membrane eigenmode workflow.")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    data_dir = args.data_dir.resolve()
    output_dir = args.output_dir.resolve()
    geometry_path = data_dir / "geometry.geo"
    problem_path = data_dir / "problem.json"
    if not geometry_path.is_file() or not problem_path.is_file():
        fail("data-dir must contain geometry.geo and problem.json.")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "intermediate").mkdir(parents=True, exist_ok=True)
    copy_self(output_dir)

    geometry = parse_geometry(geometry_path)
    problem = load_problem(problem_path)

    levels: list[MeshLevel] = []
    for i, h in enumerate(problem["mesh_sizes"].tolist()):
        mesh_path = output_dir / "intermediate" / f"mesh_level_{i}.msh"
        run_gmsh(geometry_path, float(h), mesh_path)
        levels.append(load_mesh_level(i, float(h), mesh_path, output_dir))

    write_manifest(output_dir / "intermediate" / "mesh_manifest.json", levels)

    probes = build_probe_points(problem, geometry, levels)

    spectra: list[SpectralLevel] = []
    assembled: list[tuple[sp.csr_matrix, sp.csr_matrix, sp.csr_matrix]] = []
    for level in levels:
        spectral, stiffness, mass, robin = solve_modes(level, problem["material"], problem["eigensolver"])
        spectral = sample_modes(level, spectral, probes)
        spectra.append(spectral)
        assembled.append((stiffness, mass, robin))

    write_modal_spectra(output_dir / "intermediate" / "modal_spectra.csv", spectra)

    matches01 = match_levels(spectra[0], spectra[1])
    matches12 = match_levels(spectra[1], spectra[2])
    all_matches = matches01 + matches12
    write_matches(output_dir / "intermediate" / "mode_matches.csv", all_matches)

    map01 = {row["from_mode"]: row for row in matches01}
    map12 = {row["from_mode"]: row for row in matches12}
    rows: list[dict] = []
    for coarse_mode in range(problem["eigensolver"]["requested_modes"]):
        middle_row = map01[coarse_mode]
        fine_row = map12[middle_row["to_mode"]]
        middle_mode = int(middle_row["to_mode"])
        fine_mode = int(fine_row["to_mode"])
        frequencies = np.array(
            [
                spectra[0].frequencies[coarse_mode],
                spectra[1].frequencies[middle_mode],
                spectra[2].frequencies[fine_mode],
            ],
            dtype=float,
        )
        f_inf, order_p, uncertainty = fit_track(problem["mesh_sizes"], frequencies)
        minimum_mac = float(min(middle_row["mac"], fine_row["mac"]))
        boundary_participation = float(spectra[2].boundary_participation[fine_mode])
        band = problem["selection"]["frequency_band"]
        eligible = (
            minimum_mac >= problem["matching"]["minimum_mac"]
            and band[0] <= f_inf <= band[1]
            and boundary_participation >= problem["selection"]["minimum_boundary_participation"]
        )
        rows.append(
            {
                "track_id": coarse_mode,
                "coarse_mode": coarse_mode,
                "middle_mode": middle_mode,
                "fine_mode": fine_mode,
                "minimum_mac": minimum_mac,
                "extrapolated_frequency": f_inf,
                "order_p": order_p,
                "uncertainty": uncertainty,
                "boundary_participation": boundary_participation,
                "eligible": bool(eligible),
                "selection_score": None,
            }
        )

    selected, eligible_rows = choose_track(rows, problem["selection"]["weights"])
    write_track_summary(output_dir / "intermediate" / "track_summary.csv", rows)
    answer = write_answer(output_dir / "answer.json", selected)
    validate_answer(selected, answer, rows)

    generate_report(
        output_dir / "report.md",
        geometry_path=geometry_path,
        levels=levels,
        spectra=spectra,
        probes=probes,
        matches01=matches01,
        matches12=matches12,
        rows=rows,
        selected=selected,
        eligible_rows=eligible_rows,
        problem=problem,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # pragma: no cover
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
