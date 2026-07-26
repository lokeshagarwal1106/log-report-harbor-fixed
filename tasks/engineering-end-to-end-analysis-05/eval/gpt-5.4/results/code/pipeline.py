#!/usr/bin/env python3
import argparse
import json
import math
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


REQUIRED_OUTPUTS = [
    "cleaned_load.csv",
    "hosting_summary.csv",
    "stress_summary.csv",
    "voltage_profile.csv",
    "validation_residuals.csv",
    "sensitivity.csv",
    "answer.json",
    "report.md",
]


class PipelineError(RuntimeError):
    pass


@dataclass
class Network:
    root_bus_id: str
    bus_ids_topo: list[str]
    line_ids: list[str]
    bus_index: dict[str, int]
    parent_index: np.ndarray
    children: list[list[int]]
    z_pu_by_bus: np.ndarray
    line_child_index: np.ndarray
    ampacity_a: np.ndarray
    non_slack_bus_ids_sorted: list[str]
    z_base_ohm: float
    i_base_a: float
    slack_voltage_pu: float
    base_mva: float
    topological_non_root: np.ndarray
    reverse_non_root: np.ndarray


@dataclass
class CandidateResult:
    pv_scale: float
    max_voltage_pu: float
    min_voltage_pu: float
    max_line_loading_fraction: float
    voltage_violation_count: int
    thermal_violation_count: int
    high_voltage_violation_count: int
    low_voltage_violation_count: int
    critical_bus_id: str
    critical_line_id: str
    feasible: bool
    peak_voltage_time_index: int
    voltage_profile_topo: np.ndarray | None
    line_loading: np.ndarray | None


def fail(message: str) -> None:
    raise PipelineError(message)


def require_columns(df: pd.DataFrame, expected: list[str], name: str) -> None:
    missing = [col for col in expected if col not in df.columns]
    if missing:
        fail(f"{name} is missing required columns: {missing}")


def numeric_series(df: pd.DataFrame, column: str, name: str) -> pd.Series:
    series = pd.to_numeric(df[column], errors="coerce")
    if series.isna().all():
        fail(f"{name}.{column} does not contain any finite numeric values")
    return series


def validate_unique_rows(df: pd.DataFrame, cols: list[str], name: str) -> None:
    duplicate_mask = df.duplicated(subset=cols, keep=False)
    if duplicate_mask.any():
        details = df.loc[duplicate_mask, cols].head(5).to_dict(orient="records")
        fail(f"{name} contains duplicate keys on {cols}: {details}")


