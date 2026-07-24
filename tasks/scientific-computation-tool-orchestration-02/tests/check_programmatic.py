#!/usr/bin/env python3
import argparse
import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import meshio
import numpy as np
from scipy.optimize import least_squares, linear_sum_assignment
from scipy.sparse.linalg import eigsh
from skfem import Basis, BilinearForm, FacetBasis, MeshTri, asm
from skfem.element import ElementTriP1
from skfem.helpers import grad


WEIGHTS = {
    "canonical_science": 30,
    "canonical_answer": 20,
    "canonical_rerun_science": 16,
    "density_perturbation_science": 17,
    "tensor_perturbation_science": 17,
}
CANONICAL_ANSWER = {
    "selected_track_id": 1,
    "selected_extrapolated_frequency": 0.4099795,
    "selected_uncertainty": 0.00110582,
    "selected_boundary_participation": 0.544841,
    "selected_minimum_mac": 0.9997697,
}
TABLE_RTOL = 2e-8
TABLE_ATOL = 2e-10
ANSWER_RTOL = 2e-6
ANSWER_ATOL = 2e-8


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_table(path, columns):
    try:
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != columns:
                return None
            rows = list(reader)
        return rows if rows else None
    except Exception:
        return None


def close(a, b, rtol=TABLE_RTOL, atol=TABLE_ATOL):
    try:
        return math.isfinite(float(a)) and math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=atol)
    except Exception:
        return False


def parse_bool(value):
    text = str(value).strip().lower()
    if text in {"true", "1"}:
        return True
    if text in {"false", "0"}:
        return False
    raise ValueError("invalid CSV boolean")


def parse_mesh(path, h):
    raw = meshio.read(path)
    triangles = np.asarray(raw.get_cells_type("triangle"), dtype=int)
    lines = np.asarray(raw.get_cells_type("line"), dtype=int)
    tri_tags = np.asarray(raw.get_cell_data("gmsh:physical", "triangle"), dtype=int)
    line_tags = np.asarray(raw.get_cell_data("gmsh:physical", "line"), dtype=int)
    points0 = np.asarray(raw.points[:, :2], dtype=float)
    if len(triangles) == 0 or len(lines) == 0:
        raise ValueError("missing required cells")
    if set(np.unique(tri_tags)) != {11} or set(np.unique(line_tags)) != {21}:
        raise ValueError("wrong physical tags")
    signed0 = np.cross(
        points0[triangles[:, 1]] - points0[triangles[:, 0]],
        points0[triangles[:, 2]] - points0[triangles[:, 0]],
    )
    if np.any(signed0 <= 1e-14):
        raise ValueError("triangles must be positively oriented and nondegenerate")
    centroids = points0[triangles].mean(axis=1)
    if (
        np.any(points0[:, 0] < -1e-10) or np.any(points0[:, 0] > 2.4 + 1e-10)
        or np.any(points0[:, 1] < -1e-10) or np.any(points0[:, 1] > 1.6 + 1e-10)
        or np.any((centroids[:, 0] - 0.78) ** 2 + (centroids[:, 1] - 0.82) ** 2 < 0.23 ** 2)
        or np.any((centroids[:, 0] - 1.73) ** 2 + (centroids[:, 1] - 0.57) ** 2 < 0.17 ** 2)
    ):
        raise ValueError("mesh does not conform to the perforated rectangle")
    edge_lengths = np.concatenate([
        np.linalg.norm(points0[triangles[:, 1]] - points0[triangles[:, 0]], axis=1),
        np.linalg.norm(points0[triangles[:, 2]] - points0[triangles[:, 1]], axis=1),
        np.linalg.norm(points0[triangles[:, 0]] - points0[triangles[:, 2]], axis=1),
    ])
    if edge_lengths.max() > 1.55 * float(h):
        raise ValueError("mesh does not conform to the prescribed size level")
    boundary_points = points0[np.unique(lines)]
    outer = (
        np.isclose(boundary_points[:, 0], 0.0, atol=1e-7)
        | np.isclose(boundary_points[:, 0], 2.4, atol=1e-7)
        | np.isclose(boundary_points[:, 1], 0.0, atol=1e-7)
        | np.isclose(boundary_points[:, 1], 1.6, atol=1e-7)
    )
    circle1 = np.isclose(
        np.hypot(boundary_points[:, 0] - 0.78, boundary_points[:, 1] - 0.82), 0.23, atol=2e-6
    )
    circle2 = np.isclose(
        np.hypot(boundary_points[:, 0] - 1.73, boundary_points[:, 1] - 0.57), 0.17, atol=2e-6
    )
    if not np.all(outer | circle1 | circle2):
        raise ValueError("tagged boundary does not match the visible geometry")
    used = np.unique(triangles)
    remap = -np.ones(len(points0), dtype=int)
    remap[used] = np.arange(len(used))
    points = points0[used]
    triangles = remap[triangles]
    mesh = MeshTri(points.T, triangles.T)
    boundary_pairs = {tuple(sorted(map(int, pair))) for pair in remap[lines] if np.all(remap[pair] >= 0)}
    actual_pairs = {
        tuple(sorted(map(int, mesh.facets[:, index])))
        for index in mesh.boundary_facets()
    }
    if boundary_pairs != actual_pairs:
        raise ValueError("tag-21 lines do not equal the finite-element boundary facets")
    return mesh, {
        "n_vertices": len(points),
        "n_triangles": len(triangles),
        "n_boundary_lines": len(lines),
    }


