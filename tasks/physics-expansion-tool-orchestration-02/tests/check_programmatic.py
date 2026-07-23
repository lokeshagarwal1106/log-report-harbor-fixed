#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

GOLDEN = {
    "transition_state_id": 5,
    "transition_control_parameter": 0.1,
    "aicc_gap_power_minus_exponential": -19.94963377,
    "largest_defect_component_fraction": 0.125,
    "dominant_winding_axis": "x",
}
WEIGHTS = {
    "answer_values": 30.0,
    "state_evidence": 8.0,
    "selected_particle_evidence": 8.0,
    "answer_evidence_consistency": 12.0,
    "selection_is_first_joint_pass": 15.0,
    "canonical_reproduction": 20.0,
    "control_shift_reproduction": 20.0,
    "geometry_perturbation": 20.0,
    "invalid_handoffs_rejected": 8.0,
}


def close(a, b, atol=1e-6):
    if isinstance(b, str):
        return a == b
    return isinstance(a, (int, float)) and not isinstance(a, bool) and math.isclose(
        float(a), float(b), rel_tol=1e-7, abs_tol=atol
    )


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def run_pipeline(results, data, output):
    script = results / "code" / "pipeline.py"
    process = subprocess.run(
        ["python", str(script), "--data-dir", str(data), "--output-dir", str(output)],
        capture_output=True, text=True, timeout=180
    )
    return process.returncode == 0


def equivalent_artifacts(left, right):
    names = [
        "answer.json",
        "intermediate/lammps_observables.csv",
        "intermediate/local_order.csv",
        "intermediate/correlation_fits.csv",
        "intermediate/selected_state_particles.csv",
    ]
    return all((left / name).read_bytes() == (right / name).read_bytes() for name in names)


def safe_value(fn):
    try:
        return bool(fn())
    except Exception:
        return False