def build_network(data_dir: Path, protocol: dict) -> Network:
    buses = pd.read_csv(data_dir / "buses.csv")
    lines = pd.read_csv(data_dir / "lines.csv")
    require_columns(
        buses,
        ["bus_id", "bus_type", "base_kv_ll", "section", "critical_load"],
        "buses.csv",
    )
    require_columns(
        lines,
        [
            "line_id",
            "from_bus",
            "to_bus",
            "r_ohm_per_km",
            "x_ohm_per_km",
            "length_km",
            "ampacity_a",
        ],
        "lines.csv",
    )

    if buses["bus_id"].duplicated().any():
        fail("buses.csv contains duplicate bus_id values")
    if lines["line_id"].duplicated().any():
        fail("lines.csv contains duplicate line_id values")

    buses["bus_id"] = buses["bus_id"].astype(str)
    buses["bus_type"] = buses["bus_type"].astype(str)
    lines["line_id"] = lines["line_id"].astype(str)
    lines["from_bus"] = lines["from_bus"].astype(str)
    lines["to_bus"] = lines["to_bus"].astype(str)

    for col in ["base_kv_ll"]:
        buses[col] = numeric_series(buses, col, "buses.csv")
        if not np.isfinite(buses[col]).all():
            fail(f"buses.csv contains non-finite values in {col}")

    for col in ["r_ohm_per_km", "x_ohm_per_km", "length_km", "ampacity_a"]:
        lines[col] = numeric_series(lines, col, "lines.csv")
        if not np.isfinite(lines[col]).all():
            fail(f"lines.csv contains non-finite values in {col}")

    if (lines["length_km"] <= 0).any():
        fail("lines.csv contains non-positive line lengths")
    if (lines["ampacity_a"] <= 0).any():
        fail("lines.csv contains non-positive ampacity values")

    slack_buses = buses.loc[buses["bus_type"] == "slack", "bus_id"].tolist()
    if len(slack_buses) != 1:
        fail("network must contain exactly one slack bus")
    root_bus_id = slack_buses[0]
    if root_bus_id != "substation":
        fail("network root slack bus must be 'substation'")

    bus_id_set = set(buses["bus_id"])
    line_bus_ids = set(lines["from_bus"]) | set(lines["to_bus"])
    missing_bus_refs = sorted(line_bus_ids - bus_id_set)
    if missing_bus_refs:
        fail(f"lines.csv references unknown buses: {missing_bus_refs}")

    if len(lines) != len(buses) - 1:
        fail("network is not radial: line count must equal bus count minus one")

    if (lines["to_bus"] == root_bus_id).any():
        fail("substation cannot appear as a line to_bus in a rooted radial feeder")
    if (lines["from_bus"] == lines["to_bus"]).any():
        fail("self-loop detected in lines.csv")
    if lines["to_bus"].duplicated().any():
        fail("network is not radial: each non-slack bus must have exactly one parent")

    children_by_bus: dict[str, list[str]] = {bus_id: [] for bus_id in buses["bus_id"]}
    parent_by_bus: dict[str, str] = {}
    for row in lines.itertuples(index=False):
        children_by_bus[row.from_bus].append(row.to_bus)
        parent_by_bus[row.to_bus] = row.from_bus

    topo_bus_ids: list[str] = []
    queue = [root_bus_id]
    seen: set[str] = set()
    while queue:
        bus_id = queue.pop(0)
        if bus_id in seen:
            fail("network contains a cycle")
        seen.add(bus_id)
        topo_bus_ids.append(bus_id)
        queue.extend(children_by_bus[bus_id])

    if seen != bus_id_set:
        disconnected = sorted(bus_id_set - seen)
        fail(f"network is disconnected from substation: {disconnected}")

    bus_index = {bus_id: idx for idx, bus_id in enumerate(topo_bus_ids)}
    parent_index = np.full(len(topo_bus_ids), -1, dtype=int)
    children_idx: list[list[int]] = [[] for _ in topo_bus_ids]
    z_pu_by_bus = np.zeros(len(topo_bus_ids), dtype=np.complex128)
    line_child_index = np.zeros(len(lines), dtype=int)

    z_base_ohm = (12.47**2) / float(protocol["base_mva"])
    i_base_a = (
        float(protocol["base_mva"]) * 1_000_000.0 / (math.sqrt(3.0) * 12.47 * 1_000.0)
    )

    for line_idx, row in enumerate(lines.itertuples(index=False)):
        parent = bus_index[row.from_bus]
        child = bus_index[row.to_bus]
        parent_index[child] = parent
        children_idx[parent].append(child)
        z_ohm = complex(row.r_ohm_per_km * row.length_km, row.x_ohm_per_km * row.length_km)
        z_pu_by_bus[child] = z_ohm / z_base_ohm
        line_child_index[line_idx] = child

    if not np.all(parent_index[1:] >= 0):
        fail("network is disconnected or malformed: at least one non-slack bus has no parent")
    if not np.isfinite(z_pu_by_bus.real).all() or not np.isfinite(z_pu_by_bus.imag).all():
        fail("network contains non-finite per-unit line impedances")

    non_slack_bus_ids_sorted = sorted(bus_id_set - {root_bus_id})

    return Network(
        root_bus_id=root_bus_id,
        bus_ids_topo=topo_bus_ids,
        line_ids=lines["line_id"].tolist(),
        bus_index=bus_index,
        parent_index=parent_index,
        children=children_idx,
        z_pu_by_bus=z_pu_by_bus,
        line_child_index=line_child_index,
        ampacity_a=lines["ampacity_a"].to_numpy(dtype=float),
        non_slack_bus_ids_sorted=non_slack_bus_ids_sorted,
        z_base_ohm=z_base_ohm,
        i_base_a=i_base_a,
        slack_voltage_pu=float(protocol["slack_voltage_pu"]),
        base_mva=float(protocol["base_mva"]),
        topological_non_root=np.arange(1, len(topo_bus_ids), dtype=int),
        reverse_non_root=np.arange(len(topo_bus_ids) - 1, 0, -1, dtype=int),
    )


def clean_load_measurements(
    data_dir: Path, network: Network
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[int]]:
    load = pd.read_csv(data_dir / "load_measurements.csv")
    require_columns(
        load,
        ["time_index", "bus_id", "p_kw", "q_kvar", "quality_flag"],
        "load_measurements.csv",
    )
    validate_unique_rows(load, ["time_index", "bus_id"], "load_measurements.csv")

    load["time_index"] = pd.to_numeric(load["time_index"], errors="coerce")
    if load["time_index"].isna().any():
        fail("load_measurements.csv contains non-numeric time_index values")
    if (load["time_index"] % 1 != 0).any():
        fail("load_measurements.csv contains non-integer time_index values")
    load["time_index"] = load["time_index"].astype(int)
    load["bus_id"] = load["bus_id"].astype(str)

    expected_buses = set(network.non_slack_bus_ids_sorted)
    observed_buses = set(load["bus_id"])
    unknown_buses = sorted(observed_buses - expected_buses)
    missing_buses = sorted(expected_buses - observed_buses)
    if unknown_buses:
        fail(f"load_measurements.csv references unknown buses: {unknown_buses}")
    if missing_buses:
        fail(f"load_measurements.csv is missing buses: {missing_buses}")

    times = sorted(load["time_index"].unique().tolist())
    if not times:
        fail("load_measurements.csv does not contain any time steps")

    bus_order = network.non_slack_bus_ids_sorted
    full_index = pd.MultiIndex.from_product(
        [times, bus_order], names=["time_index", "bus_id"]
    ).to_frame(index=False)
    merged = full_index.merge(
        load, on=["time_index", "bus_id"], how="left", sort=False
    )
    merged["quality_flag"] = merged["quality_flag"].fillna("missing").astype(str)

    for col in ["p_kw", "q_kvar"]:
        merged[col] = pd.to_numeric(merged[col], errors="coerce")

    for col in ["p_kw", "q_kvar"]:
        merged[col] = merged.groupby("bus_id", sort=False)[col].transform(
            lambda s: s.interpolate(
                method="linear",
                limit=2,
                limit_area="inside",
            )
        )
        merged[col] = merged[col].clip(lower=0.0)

    if not np.isfinite(merged["p_kw"]).all() or not np.isfinite(merged["q_kvar"]).all():
        fail("load cleaning left unresolved non-finite values")

    cleaned = merged.sort_values(["time_index", "bus_id"]).reset_index(drop=True)
    p_pivot = cleaned.pivot(index="time_index", columns="bus_id", values="p_kw").reindex(
        columns=bus_order
    )
    q_pivot = cleaned.pivot(index="time_index", columns="bus_id", values="q_kvar").reindex(
        columns=bus_order
    )
    return cleaned, p_pivot, q_pivot, times