def assemble_reference(mesh, cfg):
    tensor = np.asarray(cfg["material"]["tensor"], dtype=float)
    density = float(cfg["material"]["density"])
    foundation = float(cfg["material"]["foundation"])
    alpha = float(cfg["material"]["robin_alpha"])
    if not np.allclose(tensor, tensor.T) or np.linalg.eigvalsh(tensor).min() <= 0:
        raise ValueError("invalid material tensor")
    basis = Basis(mesh, ElementTriP1(), intorder=4)
    fbasis = FacetBasis(mesh, ElementTriP1(), facets=mesh.boundary_facets(), intorder=4)

    @BilinearForm
    def stiffness(u, v, w):
        gu, gv = grad(u), grad(v)
        return (
            tensor[0, 0] * gu[0] * gv[0]
            + tensor[0, 1] * gu[1] * gv[0]
            + tensor[1, 0] * gu[0] * gv[1]
            + tensor[1, 1] * gu[1] * gv[1]
            + foundation * u * v
        )

    @BilinearForm
    def mass(u, v, w):
        return density * u * v

    @BilinearForm
    def robin(u, v, w):
        return alpha * u * v

    volume = asm(stiffness, basis)
    boundary = asm(robin, fbasis)
    a = volume + boundary
    m = asm(mass, basis)
    for matrix in (a, m):
        asym = matrix - matrix.T
        if np.max(np.abs(asym.data), initial=0.0) > 1e-10:
            raise ValueError("nonsymmetric operator")
        if eigsh(
            matrix, k=1, which="SA", return_eigenvectors=False, tol=1e-9,
            v0=np.linspace(1.0, 2.0, matrix.shape[0]),
        )[0] <= 0:
            raise ValueError("operator is not positive definite")
    control = cfg["eigensolver"]
    vals, vecs = eigsh(
        a, k=int(control["requested_modes"]), M=m,
        sigma=float(control["sigma"]), which="LM",
        tol=float(control["tolerance"]), maxiter=int(control["max_iterations"]),
        v0=np.linspace(1.0, 2.0, a.shape[0]),
    )
    order = np.argsort(vals)
    vals, vecs = vals[order], vecs[:, order]
    for j in range(vecs.shape[1]):
        pivot = np.argmax(np.abs(vecs[:, j]))
        if vecs[pivot, j] < 0:
            vecs[:, j] *= -1
        residual = a @ vecs[:, j] - vals[j] * (m @ vecs[:, j])
        denominator = np.linalg.norm(a @ vecs[:, j]) + vals[j] * np.linalg.norm(m @ vecs[:, j])
        if np.linalg.norm(residual) / denominator > 2e-7:
            raise ValueError("eigenpair residual failed")
    participation = np.asarray([
        vecs[:, j] @ (boundary @ vecs[:, j]) / (vecs[:, j] @ (a @ vecs[:, j]))
        for j in range(vecs.shape[1])
    ])
    return basis, vals, vecs, participation