def check(output):
    data = Path("/home/agent/data")
    try:
        answer = load_json(output / "answer.json")
        if not isinstance(answer, dict):
            answer = {}
    except Exception:
        answer = {}
    evidence = {}
    for name, filename in {
        "order": "local_order.csv",
        "fits": "correlation_fits.csv",
        "lammps": "lammps_observables.csv",
        "particles": "selected_state_particles.csv",
    }.items():
        try:
            evidence[name] = rows(output / "intermediate" / filename)
        except Exception:
            evidence[name] = []
    order, fits, lammps, particles = (
        evidence["order"], evidence["fits"], evidence["lammps"], evidence["particles"]
    )
    checks = {}
    checks["answer_values"] = (
        set(answer) == set(GOLDEN)
        and all(close(answer[k], v) for k, v in GOLDEN.items())
    )
    expected_ids = [str(i) for i in range(7)]
    checks["state_evidence"] = safe_value(lambda: (
        [r["state_id"] for r in order] == expected_ids
        and [r["state_id"] for r in fits] == expected_ids
        and [r["state_id"] for r in lammps] == expected_ids
    ))
    checks["selected_particle_evidence"] = safe_value(lambda: (
        len(particles) == 256
        and [int(r["id"]) for r in particles] == list(range(1, 257))
        and sum(r["in_largest_component"] == "true" for r in particles) == 32
    ))
    try:
        selected_id = int(answer.get("transition_state_id", -1))
        selected_order = next(row for row in order if int(row["state_id"]) == selected_id)
        selected_fit = next(row for row in fits if int(row["state_id"]) == selected_id)
        checks["answer_evidence_consistency"] = (
            close(answer.get("largest_defect_component_fraction"), float(selected_order["largest_component_fraction"]))
            and close(answer.get("aicc_gap_power_minus_exponential"), float(selected_fit["delta_aicc_power_minus_exponential"]))
            and selected_order[f"winding_{answer.get('dominant_winding_axis')}"] == "true"
        )
    except Exception:
        checks["answer_evidence_consistency"] = False
    protocol = load_json(data / "protocol.json")
    threshold = protocol["model_selection"]
    try:
        passing = [
            int(o["state_id"]) for o, f in zip(order, fits)
            if float(f["delta_aicc_power_minus_exponential"]) >= float(threshold["delta_aicc_required"])
            and float(o["largest_component_fraction"]) >= float(threshold["minimum_defect_component_fraction"])
            and (o["winding_x"] == "true" or o["winding_y"] == "true")
        ]
        checks["selection_is_first_joint_pass"] = (
            bool(passing) and int(answer["transition_state_id"]) == min(passing)
        )
    except Exception:
        checks["selection_is_first_joint_pass"] = False

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        canonical = root / "canonical"
        checks["canonical_reproduction"] = safe_value(lambda: (
            run_pipeline(output, data, canonical)
            and equivalent_artifacts(output, canonical)
        ))

        shifted_data = root / "shifted_data"
        shutil.copytree(data, shifted_data)
        snapshots = load_json(shifted_data / "snapshots.json")
        for state in snapshots["states"]:
            state["control_parameter"] = float(state["control_parameter"]) + 0.007
        (shifted_data / "snapshots.json").write_text(json.dumps(snapshots), encoding="utf-8")
        shifted_out = root / "shifted_out"
        def shifted_check():
            shifted_ok = run_pipeline(output, shifted_data, shifted_out)
            shifted_answer = load_json(shifted_out / "answer.json") if shifted_ok else {}
            return (
                shifted_ok
                and shifted_answer.get("transition_state_id") == 5
                and close(shifted_answer.get("transition_control_parameter"), 0.107)
                and close(shifted_answer.get("aicc_gap_power_minus_exponential"), GOLDEN["aicc_gap_power_minus_exponential"])
            )
        checks["control_shift_reproduction"] = safe_value(shifted_check)

        perturbed_data = root / "perturbed_data"
        shutil.copytree(data, perturbed_data)
        snapshots = load_json(perturbed_data / "snapshots.json")
        for state in snapshots["states"]:
            for particle in state["particles"]:
                particle["x"] = (
                    float(particle["x"]) + 0.004 * math.sin(0.37 * int(particle["id"]) + int(state["state_id"]))
                ) % float(snapshots["box"]["lx"])
        (perturbed_data / "snapshots.json").write_text(json.dumps(snapshots), encoding="utf-8")
        perturbed_out = root / "perturbed_out"
        def perturbed_check():
            perturbed_ok = run_pipeline(output, perturbed_data, perturbed_out)
            perturbed_answer = load_json(perturbed_out / "answer.json") if perturbed_ok else {}
            return (
                perturbed_ok
                and set(perturbed_answer) == set(GOLDEN)
                and not close(
                    perturbed_answer.get("aicc_gap_power_minus_exponential"),
                    GOLDEN["aicc_gap_power_minus_exponential"],
                    atol=1e-8,
                )
            )
        checks["geometry_perturbation"] = safe_value(perturbed_check)

        def invalid_check():
            if not (output / "code" / "pipeline.py").is_file():
                return False
            if not run_pipeline(output, data, root / "invalid_control"):
                return False
            mutations = []
            duplicate_state = load_json(data / "snapshots.json")
            duplicate_state["states"][1]["state_id"] = duplicate_state["states"][0]["state_id"]
            mutations.append(duplicate_state)
            duplicate_particle = load_json(data / "snapshots.json")
            duplicate_particle["states"][0]["particles"][1]["id"] = duplicate_particle["states"][0]["particles"][0]["id"]
            mutations.append(duplicate_particle)
            missing_type = load_json(data / "snapshots.json")
            del missing_type["states"][0]["particles"][0]["type"]
            mutations.append(missing_type)
            nonfinite = load_json(data / "snapshots.json")
            nonfinite["states"][0]["particles"][0]["x"] = float("nan")
            mutations.append(nonfinite)
            invalid_box = load_json(data / "snapshots.json")
            invalid_box["box"]["lx"] = 0
            mutations.append(invalid_box)
            for index, mutated in enumerate(mutations):
                invalid_data = root / f"invalid_data_{index}"
                shutil.copytree(data, invalid_data)
                (invalid_data / "snapshots.json").write_text(
                    json.dumps(mutated), encoding="utf-8"
                )
                if run_pipeline(output, invalid_data, root / f"invalid_out_{index}"):
                    return False
            return True
        checks["invalid_handoffs_rejected"] = safe_value(invalid_check)

    details = [
        {"name": name, "passed": bool(checks.get(name)), "weight": weight}
        for name, weight in WEIGHTS.items()
    ]
    total = sum(WEIGHTS.values())
    score = sum(item["weight"] for item in details if item["passed"]) / total
    return round(score, 4), details


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("/home/agent/results"))
    parser.add_argument("--result-file", type=Path, default=Path("/tmp/eval/programmatic.json"))
    args = parser.parse_args()
    try:
        score, checks = check(args.output)
        result = {"score": score, "checks": checks}
    except Exception as exc:
        result = {"score": 0.0, "error": f"{type(exc).__name__}: {exc}"}
    args.result_file.parent.mkdir(parents=True, exist_ok=True)
    args.result_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