def fill_pv_edges_with_zero(series: pd.Series) -> pd.Series:
    filled = series.copy()
    valid = filled.notna()
    if valid.any():
        first_valid = int(np.flatnonzero(valid.to_numpy())[0])
        last_valid = int(np.flatnonzero(valid.to_numpy())[-1])
        if first_valid > 0:
            filled.iloc[:first_valid] = filled.iloc[:first_valid].fillna(0.0)
        if last_valid + 1 < len(filled):
            filled.iloc[last_valid + 1 :] = filled.iloc[last_valid + 1 :].fillna(0.0)
    else:
        filled[:] = 0.0
    return filled


def clean_pv_measurements(
    data_dir: Path, network: Network, master_times: list[int]
) -> pd.DataFrame:
    pv = pd.read_csv(data_dir / "pv_measurements.csv")
    require_columns(
        pv,
        ["time_index", "bus_id", "p_kw_available", "quality_flag"],
        "pv_measurements.csv",
    )
    validate_unique_rows(pv, ["time_index", "bus_id"], "pv_measurements.csv")

    pv["time_index"] = pd.to_numeric(pv["time_index"], errors="coerce")
    if pv["time_index"].isna().any():
        fail("pv_measurements.csv contains non-numeric time_index values")
    if (pv["time_index"] % 1 != 0).any():
        fail("pv_measurements.csv contains non-integer time_index values")
    pv["time_index"] = pv["time_index"].astype(int)
    pv["bus_id"] = pv["bus_id"].astype(str)

    if sorted(pv["time_index"].unique().tolist()) != master_times:
        fail("pv_measurements.csv time_index grid does not match load_measurements.csv")

    expected_bus_pool = set(network.non_slack_bus_ids_sorted)
    unknown_buses = sorted(set(pv["bus_id"]) - expected_bus_pool)
    if unknown_buses:
        fail(f"pv_measurements.csv references unknown buses: {unknown_buses}")

    pv_buses = sorted(pv["bus_id"].unique().tolist())
    full_index = pd.MultiIndex.from_product(
        [master_times, pv_buses], names=["time_index", "bus_id"]
    ).to_frame(index=False)
    merged = full_index.merge(pv, on=["time_index", "bus_id"], how="left", sort=False)

    merged["p_kw_available"] = pd.to_numeric(merged["p_kw_available"], errors="coerce")
    merged["p_kw_available"] = merged.groupby("bus_id", sort=False)["p_kw_available"].transform(
        lambda s: s.interpolate(
            method="linear",
            limit=2,
            limit_area="inside",
        )
    )
    merged["p_kw_available"] = merged.groupby("bus_id", sort=False)["p_kw_available"].transform(
        fill_pv_edges_with_zero
    )

    if not np.isfinite(merged["p_kw_available"]).all():
        fail("PV cleaning left unresolved non-finite values")

    if (merged["p_kw_available"] < 0).any():
        fail("PV cleaning produced negative available generation values")

    pv_pivot = (
        merged.pivot(index="time_index", columns="bus_id", values="p_kw_available")
        .reindex(index=master_times)
        .reindex(columns=network.non_slack_bus_ids_sorted, fill_value=0.0)
        .fillna(0.0)
    )
    if not np.isfinite(pv_pivot.to_numpy(dtype=float)).all():
        fail("PV pivot contains non-finite values after cleaning")
    return pv_pivot


def reindex_to_topology(network: Network, table: pd.DataFrame) -> np.ndarray:
    topo_columns = network.bus_ids_topo[1:]
    reordered = table.reindex(columns=topo_columns)
    values = reordered.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        fail("non-finite bus values detected before power flow")
    return values