def common_probes(cfg):
    nx, ny = map(int, cfg["matching"]["probe_grid"])
    xmin, xmax, ymin, ymax = map(float, cfg["matching"]["probe_bounds"])
    radius1, radius2 = map(float, cfg["matching"]["hole_exclusion_radii"])
    xx, yy = np.meshgrid(
        np.linspace(xmin, xmax, nx), np.linspace(ymin, ymax, ny), indexing="xy"
    )
    points = np.vstack([xx.ravel(), yy.ravel()])
    excluded = ((points[0] - 0.78) ** 2 + (points[1] - 0.82) ** 2 <= radius1 ** 2)
    excluded |= ((points[0] - 1.73) ** 2 + (points[1] - 0.57) ** 2 <= radius2 ** 2)
    return points[:, ~excluded]


def sample_modes(basis, vectors, probes):
    sampled = np.column_stack([basis.interpolator(vectors[:, j])(probes) for j in range(vectors.shape[1])])
    norms = np.linalg.norm(sampled, axis=0)
    if np.any(norms <= 1e-12):
        raise ValueError("zero sampled mode")
    return sampled / norms


def fit_limit(h, frequency):
    h = np.asarray(h, dtype=float)
    frequency = np.asarray(frequency, dtype=float)
    spread = max(float(np.ptp(frequency)), 1e-5)
    result = least_squares(
        lambda x: x[0] + x[1] * h ** x[2] - frequency,
        [frequency[-1], frequency[0] - frequency[-1], 2.0],
        bounds=([1e-12, -1000 * spread, 0.5], [10 * frequency.max(), 1000 * spread, 4.0]),
        xtol=1e-13, ftol=1e-13, gtol=1e-13, max_nfev=20000,
    )
    if not result.success:
        raise ValueError("fit failed")
    return float(result.x[0]), float(result.x[2])


def normalized(values, reverse=False):
    values = np.asarray(values, dtype=float)
    span = np.ptp(values)
    result = np.zeros_like(values) if span == 0 else (values - values.min()) / span
    return 1.0 - result if reverse and span != 0 else result


