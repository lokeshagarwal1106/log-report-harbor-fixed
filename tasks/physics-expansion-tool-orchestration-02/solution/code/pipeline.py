#!/usr/bin/env python3
import argparse
import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import freud
import networkx as nx
import numpy as np
from scipy.optimize import curve_fit


def load_json(path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_lammps_data(path, state, box):
    particles = state["particles"]
    lines = [
        "Generated two-dimensional binary crystal",
        "",
        f"{len(particles)} atoms",
        "2 atom types",
        "",
        f"0.0 {box['lx']:.15g} xlo xhi",
        f"0.0 {box['ly']:.15g} ylo yhi",
        "-0.5 0.5 zlo zhi",
        "",
        "Atoms # atomic",
        "",
    ]
    lines.extend(
        f"{int(row['id'])} {int(row['type'])} {float(row['x']):.15g} "
        f"{float(row['y']):.15g} 0.0"
        for row in particles
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def lammps_input(data_path, dump_path, protocol):
    pair = protocol["pair_style"]
    coeff = protocol["pair_coefficients"]
    mass = protocol["masses"]
    minim = protocol["minimization"]
    return f"""units lj
dimension 2
atom_style atomic
boundary p p p
read_data {data_path.as_posix()}
mass 1 {float(mass['1']):.15g}
mass 2 {float(mass['2']):.15g}
pair_style {pair['name']} {float(pair['cutoff']):.15g}
pair_coeff 1 1 {float(coeff['1-1']['epsilon']):.15g} {float(coeff['1-1']['sigma']):.15g}
pair_coeff 1 2 {float(coeff['1-2']['epsilon']):.15g} {float(coeff['1-2']['sigma']):.15g}
pair_coeff 2 2 {float(coeff['2-2']['epsilon']):.15g} {float(coeff['2-2']['sigma']):.15g}
neighbor 0.3 bin
neigh_modify every 1 delay 0 check yes
fix planar all enforce2d
fix tether all spring/self {float(minim['restraint_stiffness']):.15g}
thermo 0
timestep 0.002
min_style {minim['style']}
minimize {float(minim['energy_tolerance']):.15g} {float(minim['force_tolerance']):.15g} {int(minim['max_iterations'])} {int(minim['max_evaluations'])}
compute peatom all pe/atom
compute satom all stress/atom NULL
compute fprop all property/atom fx fy
run 0
write_dump all custom {dump_path.as_posix()} id type x y z c_peatom c_satom[1] c_satom[2] c_satom[4] c_fprop[1] c_fprop[2] modify sort id
"""


def run_lammps(state, box, protocol, work):
    executable = shutil.which("lmp")
    if executable is None:
        raise RuntimeError("LAMMPS executable 'lmp' is unavailable")
    data_path = work / f"state_{int(state['state_id'])}.data"
    input_path = work / f"state_{int(state['state_id'])}.in"
    dump_path = work / f"state_{int(state['state_id'])}.dump"
    write_lammps_data(data_path, state, box)
    input_path.write_text(lammps_input(data_path, dump_path, protocol), encoding="utf-8")
    process = subprocess.run(
        [executable, "-in", str(input_path), "-log", "none", "-screen", "none"],
        text=True,
        capture_output=True,
        timeout=120,
    )
    if process.returncode != 0:
        raise RuntimeError(
            f"LAMMPS failed for state {state['state_id']}:\n"
            f"stdout:\n{process.stdout}\nstderr:\n{process.stderr}"
        )
    return parse_dump(dump_path)


def parse_dump(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    try:
        marker = lines.index("ITEM: ATOMS id type x y z c_peatom c_satom[1] c_satom[2] c_satom[4] c_fprop[1] c_fprop[2]")
    except ValueError as exc:
        raise ValueError("unexpected LAMMPS dump schema") from exc
    rows = []
    for line in lines[marker + 1:]:
        if line.startswith("ITEM:"):
            break
        fields = line.split()
        if len(fields) != 11:
            raise ValueError("malformed LAMMPS atom row")
        rows.append(
            {
                "id": int(fields[0]),
                "type": int(fields[1]),
                "x": float(fields[2]),
                "y": float(fields[3]),
                "pe": float(fields[5]),
                "sxx": float(fields[6]),
                "syy": float(fields[7]),
                "sxy": float(fields[8]),
                "fx": float(fields[9]),
                "fy": float(fields[10]),
            }
        )
    rows.sort(key=lambda row: row["id"])
    if not rows or any(not math.isfinite(value) for row in rows for value in row.values()):
        raise ValueError("non-finite or empty LAMMPS output")
    return rows


def periodic_delta(delta, length):
    return delta - np.rint(delta / length) * length


def component_winding(component, graph, positions, lx, ly):
    offsets = {}
    winding = np.zeros(2, dtype=bool)
    root = next(iter(component))
    offsets[root] = np.zeros(2, dtype=int)
    stack = [root]
    lengths = np.array([lx, ly])
    while stack:
        i = stack.pop()
        for j in graph.neighbors(i):
            if j not in component:
                continue
            raw = positions[j] - positions[i]
            minimum = raw - np.rint(raw / lengths) * lengths
            shift = np.rint((minimum - raw) / lengths).astype(int)
            proposed = offsets[i] + shift
            if j not in offsets:
                offsets[j] = proposed
                stack.append(j)
            else:
                winding |= offsets[j] != proposed
    return bool(winding[0]), bool(winding[1])


def radial_correlation(positions, order, lx, ly, radial_bins):
    minimum = max(0.7, 0.65 * np.sqrt(lx * ly / len(positions)))
    maximum = 0.48 * min(lx, ly)
    edges = np.linspace(minimum, maximum, radial_bins + 1)
    sums = np.zeros(radial_bins)
    counts = np.zeros(radial_bins, dtype=int)
    for i in range(len(positions)):
        delta = positions[i + 1:] - positions[i]
        delta[:, 0] = periodic_delta(delta[:, 0], lx)
        delta[:, 1] = periodic_delta(delta[:, 1], ly)
        radius = np.linalg.norm(delta, axis=1)
        correlation = np.real(order[i] * np.conjugate(order[i + 1:]))
        index = np.searchsorted(edges, radius, side="right") - 1
        valid = (index >= 0) & (index < radial_bins)
        for bin_index, value in zip(index[valid], correlation[valid]):
            sums[bin_index] += float(value)
            counts[bin_index] += 1
    centers = 0.5 * (edges[:-1] + edges[1:])
    values = np.divide(sums, counts, out=np.full_like(sums, np.nan), where=counts > 0)
    valid = np.isfinite(values) & (counts >= 12) & (values > 1e-8)
    return centers[valid], values[valid], counts[valid]


def aicc(residual, n, k):
    rss = max(float(np.sum(np.square(residual))), 1e-30)
    base = n * math.log(rss / n) + 2 * k
    return base + (2 * k * (k + 1)) / max(n - k - 1, 1)


def fit_correlations(radius, values, minimum_bins):
    if len(radius) < minimum_bins:
        raise ValueError("too few positive radial-correlation bins")

    def power(r, amplitude, exponent):
        return amplitude * np.power(r, -exponent)

    def exponential(r, amplitude, length):
        return amplitude * np.exp(-r / length)

    power_parameters, _ = curve_fit(
        power, radius, values, p0=[min(max(values[0], 0.05), 1.5), 0.2],
        bounds=([0.0, 0.0], [2.0, 3.0]), maxfev=20000,
    )
    exponential_parameters, _ = curve_fit(
        exponential, radius, values, p0=[min(max(values[0], 0.05), 1.5), max(np.median(radius), 0.2)],
        bounds=([0.0, 0.05], [2.0, 10 * float(radius.max())]), maxfev=20000,
    )
    power_aicc = aicc(values - power(radius, *power_parameters), len(radius), 2)
    exponential_aicc = aicc(values - exponential(radius, *exponential_parameters), len(radius), 2)
    return {
        "power_amplitude": float(power_parameters[0]),
        "power_exponent": float(power_parameters[1]),
        "power_aicc": power_aicc,
        "exponential_amplitude": float(exponential_parameters[0]),
        "correlation_length": float(exponential_parameters[1]),
        "exponential_aicc": exponential_aicc,
        "delta_aicc_power_minus_exponential": power_aicc - exponential_aicc,
    }


def analyze_state(atom_rows, box_data, protocol):
    lx, ly = float(box_data["lx"]), float(box_data["ly"])
    positions = np.array([[row["x"], row["y"]] for row in atom_rows], dtype=float)
    points = np.column_stack([positions, np.zeros(len(positions))])
    box = freud.box.Box(Lx=lx, Ly=ly, is2D=True)
    points3 = box.wrap(points)
    positions = points3[:, :2].astype(float)
    voronoi = freud.locality.Voronoi()
    voronoi.compute((box, points3))
    neighbor_list = voronoi.nlist
    hexatic = freud.order.Hexatic(k=int(protocol["local_order"]["neighbors"]))
    hexatic.compute((box, points3), neighbors=neighbor_list)
    particle_order = np.asarray(hexatic.particle_order)
    coordination = np.bincount(
        np.asarray(neighbor_list.query_point_indices, dtype=int), minlength=len(positions)
    )
    threshold = float(protocol["local_order"]["defect_magnitude_threshold"])
    defect = (coordination != 6) | (np.abs(particle_order) < threshold)
    graph = nx.Graph()
    graph.add_nodes_from(np.flatnonzero(defect).tolist())
    for i, j in zip(neighbor_list.query_point_indices, neighbor_list.point_indices):
        i, j = int(i), int(j)
        if i < j and defect[i] and defect[j]:
            graph.add_edge(i, j)
    components = [set(group) for group in nx.connected_components(graph)]
    largest = max(components, key=len, default=set())
    winding_x, winding_y = (False, False)
    if largest:
        winding_x, winding_y = component_winding(largest, graph, positions, lx, ly)
    radius, correlation, counts = radial_correlation(
        positions, particle_order, lx, ly, int(protocol["local_order"]["radial_bins"])
    )
    fits = fit_correlations(
        radius, correlation, int(protocol["local_order"]["minimum_fit_bins"])
    )
    area = lx * ly
    energy = np.array([row["pe"] for row in atom_rows])
    stress_xy = -sum(row["sxy"] for row in atom_rows) / area
    force = np.hypot(
        np.array([row["fx"] for row in atom_rows]),
        np.array([row["fy"] for row in atom_rows]),
    )
    return {
        "positions": positions,
        "particle_order": particle_order,
        "coordination": coordination,
        "defect": defect,
        "largest_component": largest,
        "winding_x": winding_x,
        "winding_y": winding_y,
        "mean_energy": float(np.mean(energy)),
        "shear_stress": float(stress_xy),
        "maximum_force": float(np.max(force)),
        "mean_hexatic_magnitude": float(np.mean(np.abs(particle_order))),
        "defect_fraction": float(np.mean(defect)),
        "largest_component_fraction": len(largest) / len(positions),
        "radius": radius,
        "correlation": correlation,
        "counts": counts,
        **fits,
    }


def select_state(state_rows, protocol):
    selection = protocol["model_selection"]
    candidates = [
        row for row in state_rows
        if row["delta_aicc_power_minus_exponential"] >= float(selection["delta_aicc_required"])
        and row["largest_component_fraction"] >= float(selection["minimum_defect_component_fraction"])
        and (
            not bool(selection["require_periodic_winding"])
            or row["winding_x"]
            or row["winding_y"]
        )
    ]
    if not candidates:
        raise ValueError(
            "no state satisfies the declared transition criteria: "
            + json.dumps(state_rows, sort_keys=True)
        )
    return min(candidates, key=lambda row: int(row["state_id"]))


def build_report(selected, state_rows):
    axis = selected["dominant_winding_axis"]
    previous = next(
        (row for row in reversed(state_rows) if int(row["state_id"]) < int(selected["state_id"])),
        None,
    )
    comparison = ""
    if previous is not None:
        comparison = (
            f"The preceding state {previous['state_id']} had delta AICc "
            f"{previous['delta_aicc_power_minus_exponential']:.6f}, largest defect-component "
            f"fraction {previous['largest_component_fraction']:.6f}, and winding flags "
            f"({str(previous['winding_x']).lower()}, {str(previous['winding_y']).lower()}). "
        )
    return f"""# Condensed-matter transition report

The workflow evaluated a quasistatic sequence of periodic two-dimensional binary-crystal states. LAMMPS used the supplied Lennard-Jones coefficients and FIRE tolerances to minimize every state, then exported per-particle energy, stress, force, and minimized coordinates. The minimized coordinates were passed to freud without changing particle identifiers; freud constructed a periodic Voronoi neighbor list and the sixfold complex bond-order field. NetworkX received only particles failing the declared coordination or bond-order criterion and their Voronoi adjacency. SciPy fitted power-law and exponential models to the positive radial bond-order correlation bins.

The selected transition state is {selected['state_id']} at control parameter {selected['control_parameter']:.8f}. Its power-minus-exponential AICc gap has narrowed to {selected['delta_aicc_power_minus_exponential']:.8f}, crossing the protocol's finite-size crossover boundary without asserting that the exponential model is already preferred. The largest defect component occupies {selected['largest_component_fraction']:.8f} of particles and winds along {axis}. {comparison}The joint criterion therefore locates a defect-mediated loss of orientational coherence rather than labeling a state from energy or stress alone.

LAMMPS relaxation is load-bearing because local energies and the geometry passed downstream depend on the pair coefficients, cutoff, periodic box, and minimization tolerances. Periodic Voronoi construction is load-bearing because Euclidean edge handling would split a winding component at the box boundary. Global component winding distinguishes an extensive topological defect network from a large but contractible cluster. The competing correlation fits distinguish quasi-long-range-like decay from finite-correlation-length decay.

This finite 256-particle fixture does not establish a thermodynamic phase transition. The fitted correlation length is limited by the box, the AICc comparison depends on the available positive radial bins, and the harmonic self-restraint makes these minimized states a controlled static path rather than unconstrained equilibrium dynamics or kinetics. The protocol also does not propagate uncertainty in the supplied interaction parameters. The result is a reproducible transition diagnostic for this fixture, not a bulk critical temperature.
"""


def run_pipeline(data_dir, output_dir):
    snapshots = load_json(data_dir / "snapshots.json")
    protocol = load_json(data_dir / "protocol.json")
    box_data = snapshots.get("box", {})
    if not all(
        isinstance(box_data.get(axis), (int, float))
        and not isinstance(box_data.get(axis), bool)
        and math.isfinite(float(box_data[axis]))
        and float(box_data[axis]) > 0
        for axis in ("lx", "ly")
    ):
        raise ValueError("box lengths must be positive finite numbers")
    states = snapshots["states"]
    if not isinstance(states, list) or len(states) < 4:
        raise ValueError("at least four ordered states are required")
    state_ids = [int(state["state_id"]) for state in states]
    if len(set(state_ids)) != len(state_ids):
        raise ValueError("state identifiers must be unique")
    for state in states:
        if not math.isfinite(float(state["control_parameter"])):
            raise ValueError("control parameters must be finite")
        particles = state.get("particles")
        if not isinstance(particles, list) or not particles:
            raise ValueError("every state requires particles")
        particle_ids = [int(row["id"]) for row in particles]
        if len(set(particle_ids)) != len(particle_ids):
            raise ValueError("particle identifiers must be unique within each state")
        for row in particles:
            if int(row["type"]) not in (1, 2):
                raise ValueError("particle type must be 1 or 2")
            if not all(math.isfinite(float(row[key])) for key in ("x", "y")):
                raise ValueError("particle coordinates must be finite")
    output_dir.mkdir(parents=True, exist_ok=True)
    intermediate = output_dir / "intermediate"
    intermediate.mkdir(parents=True, exist_ok=True)
    lammps_rows, order_rows, fit_rows, combined = [], [], [], []
    atom_evidence = {}
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        for state in states:
            atom_rows = run_lammps(state, snapshots["box"], protocol, work)
            analysis = analyze_state(atom_rows, snapshots["box"], protocol)
            state_id = int(state["state_id"])
            control = float(state["control_parameter"])
            lammps_rows.append({
                "state_id": state_id,
                "control_parameter": f"{control:.12g}",
                "mean_energy": f"{analysis['mean_energy']:.15g}",
                "shear_stress": f"{analysis['shear_stress']:.15g}",
                "maximum_force": f"{analysis['maximum_force']:.15g}",
            })
            order_rows.append({
                "state_id": state_id,
                "mean_hexatic_magnitude": f"{analysis['mean_hexatic_magnitude']:.15g}",
                "defect_fraction": f"{analysis['defect_fraction']:.15g}",
                "largest_component_fraction": f"{analysis['largest_component_fraction']:.15g}",
                "winding_x": str(analysis["winding_x"]).lower(),
                "winding_y": str(analysis["winding_y"]).lower(),
            })
            fit_rows.append({
                "state_id": state_id,
                "power_exponent": f"{analysis['power_exponent']:.15g}",
                "power_aicc": f"{analysis['power_aicc']:.15g}",
                "correlation_length": f"{analysis['correlation_length']:.15g}",
                "exponential_aicc": f"{analysis['exponential_aicc']:.15g}",
                "delta_aicc_power_minus_exponential": f"{analysis['delta_aicc_power_minus_exponential']:.15g}",
                "n_fit_bins": len(analysis["radius"]),
            })
            row = {
                "state_id": state_id,
                "control_parameter": control,
                **{key: value for key, value in analysis.items() if not isinstance(value, (np.ndarray, set, complex))},
            }
            combined.append(row)
            atom_evidence[state_id] = (atom_rows, analysis)
    selected = select_state(combined, protocol)
    if selected["winding_x"] and selected["winding_y"]:
        axis = "xy"
    elif selected["winding_x"]:
        axis = "x"
    else:
        axis = "y"
    selected["dominant_winding_axis"] = axis
    answer = {
        "transition_state_id": int(selected["state_id"]),
        "transition_control_parameter": round(float(selected["control_parameter"]), 8),
        "aicc_gap_power_minus_exponential": round(
            float(selected["delta_aicc_power_minus_exponential"]), 8
        ),
        "largest_defect_component_fraction": round(
            float(selected["largest_component_fraction"]), 8
        ),
        "dominant_winding_axis": axis,
    }
    write_csv(
        intermediate / "lammps_observables.csv",
        ["state_id", "control_parameter", "mean_energy", "shear_stress", "maximum_force"],
        lammps_rows,
    )
    write_csv(
        intermediate / "local_order.csv",
        ["state_id", "mean_hexatic_magnitude", "defect_fraction",
         "largest_component_fraction", "winding_x", "winding_y"],
        order_rows,
    )
    write_csv(
        intermediate / "correlation_fits.csv",
        ["state_id", "power_exponent", "power_aicc", "correlation_length",
         "exponential_aicc", "delta_aicc_power_minus_exponential", "n_fit_bins"],
        fit_rows,
    )
    atoms, analysis = atom_evidence[int(selected["state_id"])]
    component = analysis["largest_component"]
    selected_rows = []
    for index, atom in enumerate(atoms):
        selected_rows.append({
            "id": int(atom["id"]),
            "type": int(atom["type"]),
            "x": f"{analysis['positions'][index, 0]:.15g}",
            "y": f"{analysis['positions'][index, 1]:.15g}",
            "potential_energy": f"{atom['pe']:.15g}",
            "coordination": int(analysis["coordination"][index]),
            "hexatic_real": f"{analysis['particle_order'][index].real:.15g}",
            "hexatic_imag": f"{analysis['particle_order'][index].imag:.15g}",
            "is_defect": str(bool(analysis["defect"][index])).lower(),
            "in_largest_component": str(index in component).lower(),
        })
    write_csv(
        intermediate / "selected_state_particles.csv",
        ["id", "type", "x", "y", "potential_energy", "coordination",
         "hexatic_real", "hexatic_imag", "is_defect", "in_largest_component"],
        selected_rows,
    )
    (output_dir / "answer.json").write_text(
        json.dumps(answer, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "report.md").write_text(
        build_report(selected, combined), encoding="utf-8"
    )
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("/home/agent/data"))
    parser.add_argument("--output-dir", type=Path, default=Path("/home/agent/results"))
    args = parser.parse_args()
    run_pipeline(args.data_dir, args.output_dir)


if __name__ == "__main__":
    main()