def solve_power_flow(
    network: Network,
    net_p_kw: np.ndarray,
    net_q_kvar: np.ndarray,
    slack_voltage_pu: float,
    tolerance: float,
    max_iterations: int,
) -> tuple[np.ndarray, np.ndarray]:
    if not np.isfinite(net_p_kw).all() or not np.isfinite(net_q_kvar).all():
        fail("power flow received non-finite net power values")

    s_pu_non_slack = (net_p_kw + 1j * net_q_kvar) / (network.base_mva * 1000.0)
    voltage = np.full(len(network.bus_ids_topo), complex(slack_voltage_pu, 0.0))
    voltage[0] = complex(slack_voltage_pu, 0.0)

    for _ in range(max_iterations):
        prev_voltage = voltage.copy()
        inj_current = np.zeros(len(network.bus_ids_topo), dtype=np.complex128)
        inj_current[1:] = np.conj(s_pu_non_slack / prev_voltage[1:])

        branch_current = np.zeros(len(network.bus_ids_topo), dtype=np.complex128)
        for idx in network.reverse_non_root:
            total = inj_current[idx]
            for child in network.children[idx]:
                total += branch_current[child]
            branch_current[idx] = total

        voltage = np.zeros(len(network.bus_ids_topo), dtype=np.complex128)
        voltage[0] = complex(slack_voltage_pu, 0.0)
        for idx in network.topological_non_root:
            parent = network.parent_index[idx]
            voltage[idx] = voltage[parent] - network.z_pu_by_bus[idx] * branch_current[idx]

        if not (
            np.isfinite(voltage.real).all()
            and np.isfinite(voltage.imag).all()
            and np.isfinite(branch_current.real).all()
            and np.isfinite(branch_current.imag).all()
        ):
            fail("power flow produced non-finite voltages or branch currents")

        max_voltage_change = np.max(np.abs(np.abs(voltage) - np.abs(prev_voltage)))
        if max_voltage_change <= tolerance:
            return voltage, branch_current

    fail("power flow did not converge within protocol iteration limit")


def analyze_candidate(
    network: Network,
    times: list[int],
    load_p_topo: np.ndarray,
    load_q_topo: np.ndarray,
    pv_topo: np.ndarray,
    pv_scale: float,
    slack_voltage_pu: float,
    ampacity_multiplier: float,
    voltage_min_pu: float,
    voltage_max_pu: float,
    thermal_limit_fraction: float,
    tolerance: float,
    max_iterations: int,
    store_profiles: bool,
) -> CandidateResult:
    n_times = len(times)
    n_non_slack = len(network.bus_ids_topo) - 1
    n_lines = len(network.line_ids)

    voltage_profile = (
        np.zeros((n_times, n_non_slack), dtype=float) if store_profiles else None
    )
    line_loading = np.zeros((n_times, n_lines), dtype=float) if store_profiles else None

    max_voltage_pu = -math.inf
    min_voltage_pu = math.inf
    max_loading_fraction = -math.inf
    critical_bus_id = ""
    critical_line_id = ""
    peak_voltage_time_index = times[0]
    voltage_violation_count = 0
    high_voltage_violation_count = 0
    low_voltage_violation_count = 0
    thermal_violation_count = 0

    scaled_ampacity = network.ampacity_a * ampacity_multiplier
    if (scaled_ampacity <= 0).any():
        fail("stress scenario produced non-positive line ampacities")

    for time_pos, time_index in enumerate(times):
        net_p_kw = load_p_topo[time_pos] - pv_scale * pv_topo[time_pos]
        net_q_kvar = load_q_topo[time_pos]
        voltage, branch_current = solve_power_flow(
            network=network,
            net_p_kw=net_p_kw,
            net_q_kvar=net_q_kvar,
            slack_voltage_pu=slack_voltage_pu,
            tolerance=tolerance,
            max_iterations=max_iterations,
        )

        voltage_mag = np.abs(voltage[1:])
        loading_fraction = (
            np.abs(branch_current[network.line_child_index]) * network.i_base_a / scaled_ampacity
        )

        if not np.isfinite(voltage_mag).all() or not np.isfinite(loading_fraction).all():
            fail("non-finite magnitudes reached post-processing")

        if store_profiles:
            voltage_profile[time_pos, :] = voltage_mag
            line_loading[time_pos, :] = loading_fraction

        local_max_voltage_idx = int(np.argmax(voltage_mag))
        local_min_voltage = float(np.min(voltage_mag))
        local_max_voltage = float(voltage_mag[local_max_voltage_idx])
        if local_max_voltage > max_voltage_pu:
            max_voltage_pu = local_max_voltage
            critical_bus_id = network.bus_ids_topo[1:][local_max_voltage_idx]
            peak_voltage_time_index = time_index
        if local_min_voltage < min_voltage_pu:
            min_voltage_pu = local_min_voltage

        local_max_loading_idx = int(np.argmax(loading_fraction))
        local_max_loading = float(loading_fraction[local_max_loading_idx])
        if local_max_loading > max_loading_fraction:
            max_loading_fraction = local_max_loading
            critical_line_id = network.line_ids[local_max_loading_idx]

        high_mask = voltage_mag > voltage_max_pu
        low_mask = voltage_mag < voltage_min_pu
        thermal_mask = loading_fraction > thermal_limit_fraction
        high_voltage_violation_count += int(high_mask.sum())
        low_voltage_violation_count += int(low_mask.sum())
        voltage_violation_count += int((high_mask | low_mask).sum())
        thermal_violation_count += int(thermal_mask.sum())

    feasible = (
        voltage_violation_count == 0 and thermal_violation_count == 0
    )
    return CandidateResult(
        pv_scale=float(pv_scale),
        max_voltage_pu=float(max_voltage_pu),
        min_voltage_pu=float(min_voltage_pu),
        max_line_loading_fraction=float(max_loading_fraction),
        voltage_violation_count=voltage_violation_count,
        thermal_violation_count=thermal_violation_count,
        high_voltage_violation_count=high_voltage_violation_count,
        low_voltage_violation_count=low_voltage_violation_count,
        critical_bus_id=critical_bus_id,
        critical_line_id=critical_line_id,
        feasible=feasible,
        peak_voltage_time_index=int(peak_voltage_time_index),
        voltage_profile_topo=voltage_profile,
        line_loading=line_loading,
    )