def expected_from_meshes(root, cfg):
    inter = root / "intermediate"
    manifest = read_json(inter / "mesh_manifest.json")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("meshes"), list) or len(manifest["meshes"]) != 3:
        raise ValueError("invalid manifest")
    hvals = [float(v) for v in cfg["mesh_sizes"]]
    bases, eigenvalues, frequencies, vectors, parts, sampled = [], [], [], [], [], []
    probes = common_probes(cfg)
    for level, h in enumerate(hvals):
        mesh_path = inter / f"mesh_level_{level}.msh"
        mesh, counts = parse_mesh(mesh_path, h)
        row = manifest["meshes"][level]
        tags_surface = row.get("surface_tags")
        tags_boundary = row.get("boundary_tags")
        surface_array_ok = (
            isinstance(tags_surface, list)
            and all(isinstance(tag, int) and not isinstance(tag, bool) for tag in tags_surface)
            and set(tags_surface) == {11}
        )
        boundary_array_ok = (
            isinstance(tags_boundary, list)
            and all(isinstance(tag, int) and not isinstance(tag, bool) for tag in tags_boundary)
            and set(tags_boundary) == {21}
        )
        if not surface_array_ok or not boundary_array_ok:
            raise ValueError("invalid manifest tags")
        if row.get("level") != level or not close(row.get("h"), h, rtol=0, atol=1e-12):
            raise ValueError("invalid manifest mesh ladder")
        raw_path = Path(str(row.get("path", "")))
        try:
            resolved_path = (root / raw_path).resolve()
        except Exception:
            raise ValueError("invalid manifest path")
        if raw_path.is_absolute() or resolved_path != mesh_path.resolve():
            raise ValueError("invalid manifest path")
        if any(int(row.get(key, -1)) != value for key, value in counts.items()):
            raise ValueError("manifest count mismatch")
        basis, vals, vecs, participation = assemble_reference(mesh, cfg)
        freq = np.sqrt(vals) / (2 * np.pi)
        bases.append(basis)
        eigenvalues.append(vals)
        frequencies.append(freq)
        vectors.append(vecs)
        parts.append(participation)
        sampled.append(sample_modes(basis, vecs, probes))

    spectra = read_table(inter / "modal_spectra.csv", [
        "level", "h", "mode_index", "eigenvalue", "frequency", "boundary_participation"
    ])
    if spectra is None or len(spectra) != 27:
        raise ValueError("invalid spectra")
    indexed_spectra = {(int(r["level"]), int(r["mode_index"])): r for r in spectra}
    if set(indexed_spectra) != {(level, mode) for level in range(3) for mode in range(9)}:
        raise ValueError("incomplete spectra")
    for level in range(3):
        for mode in range(9):
            row = indexed_spectra[(level, mode)]
            if not (
                close(row["h"], hvals[level], rtol=0, atol=1e-12)
                and close(row["eigenvalue"], eigenvalues[level][mode])
                and close(row["frequency"], frequencies[level][mode])
                and close(row["boundary_participation"], parts[level][mode])
            ):
                raise ValueError("spectral mismatch")

    expected_maps, expected_matches = [], {}
    for level in range(2):
        similarity = np.abs(sampled[level].T @ sampled[level + 1])
        source, destination = linear_sum_assignment(-similarity)
        mapping = {
            int(i): (int(j), float(similarity[i, j] ** 2))
            for i, j in zip(source, destination)
        }
        expected_maps.append(mapping)
        expected_matches.update({
            (level, level + 1, i): (j, mac) for i, (j, mac) in mapping.items()
        })
    match_rows = read_table(inter / "mode_matches.csv", [
        "from_level", "to_level", "from_mode", "to_mode", "mac"
    ])
    if match_rows is None or len(match_rows) != 18:
        raise ValueError("invalid matches")
    seen = set()
    for row in match_rows:
        key = (int(row["from_level"]), int(row["to_level"]), int(row["from_mode"]))
        if key not in expected_matches or key in seen:
            raise ValueError("invalid assignment key")
        seen.add(key)
        destination, mac = expected_matches[key]
        if int(row["to_mode"]) != destination or not close(row["mac"], mac):
            raise ValueError("assignment mismatch")
    if seen != set(expected_matches):
        raise ValueError("incomplete assignment")

    track_expected = []
    minimum_mac = float(cfg["matching"]["minimum_mac"])
    band = list(map(float, cfg["selection"]["frequency_band"]))
    minimum_part = float(cfg["selection"]["minimum_boundary_participation"])
    for coarse in range(9):
        middle, mac01 = expected_maps[0][coarse]
        fine, mac12 = expected_maps[1][middle]
        f = [frequencies[0][coarse], frequencies[1][middle], frequencies[2][fine]]
        f_inf, order_p = fit_limit(hvals, f)
        uncertainty = abs(f[-1] - f_inf) / f_inf
        participation = float(parts[2][fine])
        minmac = min(mac01, mac12)
        eligible = minmac >= minimum_mac and band[0] <= f_inf <= band[1] and participation >= minimum_part
        track_expected.append({
            "track_id": coarse, "coarse_mode": coarse, "middle_mode": middle,
            "fine_mode": fine, "minimum_mac": minmac,
            "extrapolated_frequency": f_inf, "order_p": order_p,
            "uncertainty": uncertainty, "boundary_participation": participation,
            "eligible": eligible, "selection_score": math.nan,
        })
    eligible = [row for row in track_expected if row["eligible"]]
    components = [
        normalized([row["extrapolated_frequency"] for row in eligible]),
        normalized([row["uncertainty"] for row in eligible]),
        normalized([row["boundary_participation"] for row in eligible], reverse=True),
    ]
    weights = cfg["selection"]["weights"]
    for index, row in enumerate(eligible):
        row["selection_score"] = (
            float(weights["extrapolated_frequency"]) * components[0][index]
            + float(weights["mesh_uncertainty"]) * components[1][index]
            + float(weights["boundary_participation"]) * components[2][index]
        )
    submitted_tracks = read_table(inter / "track_summary.csv", [
        "track_id", "coarse_mode", "middle_mode", "fine_mode", "minimum_mac",
        "extrapolated_frequency", "order_p", "uncertainty", "boundary_participation",
        "eligible", "selection_score"
    ])
    if submitted_tracks is None or len(submitted_tracks) != 9:
        raise ValueError("invalid tracks")
    submitted_by_id = {int(row["track_id"]): row for row in submitted_tracks}
    if set(submitted_by_id) != set(range(9)):
        raise ValueError("incomplete tracks")
    for expected in track_expected:
        row = submitted_by_id[expected["track_id"]]
        for key in ("coarse_mode", "middle_mode", "fine_mode"):
            if int(row[key]) != expected[key]:
                raise ValueError("track handoff mismatch")
        for key in ("minimum_mac", "extrapolated_frequency", "order_p", "uncertainty", "boundary_participation"):
            if not close(row[key], expected[key]):
                raise ValueError("track quantity mismatch")
        if parse_bool(row["eligible"]) != expected["eligible"]:
            raise ValueError("eligibility mismatch")
        if expected["eligible"]:
            if not close(row["selection_score"], expected["selection_score"]):
                raise ValueError("selection score mismatch")
        elif str(row["selection_score"]).strip() != "":
            raise ValueError("ineligible score must be blank")
    selected = min(eligible, key=lambda row: (row["selection_score"], row["coarse_mode"]))
    rounding = cfg["rounding"]
    answer = {
        "selected_track_id": int(selected["track_id"]),
        "selected_extrapolated_frequency": round(selected["extrapolated_frequency"], int(rounding["frequency"])),
        "selected_uncertainty": round(selected["uncertainty"], int(rounding["frequency"])),
        "selected_boundary_participation": round(selected["boundary_participation"], int(rounding["participation"])),
        "selected_minimum_mac": round(selected["minimum_mac"], int(rounding["mac"])),
    }
    return answer