def candidate_results_to_frame(results: list[CandidateResult]) -> pd.DataFrame:
    rows = []
    for result in results:
        rows.append(
            {
                "pv_scale": result.pv_scale,
                "max_voltage_pu": result.max_voltage_pu,
                "min_voltage_pu": result.min_voltage_pu,
                "max_line_loading_fraction": result.max_line_loading_fraction,
                "voltage_violation_count": result.voltage_violation_count,
                "thermal_violation_count": result.thermal_violation_count,
                "critical_bus_id": result.critical_bus_id,
                "critical_line_id": result.critical_line_id,
                "feasible": "true" if result.feasible else "false",
            }
        )
    return pd.DataFrame(rows)


def build_voltage_profile_frame(
    network: Network, times: list[int], results: list[CandidateResult]
) -> pd.DataFrame:
    rows = []
    bus_ids_topo_non_slack = network.bus_ids_topo[1:]
    for result in results:
        if result.voltage_profile_topo is None:
            continue
        for time_pos, time_index in enumerate(times):
            for bus_pos, bus_id in enumerate(bus_ids_topo_non_slack):
                rows.append(
                    {
                        "time_index": int(time_index),
                        "pv_scale": result.pv_scale,
                        "bus_id": bus_id,
                        "voltage_pu": float(result.voltage_profile_topo[time_pos, bus_pos]),
                    }
                )
    frame = pd.DataFrame(rows)
    return frame.sort_values(["time_index", "pv_scale", "bus_id"]).reset_index(drop=True)


def choose_hosting_scale(results: list[CandidateResult]) -> float:
    feasible = [result for result in results if result.feasible]
    if feasible:
        return max(result.pv_scale for result in feasible)
    return min(
        results,
        key=lambda result: (
            result.voltage_violation_count + result.thermal_violation_count,
            result.pv_scale,
        ),
    ).pv_scale


def choose_binding_constraint(
    results: list[CandidateResult], hosting_scale: float
) -> str:
    feasible = [result for result in results if result.feasible]
    if not feasible:
        return "infeasible_at_minimum_scale"

    scales = [result.pv_scale for result in results]
    selected_idx = scales.index(hosting_scale)
    if selected_idx == len(results) - 1:
        return "none_within_grid"

    next_result = results[selected_idx + 1]
    next_has_high_voltage = next_result.high_voltage_violation_count > 0
    next_has_thermal = next_result.thermal_violation_count > 0
    if next_has_high_voltage and next_has_thermal:
        return "voltage_and_thermal"
    if next_has_high_voltage:
        return "voltage_high"
    if next_has_thermal:
        return "thermal"
    return "none_within_grid"


def choose_robust_scale(
    scales: list[float], stress_results: dict[str, list[CandidateResult]]
) -> float:
    robust_scales = []
    for scale_pos, scale in enumerate(scales):
        if all(stress_results[scenario_id][scale_pos].feasible for scenario_id in stress_results):
            robust_scales.append(scale)
    if robust_scales:
        return max(robust_scales)
    return min(scales)


def choose_binding_scenario(
    scales: list[float], robust_scale: float, stress_results: dict[str, list[CandidateResult]]
) -> str:
    robust_idx = scales.index(robust_scale)
    if robust_idx == len(scales) - 1:
        return "none_within_grid"
    next_scale_idx = robust_idx + 1
    next_scale_failures = []
    for scenario_id, results in stress_results.items():
        if not results[next_scale_idx].feasible:
            first_fail_scale = next(
                (result.pv_scale for result in results if not result.feasible),
                math.inf,
            )
            next_scale_failures.append((first_fail_scale, scenario_id))
    if not next_scale_failures:
        return "none_within_grid"
    next_scale_failures.sort(key=lambda item: (item[0], item[1]))
    return next_scale_failures[0][1]