def answer_matches(root, expected):
    answer = read_json(root / "answer.json")
    if not isinstance(answer, dict) or set(answer) != set(expected):
        return False
    for key, target in expected.items():
        value = answer.get(key)
        if isinstance(target, int):
            if isinstance(value, bool) or value != target:
                return False
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not close(
            value, target, ANSWER_RTOL, ANSWER_ATOL
        ):
            return False
    return True


def validate_science(root, data_dir):
    try:
        cfg = read_json(data_dir / "problem.json")
        if not isinstance(cfg, dict):
            return False, False
        expected = expected_from_meshes(root, cfg)
        return True, answer_matches(root, expected)
    except Exception:
        return False, False


def rerun(pipeline, data_dir, mutation=None):
    if not pipeline.is_file():
        return False
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        copied_data = base / "data"
        shutil.copytree(data_dir, copied_data)
        if mutation is not None:
            cfg = read_json(copied_data / "problem.json")
            mutation(cfg)
            (copied_data / "problem.json").write_text(json.dumps(cfg), encoding="utf-8")
        output = base / "results"
        try:
            process = subprocess.run(
                ["python3", str(pipeline), "--data-dir", str(copied_data), "--output-dir", str(output)],
                text=True, capture_output=True, timeout=190,
            )
        except Exception:
            return False
        if process.returncode != 0:
            return False
        science_ok, answer_ok = validate_science(output, copied_data)
        return science_ok and answer_ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()
    root = Path(args.output)
    data_dir = Path("/home/agent/data")
    science_ok, _ = validate_science(root, data_dir)
    answer_ok = answer_matches(root, CANONICAL_ANSWER)
    pipeline = root / "code" / "pipeline.py"
    checks = {
        "canonical_science": science_ok,
        "canonical_answer": answer_ok,
        "canonical_rerun_science": rerun(pipeline, data_dir),
        "density_perturbation_science": rerun(
            pipeline, data_dir, lambda cfg: cfg["material"].update({"density": 1.93})
        ),
        "tensor_perturbation_science": rerun(
            pipeline, data_dir,
            lambda cfg: (
                cfg["material"]["tensor"][0].__setitem__(1, 0.31),
                cfg["material"]["tensor"][1].__setitem__(0, 0.31),
            ),
        ),
    }
    awarded = sum(WEIGHTS[name] for name, passed in checks.items() if passed)
    result = {
        "score": round(awarded / sum(WEIGHTS.values()), 4),
        "awarded_weight": awarded,
        "total_weight": sum(WEIGHTS.values()),
        "checks": checks,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