def build_validation_frame(
    data_dir: Path,
    validation_scale: float,
    times: list[int],
    network: Network,
    nominal_results_by_scale: dict[float, CandidateResult],
) -> tuple[pd.DataFrame, float]:
    validation = pd.read_csv(data_dir / "validation_voltage.csv")
    require_columns(
        validation,
        ["time_index", "bus_id", "voltage_pu", "source"],
        "validation_voltage.csv",
    )
    validation["time_index"] = pd.to_numeric(validation["time_index"], errors="coerce")
    validation["voltage_pu"] = pd.to_numeric(validation["voltage_pu"], errors="coerce")
    if validation["time_index"].isna().any() or validation["voltage_pu"].isna().any():
        fail("validation_voltage.csv contains non-numeric time_index or voltage values")
    validation["time_index"] = validation["time_index"].astype(int)
    validation["bus_id"] = validation["bus_id"].astype(str)

    if validation_scale not in nominal_results_by_scale:
        fail("validation PV scale is not present in candidate results")
    validation_result = nominal_results_by_scale[validation_scale]
    if validation_result.voltage_profile_topo is None:
        fail("validation voltage profile is unavailable")

    time_lookup = {time_index: pos for pos, time_index in enumerate(times)}
    bus_lookup = {bus_id: pos for pos, bus_id in enumerate(network.bus_ids_topo[1:])}

    modeled = []
    for row in validation.itertuples(index=False):
        if row.time_index not in time_lookup:
            fail(f"validation time_index {row.time_index} is outside the modeled horizon")
        if row.bus_id not in bus_lookup:
            fail(f"validation bus_id {row.bus_id} is not a modeled non-slack bus")
        modeled_voltage = float(
            validation_result.voltage_profile_topo[time_lookup[row.time_index], bus_lookup[row.bus_id]]
        )
        modeled.append(modeled_voltage)
    validation["measured_voltage_pu"] = validation["voltage_pu"]
    validation["modeled_voltage_pu"] = modeled
    validation["residual_pu"] = validation["modeled_voltage_pu"] - validation["measured_voltage_pu"]
    output = validation[
        ["time_index", "bus_id", "measured_voltage_pu", "modeled_voltage_pu", "residual_pu"]
    ].sort_values(["time_index", "bus_id"]).reset_index(drop=True)
    rmse = float(np.sqrt(np.mean(np.square(output["residual_pu"].to_numpy(dtype=float)))))
    return output, rmse


def compute_sensitivity(
    network: Network,
    selected_scale: float,
    selected_result: CandidateResult,
    times: list[int],
    load_p_topo: np.ndarray,
    load_q_topo: np.ndarray,
    pv_topo: np.ndarray,
    protocol: dict,
) -> tuple[pd.DataFrame, str]:
    delta_kw = 0.001
    peak_time_idx = times.index(selected_result.peak_voltage_time_index)
    base_net_p = load_p_topo[peak_time_idx] - selected_scale * pv_topo[peak_time_idx]
    base_net_q = load_q_topo[peak_time_idx]

    rows = []
    max_abs_sensitivity = -math.inf
    max_sensitivity_bus_id = ""

    for bus_id in network.non_slack_bus_ids_sorted:
        topo_pos = network.bus_index[bus_id] - 1
        forward_p = base_net_p.copy()
        backward_p = base_net_p.copy()
        forward_p[topo_pos] -= delta_kw
        backward_p[topo_pos] += delta_kw

        forward_v, _ = solve_power_flow(
            network=network,
            net_p_kw=forward_p,
            net_q_kvar=base_net_q,
            slack_voltage_pu=float(protocol["slack_voltage_pu"]),
            tolerance=float(protocol["power_flow_tolerance"]),
            max_iterations=int(protocol["power_flow_max_iterations"]),
        )
        backward_v, _ = solve_power_flow(
            network=network,
            net_p_kw=backward_p,
            net_q_kvar=base_net_q,
            slack_voltage_pu=float(protocol["slack_voltage_pu"]),
            tolerance=float(protocol["power_flow_tolerance"]),
            max_iterations=int(protocol["power_flow_max_iterations"]),
        )

        dv_dp = (
            abs(forward_v[network.bus_index[bus_id]])
            - abs(backward_v[network.bus_index[bus_id]])
        ) / (2.0 * delta_kw)
        rows.append({"bus_id": bus_id, "dv_dp_pu_per_kw": float(dv_dp)})
        if abs(dv_dp) > max_abs_sensitivity:
            max_abs_sensitivity = abs(dv_dp)
            max_sensitivity_bus_id = bus_id

    sensitivity = pd.DataFrame(rows).sort_values("bus_id").reset_index(drop=True)
    return sensitivity, max_sensitivity_bus_id


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, float_format="%.15g")


def build_report(
    answer: dict,
    nominal_summary: pd.DataFrame,
    stress_summary: pd.DataFrame,
    protocol: dict,
) -> str:
    selected_row = nominal_summary.loc[
        nominal_summary["pv_scale"] == answer["hosting_capacity_scale"]
    ].iloc[0]
    robust_ok = (
        stress_summary.loc[
            stress_summary["pv_scale"] == answer["robust_hosting_capacity_scale"], "feasible"
        ]
        == "true"
    ).all()
    robust_text = (
        "The robust candidate remains feasible in every stress scenario at that scale."
        if robust_ok
        else "No candidate is feasible in every stress scenario, so the minimum candidate scale is reported per the protocol fallback rule."
    )
    return "\n".join(
        [
            "# Hosting Capacity Report",
            "",
            "The pipeline validates the radial feeder inputs, cleans the semi-raw load and PV measurements using the protocol rules, and solves a backward-forward sweep power flow at every candidate PV scale and every time step.",
            "",
            "Load cleaning linearly interpolates interior gaps up to two consecutive steps within each bus, clips negative load values to zero, and aborts if any required cleaned load remains non-finite. PV cleaning applies the same short-gap interpolation and then zero-fills only unresolved edge gaps before the engineering calculation.",
            "",
            f"Under nominal protocol conditions, the selected hosting-capacity scale is `{answer['hosting_capacity_scale']}`. At that scale the modeled voltage range is `{selected_row['min_voltage_pu']:.6f}` to `{selected_row['max_voltage_pu']:.6f}` pu and the maximum line loading fraction is `{selected_row['max_line_loading_fraction']:.6f}`. The next grid point is limited by `{answer['binding_constraint']}`.",
            "",
            f"The robust hosting-capacity scale across all `{len(protocol['stress_scenarios'])}` stress scenarios is `{answer['robust_hosting_capacity_scale']}`. The binding stress scenario is `{answer['binding_scenario_id']}`. {robust_text}",
            "",
            f"Validation at PV scale `{protocol['validation_pv_scale']}` produces an RMSE of `{answer['validation_rmse_pu']:.6f}` pu against the held-out field-meter voltages. `validation_residuals.csv` lists the modeled, measured, and residual values row by row.",
            "",
            "`voltage_profile.csv` provides bus-level voltage-feasibility evidence for the nominal scan by recording every modeled non-slack bus voltage for every time step and candidate PV scale. That file can be filtered directly to inspect when and where voltage margins tighten near the selected hosting limit.",
            "",
            f"The peak-voltage sensitivity study at the selected hosting scale identifies `{answer['max_sensitivity_bus_id']}` as the bus with the largest absolute local dV/dP response. This is a local linearized indicator around the peak-voltage operating point, not a replacement for the full nonlinear time-series scan.",
            "",
            "Limitations: the model is a balanced single-phase equivalent, PV is treated as real-power injection only, regulator and capacitor controls are not modeled, and feasibility is evaluated only on the candidate-scale grid supplied in the protocol rather than on a continuous PV range.",
        ]
    )


def stage_outputs(
    staging_dir: Path,
    cleaned_load: pd.DataFrame,
    hosting_summary: pd.DataFrame,
    stress_summary: pd.DataFrame,
    voltage_profile: pd.DataFrame,
    validation_residuals: pd.DataFrame,
    sensitivity: pd.DataFrame,
    answer: dict,
    report_text: str,
) -> None:
    write_csv(cleaned_load, staging_dir / "cleaned_load.csv")
    write_csv(hosting_summary, staging_dir / "hosting_summary.csv")
    write_csv(stress_summary, staging_dir / "stress_summary.csv")
    write_csv(voltage_profile, staging_dir / "voltage_profile.csv")
    write_csv(validation_residuals, staging_dir / "validation_residuals.csv")
    write_csv(sensitivity, staging_dir / "sensitivity.csv")
    (staging_dir / "answer.json").write_text(
        json.dumps(answer, indent=2, ensure_ascii=True) + "\n", encoding="ascii"
    )
    (staging_dir / "report.md").write_text(report_text + "\n", encoding="ascii")


def publish_outputs(staging_dir: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename in REQUIRED_OUTPUTS:
        source = staging_dir / filename
        target = output_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))


def run_pipeline(data_dir: Path, output_dir: Path) -> None:
    protocol = json.loads((data_dir / "analysis_protocol.json").read_text(encoding="utf-8"))
    network = build_network(data_dir, protocol)
    cleaned_load, load_pivot, load_q_pivot, times = clean_load_measurements(data_dir, network)
    pv_pivot = clean_pv_measurements(data_dir, network, times)

    load_p_topo = reindex_to_topology(network, load_pivot)
    load_q_topo = reindex_to_topology(network, load_q_pivot)
    pv_topo = reindex_to_topology(network, pv_pivot)

    candidate_scales = [float(scale) for scale in protocol["candidate_pv_scales"]]
    nominal_results: list[CandidateResult] = []
    for scale in candidate_scales:
        nominal_results.append(
            analyze_candidate(
                network=network,
                times=times,
                load_p_topo=load_p_topo,
                load_q_topo=load_q_topo,
                pv_topo=pv_topo,
                pv_scale=scale,
                slack_voltage_pu=float(protocol["slack_voltage_pu"]),
                ampacity_multiplier=1.0,
                voltage_min_pu=float(protocol["voltage_min_pu"]),
                voltage_max_pu=float(protocol["voltage_max_pu"]),
                thermal_limit_fraction=float(protocol["thermal_limit_fraction"]),
                tolerance=float(protocol["power_flow_tolerance"]),
                max_iterations=int(protocol["power_flow_max_iterations"]),
                store_profiles=True,
            )
        )

    nominal_results_by_scale = {result.pv_scale: result for result in nominal_results}
    hosting_summary = candidate_results_to_frame(nominal_results).sort_values(
        "pv_scale"
    ).reset_index(drop=True)
    voltage_profile = build_voltage_profile_frame(network, times, nominal_results)

    stress_results: dict[str, list[CandidateResult]] = {}
    stress_rows = []
    for scenario in protocol["stress_scenarios"]:
        scenario_id = str(scenario["scenario_id"])
        scenario_results = []
        for scale in candidate_scales:
            result = analyze_candidate(
                network=network,
                times=times,
                load_p_topo=load_p_topo * float(scenario["load_multiplier"]),
                load_q_topo=load_q_topo * float(scenario["load_multiplier"]),
                pv_topo=pv_topo * float(scenario["pv_multiplier"]),
                pv_scale=scale,
                slack_voltage_pu=float(protocol["slack_voltage_pu"])
                + float(scenario["slack_voltage_delta_pu"]),
                ampacity_multiplier=float(scenario["ampacity_multiplier"]),
                voltage_min_pu=float(protocol["voltage_min_pu"]),
                voltage_max_pu=float(protocol["voltage_max_pu"]),
                thermal_limit_fraction=float(protocol["thermal_limit_fraction"]),
                tolerance=float(protocol["power_flow_tolerance"]),
                max_iterations=int(protocol["power_flow_max_iterations"]),
                store_profiles=False,
            )
            scenario_results.append(result)
            stress_rows.append(
                {
                    "scenario_id": scenario_id,
                    "pv_scale": result.pv_scale,
                    "max_voltage_pu": result.max_voltage_pu,
                    "min_voltage_pu": result.min_voltage_pu,
                    "max_line_loading_fraction": result.max_line_loading_fraction,
                    "voltage_violation_count": result.voltage_violation_count,
                    "thermal_violation_count": result.thermal_violation_count,
                    "critical_bus_id": result.critical_bus_id,
                    "critical_line_id": result.critical_line_id,
                    "feasible": "true" if result.feasible else "false",
                }
            )
        stress_results[scenario_id] = scenario_results
    stress_summary = (
        pd.DataFrame(stress_rows)
        .sort_values(["scenario_id", "pv_scale"])
        .reset_index(drop=True)
    )

    hosting_scale = choose_hosting_scale(nominal_results)
    binding_constraint = choose_binding_constraint(nominal_results, hosting_scale)
    robust_scale = choose_robust_scale(candidate_scales, stress_results)
    binding_scenario_id = choose_binding_scenario(candidate_scales, robust_scale, stress_results)
    selected_result = nominal_results_by_scale[hosting_scale]

    validation_residuals, validation_rmse_pu = build_validation_frame(
        data_dir=data_dir,
        validation_scale=float(protocol["validation_pv_scale"]),
        times=times,
        network=network,
        nominal_results_by_scale=nominal_results_by_scale,
    )
    sensitivity, max_sensitivity_bus_id = compute_sensitivity(
        network=network,
        selected_scale=hosting_scale,
        selected_result=selected_result,
        times=times,
        load_p_topo=load_p_topo,
        load_q_topo=load_q_topo,
        pv_topo=pv_topo,
        protocol=protocol,
    )

    answer = {
        "hosting_capacity_scale": hosting_scale,
        "robust_hosting_capacity_scale": robust_scale,
        "binding_constraint": binding_constraint,
        "binding_scenario_id": binding_scenario_id,
        "critical_bus_id": selected_result.critical_bus_id,
        "critical_line_id": selected_result.critical_line_id,
        "validation_rmse_pu": validation_rmse_pu,
        "max_sensitivity_bus_id": max_sensitivity_bus_id,
    }

    report_text = build_report(answer, hosting_summary, stress_summary, protocol)

    staging_dir = Path(tempfile.mkdtemp(prefix="hosting_capacity_", dir=str(output_dir.parent)))
    try:
        stage_outputs(
            staging_dir=staging_dir,
            cleaned_load=cleaned_load,
            hosting_summary=hosting_summary,
            stress_summary=stress_summary,
            voltage_profile=voltage_profile,
            validation_residuals=validation_residuals,
            sensitivity=sensitivity,
            answer=answer,
            report_text=report_text,
        )
        publish_outputs(staging_dir, output_dir)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Radial feeder PV hosting-capacity pipeline")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        run_pipeline(args.data_dir.resolve(), args.output_dir.resolve())
    except PipelineError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
