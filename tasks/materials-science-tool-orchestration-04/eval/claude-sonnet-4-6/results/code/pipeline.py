#!/usr/bin/env python3
"""
Symmetry-Persistent Solid-State Transition Route Pipeline.

Usage:
    python pipeline.py <results_dir> [<data_dir>]

Defaults data_dir to /home/agent/data/ when omitted.

Writes under <results_dir>:
    intermediate/symmetry_profile.json
    intermediate/edge_audit.csv
    intermediate/scenario_route_audit.json
    answer.json
    report.md
"""

import sys
import os
import json
import math
import csv
import itertools
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import linear_sum_assignment
import spglib
import networkx as nx


# ── Proper signed-permutation matrices (det = +1) ────────────────────────────

def _build_proper_signed_perms() -> List[np.ndarray]:
    """Return all 24 proper signed-permutation 3×3 integer matrices."""
    mats: List[np.ndarray] = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((-1, 1), repeat=3):
            P = np.zeros((3, 3), dtype=int)
            for i, j in enumerate(perm):
                P[i, j] = signs[i]
            if round(float(np.linalg.det(P.astype(float)))) == 1:
                mats.append(P.copy())
    assert len(mats) == 24, f"Expected 24 proper perms, got {len(mats)}"
    return mats

PROPER_PERMS: List[np.ndarray] = _build_proper_signed_perms()


# ── Crystallographic utilities ────────────────────────────────────────────────

def det_norm_metric(lattice: np.ndarray) -> np.ndarray:
    """Determinant-normalised metric tensor G / vol^(2/3), row-vector convention."""
    L = np.asarray(lattice, dtype=float)
    G = L @ L.T
    vol = abs(float(np.linalg.det(L)))
    return G / (vol ** (2.0 / 3.0))


def min_image(d: np.ndarray) -> np.ndarray:
    """Wrap a fractional displacement vector to the nearest image."""
    return d - np.round(d)


def species_constrained_rms(
    p_frac: np.ndarray, p_nums: List[int],
    c_frac_t: np.ndarray, c_nums: List[int]
) -> float:
    """
    Species-constrained periodic fractional-site RMS.
    Solves the linear assignment that minimises total squared fractional
    displacement; returns sqrt(mean squared displacement).
    Returns 1e9 if no valid species-compatible assignment exists.
    """
    n = len(p_frac)
    BIG = 1e15
    cost = np.full((n, n), BIG, dtype=float)
    for i in range(n):
        for j in range(n):
            if p_nums[i] == c_nums[j]:
                d = min_image(
                    np.asarray(p_frac[i], float) - np.asarray(c_frac_t[j], float)
                )
                cost[i, j] = float(np.dot(d, d))
    ri, ci = linear_sum_assignment(cost)
    vals = cost[ri, ci]
    if np.any(vals >= BIG * 0.5):
        return 1e9
    return math.sqrt(float(np.mean(vals)))


def find_best_orientation(
    parent_prim: dict, child_prim: dict
) -> Tuple[np.ndarray, float, float]:
    """
    Search all 24 proper signed-permutation matrices and return
    (P, metric_misfit, site_rms) that lexicographically minimises
    (metric_misfit, site_rms).

    With row-vector lattice L and fractional coords f:
      oriented child metric  = P @ G_child_norm @ P.T
      oriented child frac    = f_child @ P.T  (then mod 1)
    """
    pL = np.asarray(parent_prim["lattice"], float)
    cL = np.asarray(child_prim["lattice"], float)
    pf = np.asarray(parent_prim["positions"], float)
    cf = np.asarray(child_prim["positions"], float)
    pn: List[int] = list(parent_prim["numbers"])
    cn: List[int] = list(child_prim["numbers"])

    Gp = det_norm_metric(pL)
    Gc = det_norm_metric(cL)

    best_P: Optional[np.ndarray] = None
    best_mm = float("inf")
    best_rms = float("inf")

    for P in PROPER_PERMS:
        Pf = P.astype(float)
        Gc_rot = Pf @ Gc @ Pf.T
        mm = float(np.linalg.norm(Gp - Gc_rot, "fro"))

        cf_t = (cf @ Pf.T) % 1.0
        rms = species_constrained_rms(pf, pn, cf_t, cn)

        if mm < best_mm - 1e-12 or (
            abs(mm - best_mm) < 1e-12 and rms < best_rms - 1e-12
        ):
            best_P = P.copy()
            best_mm = mm
            best_rms = rms

    assert best_P is not None
    return best_P, best_mm, best_rms


def volume_log_strain(parent_prim: dict, child_prim: dict) -> float:
    """abs(log(vol_child / vol_parent)) on the primitive lattices."""
    pL = np.asarray(parent_prim["lattice"], float)
    cL = np.asarray(child_prim["lattice"], float)
    return abs(math.log(abs(float(np.linalg.det(cL))) / abs(float(np.linalg.det(pL)))))


# ── Symmetry profiling ────────────────────────────────────────────────────────

def symmetry_profile_and_prim(
    struct: dict,
    symprec_grid: List[float],
    angle_tol: float,
    min_persist: int,
) -> Tuple[List[dict], int, str, int, float, dict]:
    """
    Evaluate spglib at each symprec, select the persistent space-group number
    (greatest count; tie-break: larger number), generate idealized primitive
    standard cell at the smallest producing tolerance.

    Returns:
        profile_rows  – one dict per tolerance: {symprec, number, international, operations}
        sg_number     – selected persistent SG number
        symbol        – international symbol at selected tolerance
        operations    – operation count at selected tolerance
        selected_sp   – smallest symprec producing sg_number
        prim_cell     – {lattice, positions, numbers} of the primitive cell
    """
    cell = (struct["lattice"], struct["fractional_positions"], struct["numbers"])
    profile: List[dict] = []
    sg_counts: Dict[int, int] = {}

    for sp in symprec_grid:
        ds = spglib.get_symmetry_dataset(cell, symprec=sp, angle_tolerance=angle_tol)
        if ds is None:
            raise RuntimeError(
                f"spglib.get_symmetry_dataset returned None for "
                f"'{struct['id']}' at symprec={sp}"
            )
        num = int(ds.number)
        row: dict = {
            "symprec": sp,
            "number": num,
            "international": str(ds.international),
            "operations": int(len(ds.rotations)),
        }
        profile.append(row)
        sg_counts[num] = sg_counts.get(num, 0) + 1

    persistent = [
        (cnt, num) for num, cnt in sg_counts.items() if cnt >= min_persist
    ]
    if not persistent:
        raise RuntimeError(
            f"No persistent symmetry for '{struct['id']}': counts = {sg_counts}"
        )

    # Greatest count; tie-break: larger SG number
    persistent.sort(key=lambda x: (-x[0], -x[1]))
    sel_num: int = persistent[0][1]

    # Smallest symprec that produces sel_num
    sel_sp: Optional[float] = None
    sel_sym: Optional[str] = None
    sel_ops: Optional[int] = None
    for sp, row in zip(symprec_grid, profile):
        if row["number"] == sel_num:
            sel_sp = sp
            sel_sym = row["international"]
            sel_ops = row["operations"]
            break

    assert sel_sp is not None

    # Idealized primitive standard cell
    prim = spglib.standardize_cell(
        cell,
        to_primitive=True,
        no_idealize=False,
        symprec=sel_sp,
        angle_tolerance=angle_tol,
    )
    if prim is None:
        raise RuntimeError(
            f"spglib.standardize_cell returned None for '{struct['id']}'"
        )

    prim_cell: dict = {
        "lattice": prim[0].tolist(),
        "positions": prim[1].tolist(),
        "numbers": [int(n) for n in prim[2]],
    }
    return profile, sel_num, sel_sym, sel_ops, sel_sp, prim_cell


# ── Edge computation ──────────────────────────────────────────────────────────

def compute_edges(
    phase_data: Dict[str, dict],
    ids: List[str],
    edge_limits: dict,
    cost_coeffs: dict,
) -> List[dict]:
    """Compute all ordered non-self pairs and their edge metrics."""
    edges: List[dict] = []
    for pid in ids:
        for cid in ids:
            if pid == cid:
                continue
            pp = phase_data[pid]
            cp = phase_data[cid]

            p_ops: int = pp["operations"]
            c_ops: int = cp["operations"]
            sym_ok: bool = bool(p_ops >= c_ops and p_ops % c_ops == 0)

            vls: float = volume_log_strain(pp["primitive"], cp["primitive"])
            best_P, mm, site_rms = find_best_orientation(
                pp["primitive"], cp["primitive"]
            )
            energy_up: float = max(0.0, float(cp["energy"]) - float(pp["energy"]))

            lim = edge_limits
            admissible: bool = bool(
                sym_ok
                and vls <= lim["volume_log_strain_max"]
                and mm <= lim["metric_misfit_max"]
                and site_rms <= lim["site_rms_fractional_max"]
                and energy_up <= lim["energy_uphill_max_meV_atom"]
            )

            cost: float = (
                cost_coeffs["energy_uphill"] * energy_up
                + cost_coeffs["volume_log_strain"] * vls
                + cost_coeffs["metric_misfit"] * mm
                + cost_coeffs["site_rms_fractional"] * site_rms
            )

            orient_str: str = " ".join(str(int(x)) for x in best_P.flatten())

            edges.append({
                "parent": pid,
                "child": cid,
                "symmetry_ok": sym_ok,
                "volume_log_strain": vls,
                "metric_misfit": mm,
                "site_rms_fractional": site_rms,
                "energy_uphill_meV_atom": energy_up,
                "cost": cost,
                "admissible": admissible,
                "orientation": orient_str,
            })
    return edges


# ── Path finding ──────────────────────────────────────────────────────────────

def all_admissible_paths(
    edges: List[dict],
    ids: List[str],
    source: str,
    target: str,
    max_edges: int,
) -> List[dict]:
    """
    Enumerate all simple directed paths source→target with ≤ max_edges admissible
    edges.  Returns list of {path, edge_costs, max_cost, total_cost}.
    """
    G = nx.DiGraph()
    G.add_nodes_from(ids)
    cost_map: Dict[Tuple[str, str], float] = {}
    for e in edges:
        if e["admissible"]:
            G.add_edge(e["parent"], e["child"])
            cost_map[(e["parent"], e["child"])] = e["cost"]

    results: List[dict] = []
    if source not in G or target not in G:
        return results

    for path in nx.all_simple_paths(G, source, target, cutoff=max_edges):
        ec = [cost_map[(path[i], path[i + 1])] for i in range(len(path) - 1)]
        results.append({
            "path": list(path),
            "edge_costs": ec,
            "max_cost": max(ec),
            "total_cost": sum(ec),
        })
    return results


def _rank_key(p: dict) -> tuple:
    """Sort key: (max_cost, total_cost, n_edges, path_ids)."""
    return (p["max_cost"], p["total_cost"], len(p["path"]) - 1, p["path"])


def pick_best(paths: List[dict]) -> Optional[dict]:
    if not paths:
        return None
    return sorted(paths, key=_rank_key)[0]


def bottleneck_info(chosen: dict) -> Tuple[List[str], float]:
    """Return (bottleneck_edge, bottleneck_cost) for the first max-cost edge."""
    mc = chosen["max_cost"]
    idx = next(
        i for i, c in enumerate(chosen["edge_costs"]) if abs(c - mc) < 1e-12
    )
    return [chosen["path"][idx], chosen["path"][idx + 1]], mc


# ── Scenario runner ───────────────────────────────────────────────────────────

def run_scenario(
    base_structs: List[dict],
    scenario: dict,
    symprec_grid: List[float],
    angle_tol: float,
    min_persist: int,
    base_lim: dict,
    base_costs: dict,
    base_max_edges: int,
    source: str,
    target: str,
) -> List[dict]:
    """
    Apply scenario overrides and recompute the full pipeline independently.
    Returns all admissible paths (or raises if none exist).
    """
    overrides = scenario.get("structure_overrides", {})
    scen_structs = [
        ({**s, **overrides[s["id"]]} if s["id"] in overrides else s)
        for s in base_structs
    ]
    ids = [s["id"] for s in scen_structs]

    pd: Dict[str, dict] = {}
    for s in scen_structs:
        _, sel_num, _, sel_ops, _, prim = symmetry_profile_and_prim(
            s, symprec_grid, angle_tol, min_persist
        )
        pd[s["id"]] = {
            "energy": s["energy_meV_atom"],
            "spacegroup_number": sel_num,
            "operations": sel_ops,
            "primitive": prim,
        }

    lim = {**base_lim, **scenario.get("edge_limits", {})}
    costs = {**base_costs, **scenario.get("edge_cost", {})}
    me = scenario.get("maximum_edges", base_max_edges)

    edges = compute_edges(pd, ids, lim, costs)
    paths = all_admissible_paths(edges, ids, source, target, me)
    if not paths:
        raise RuntimeError(
            f"No admissible {source}→{target} path in scenario '{scenario['id']}'."
        )
    return paths


# ── Robustness ────────────────────────────────────────────────────────────────

def robust_recommendation(
    scen_paths: Dict[str, List[dict]]
) -> Optional[dict]:
    """
    Find routes admissible in every scenario; rank by
    (max_scenario_bottleneck, sum_total_costs, n_edges, path_ids).
    Records worst_scenario as the lexically-first scenario attaining max bottleneck.
    Returns None if no common route exists.
    """
    if not scen_paths:
        return None

    path_sets = {
        sid: {tuple(p["path"]) for p in pl}
        for sid, pl in scen_paths.items()
    }
    common: Optional[set] = None
    for ps in path_sets.values():
        common = ps if common is None else common & ps
    if not common:
        return None

    candidates = []
    for path_tuple in common:
        sc: Dict[str, dict] = {}
        for sid, pl in scen_paths.items():
            for p in pl:
                if tuple(p["path"]) == path_tuple:
                    sc[sid] = p
                    break

        if len(sc) < len(scen_paths):
            continue  # path not present in every scenario (shouldn't happen)

        max_bn = max(v["max_cost"] for v in sc.values())
        sum_tot = sum(v["total_cost"] for v in sc.values())
        # Lexically first scenario attaining max bottleneck
        worst = min(
            sid for sid, v in sc.items() if abs(v["max_cost"] - max_bn) < 1e-12
        )
        candidates.append({
            "path": list(path_tuple),
            "max_bottleneck": max_bn,
            "sum_total": sum_tot,
            "worst_scenario": worst,
        })

    if not candidates:
        return None
    candidates.sort(
        key=lambda x: (
            x["max_bottleneck"], x["sum_total"], len(x["path"]) - 1, x["path"]
        )
    )
    return candidates[0]


# ── Report ────────────────────────────────────────────────────────────────────

def write_report(
    results_dir: str,
    sym_out: List[dict],
    base_edges: List[dict],
    base_chosen: dict,
    scen_audit: Dict[str, dict],
    robust: Optional[dict],
    protocol: dict,
    source_id: str,
    target_id: str,
    op_index: int,
) -> None:
    src = next(s for s in sym_out if s["id"] == source_id)
    tgt = next(s for s in sym_out if s["id"] == target_id)

    admissible_edges = [e for e in base_edges if e["admissible"]]
    bn_edge, bn_cost = bottleneck_info(base_chosen)

    lines = [
        "# Symmetry-Persistent Transition Route — Analysis Report",
        "",
        "## 1. Protocol Parameters",
        f"- Source phase: `{source_id}`  |  Target phase: `{target_id}`",
        f"- Symprec grid (Å): {protocol['symprec_grid_angstrom']}",
        f"- Minimum persistence: {protocol['minimum_persistence']}",
        f"- Angle tolerance: {protocol['angle_tolerance_degrees']}°  (−1 = default)",
        f"- Edge limits: {json.dumps(protocol['edge_limits'])}",
        f"- Edge cost coefficients: {json.dumps(protocol['edge_cost'])}",
        f"- Maximum edges per path: {protocol['maximum_edges']}",
        f"- Rounding precision: {protocol['numeric_round_decimals']} decimals",
        "",
        "## 2. Symmetry Profiles",
        "",
        "| Phase | Energy (meV/atom) | SG # | Symbol | Ops | sel. symprec (Å) |",
        "|-------|-------------------|------|--------|-----|-----------------|",
    ]
    for s in sym_out:
        lines.append(
            f"| {s['id']} | {s['energy']} | {s['spacegroup_number']} "
            f"| {s['symbol']} | {s['operations']} | {s['selected_symprec']} |"
        )

    lines += [
        "",
        "## 3. Endpoint Symmetry Relation",
        f"- Source `{source_id}`: SG {src['spacegroup_number']} ({src['symbol']}), "
        f"{src['operations']} operations",
        f"- Target `{target_id}`: SG {tgt['spacegroup_number']} ({tgt['symbol']}), "
        f"{tgt['operations']} operations",
        f"- Operation index (integer quotient): {op_index}",
        "",
        "## 4. Edge Admissibility",
        f"- Total ordered non-self pairs evaluated: {len(base_edges)}",
        f"- Admissible edges: {len(admissible_edges)}",
        "",
        "Admissible edges (base scenario):",
        "",
    ]
    for e in admissible_edges:
        lines.append(
            f"  {e['parent']} → {e['child']}  |  cost={e['cost']:.6f}  "
            f"vls={e['volume_log_strain']:.5f}  mm={e['metric_misfit']:.5f}  "
            f"rms={e['site_rms_fractional']:.5f}  uphill={e['energy_uphill_meV_atom']:.2f}"
        )

    path = base_chosen["path"]
    ec = base_chosen["edge_costs"]
    lines += [
        "",
        "## 5. Recommended Route",
        f"**Route**: {' → '.join(path)}",
        f"**Edge costs**: {[round(c, 6) for c in ec]}",
        f"**Bottleneck edge**: {bn_edge[0]} → {bn_edge[1]}  "
        f"(cost = {bn_cost:.8f})",
        f"**Total cost**: {base_chosen['total_cost']:.8f}",
        f"**Number of edges**: {len(path) - 1}",
        "",
        "### Route justification",
        "The recommended route is the lexicographically first path under the",
        "ranking criterion (max_edge_cost, total_cost, n_edges, node_id_sequence).",
        "All other admissible source-to-target paths have equal or larger bottleneck",
        "or equal bottleneck with larger total cost.",
        "",
        "## 6. Robustness Scenarios",
        "",
    ]
    for scen_id, v in scen_audit.items():
        if "_error" in v:
            lines.append(f"- **{scen_id}**: ⚠ {v['_error']}")
        else:
            lines.append(
                f"- **{scen_id}**: route {v['recommended_route']}, "
                f"bottleneck {v['bottleneck_cost']}, "
                f"total {v['total_route_cost']}"
            )

    if robust:
        lines += [
            "",
            "## 7. Robust Recommendation",
            f"**Robust route**: {' → '.join(robust['path'])}",
            f"- Worst scenario: **{robust['worst_scenario']}**",
            f"- Worst bottleneck cost: {robust['max_bottleneck']:.8f}",
            f"- Sum of scenario total costs: {robust['sum_total']:.8f}",
        ]
    else:
        lines += ["", "## 7. Robust Recommendation", "No common admissible route found across all scenarios."]

    lines += [
        "",
        "## 8. Methodology",
        "",
        "1. **Symmetry profiling**: `spglib.get_symmetry_dataset` at each",
        "   tolerance.  Persistent = count ≥ min_persistence.  Selection: greatest",
        "   count; tie → larger SG number.  Primitive cell via",
        "   `standardize_cell(to_primitive=True, no_idealize=False)` at the",
        "   smallest producing tolerance.",
        "",
        "2. **Orientation search**: All 24 proper signed-permutation matrices (det=+1)",
        "   searched exhaustively.  For each P the child's normalised metric is",
        "   `P @ G_child_norm @ P.T` and child fractional coords become `f @ P.T mod 1`.",
        "   Species-constrained assignment via `scipy.optimize.linear_sum_assignment`.",
        "   Selection: lexicographic minimum of (metric_misfit, site_rms).",
        "",
        "3. **Edge admissibility**: sym-ops divisibility, volume log-strain, metric",
        "   Frobenius misfit, fractional-site RMS, energy uphill — all within limits.",
        "",
        "4. **Path ranking**: `nx.all_simple_paths` up to max_edges;",
        "   sorted by (max_cost, total_cost, n_edges, path_ids).",
        "",
        "5. **Robustness**: per-scenario full recomputation; common path set by",
        "   intersection; ranked by (max_scenario_bottleneck, sum_totals, n_edges, ids).",
        "",
        "## 9. Limitations",
        "",
        "- Site RMS is in fractional coordinates; Cartesian distances would require",
        "  metric-tensor-weighted norms.",
        "- No origin-shift optimisation: fractional-site comparison uses `mod 1`",
        "  without searching lattice-translation offsets.",
        "- Primitive cells may differ from conventional cells for centred lattices;",
        "  all quantities are evaluated on the primitive cell.",
    ]

    with open(os.path.join(results_dir, "report.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: pipeline.py <results_dir> [<data_dir>]", file=sys.stderr)
        sys.exit(1)

    results_dir: str = sys.argv[1]
    data_dir: str = sys.argv[2] if len(sys.argv) > 2 else "/home/agent/data"

    os.makedirs(os.path.join(results_dir, "code"), exist_ok=True)
    os.makedirs(os.path.join(results_dir, "intermediate"), exist_ok=True)

    # ── Load ──────────────────────────────────────────────────────────────────
    with open(os.path.join(data_dir, "structures.json")) as fh:
        structures: List[dict] = json.load(fh)["structures"]
    if not structures:
        raise RuntimeError("Empty structure list — nothing to process.")

    with open(os.path.join(data_dir, "route_protocol.json")) as fh:
        protocol: dict = json.load(fh)

    source_id: str = protocol["source_id"]
    target_id: str = protocol["target_id"]
    ids: List[str] = [s["id"] for s in structures]

    if source_id not in ids:
        raise RuntimeError(f"Source phase '{source_id}' absent from structures.")
    if target_id not in ids:
        raise RuntimeError(f"Target phase '{target_id}' absent from structures.")

    symprec_grid: List[float] = protocol["symprec_grid_angstrom"]
    angle_tol: float = float(protocol["angle_tolerance_degrees"])
    min_persist: int = int(protocol["minimum_persistence"])
    base_lim: dict = protocol["edge_limits"]
    base_costs: dict = protocol["edge_cost"]
    max_edges: int = int(protocol["maximum_edges"])
    round_dec: int = int(protocol["numeric_round_decimals"])
    scenarios: List[dict] = protocol.get("robustness_scenarios", [])

    # ── Step 1: Symmetry profiles ─────────────────────────────────────────────
    print("Step 1: Computing symmetry profiles …")
    sym_out: List[dict] = []
    phase_data: Dict[str, dict] = {}

    for s in structures:
        profile, sel_num, sel_sym, sel_ops, sel_sp, prim = (
            symmetry_profile_and_prim(s, symprec_grid, angle_tol, min_persist)
        )
        sym_out.append({
            "id": s["id"],
            "energy": s["energy_meV_atom"],
            "profile": profile,
            "spacegroup_number": sel_num,
            "symbol": sel_sym,
            "operations": sel_ops,
            "selected_symprec": sel_sp,
        })
        phase_data[s["id"]] = {
            "energy": s["energy_meV_atom"],
            "spacegroup_number": sel_num,
            "operations": sel_ops,
            "primitive": prim,
        }
        print(
            f"  {s['id']:10s}  SG {sel_num:4d}  {sel_sym:12s}  "
            f"{sel_ops:3d} ops  symprec={sel_sp}"
        )

    with open(
        os.path.join(results_dir, "intermediate", "symmetry_profile.json"), "w"
    ) as fh:
        json.dump(sym_out, fh, indent=2)

    # ── Step 2: Edge audit ────────────────────────────────────────────────────
    print(f"\nStep 2: Computing {len(ids)*(len(ids)-1)} directed edges …")
    base_edges = compute_edges(phase_data, ids, base_lim, base_costs)

    CSV_FIELDS = [
        "parent", "child", "symmetry_ok", "volume_log_strain", "metric_misfit",
        "site_rms_fractional", "energy_uphill_meV_atom", "cost",
        "admissible", "orientation",
    ]
    with open(
        os.path.join(results_dir, "intermediate", "edge_audit.csv"), "w", newline=""
    ) as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for e in base_edges:
            writer.writerow({
                "parent": e["parent"],
                "child": e["child"],
                "symmetry_ok": e["symmetry_ok"],
                "volume_log_strain": round(e["volume_log_strain"], round_dec),
                "metric_misfit": round(e["metric_misfit"], round_dec),
                "site_rms_fractional": round(e["site_rms_fractional"], round_dec),
                "energy_uphill_meV_atom": round(e["energy_uphill_meV_atom"], round_dec),
                "cost": round(e["cost"], round_dec),
                "admissible": e["admissible"],
                "orientation": e["orientation"],
            })

    admissible_count = sum(1 for e in base_edges if e["admissible"])
    print(f"  {admissible_count} of {len(base_edges)} edges are admissible.")

    # ── Step 3: Base route ────────────────────────────────────────────────────
    print(f"\nStep 3: Finding best {source_id}→{target_id} path …")
    base_paths = all_admissible_paths(base_edges, ids, source_id, target_id, max_edges)
    if not base_paths:
        raise RuntimeError(
            f"No admissible path from '{source_id}' to '{target_id}'."
        )

    base_chosen = pick_best(base_paths)
    assert base_chosen is not None
    bn_edge, bn_cost = bottleneck_info(base_chosen)
    print(
        f"  Recommended: {' → '.join(base_chosen['path'])}\n"
        f"  Bottleneck:  {bn_edge} cost={bn_cost:.6f}\n"
        f"  Total cost:  {base_chosen['total_cost']:.6f}"
    )

    # ── Step 4: Scenarios ─────────────────────────────────────────────────────
    print("\nStep 4: Running robustness scenarios …")
    scen_audit: Dict[str, dict] = {}
    scen_paths: Dict[str, List[dict]] = {}

    for scenario in scenarios:
        sid = scenario["id"]
        try:
            s_paths = run_scenario(
                structures, scenario, symprec_grid, angle_tol, min_persist,
                base_lim, base_costs, max_edges, source_id, target_id,
            )
            s_best = pick_best(s_paths)
            assert s_best is not None
            s_bn, s_bn_c = bottleneck_info(s_best)
            scen_audit[sid] = {
                "recommended_route": s_best["path"],
                "bottleneck_edge": s_bn,
                "bottleneck_cost": round(s_bn_c, round_dec),
                "total_route_cost": round(s_best["total_cost"], round_dec),
            }
            scen_paths[sid] = s_paths
            print(
                f"  {sid}: {' → '.join(s_best['path'])}  "
                f"bottleneck={s_bn_c:.6f}"
            )
        except RuntimeError as exc:
            scen_audit[sid] = {
                "recommended_route": [],
                "bottleneck_edge": [],
                "bottleneck_cost": 0.0,
                "total_route_cost": 0.0,
                "_error": str(exc),
            }
            print(f"  {sid}: ERROR — {exc}")

    with open(
        os.path.join(results_dir, "intermediate", "scenario_route_audit.json"), "w"
    ) as fh:
        clean = {
            sid: {k: v for k, v in val.items() if not k.startswith("_")}
            for sid, val in scen_audit.items()
        }
        json.dump(clean, fh, indent=2)

    # ── Step 5: Robust recommendation ────────────────────────────────────────
    print("\nStep 5: Computing robust recommendation …")
    robust = robust_recommendation(scen_paths)
    if robust:
        print(
            f"  Robust route: {' → '.join(robust['path'])}\n"
            f"  Worst scenario: {robust['worst_scenario']}\n"
            f"  Worst bottleneck: {robust['max_bottleneck']:.6f}"
        )
    else:
        print("  No common admissible route found.")

    # ── Step 6: Endpoint relation ─────────────────────────────────────────────
    src_ops: int = phase_data[source_id]["operations"]
    tgt_ops: int = phase_data[target_id]["operations"]
    src_spg: int = phase_data[source_id]["spacegroup_number"]
    tgt_spg: int = phase_data[target_id]["spacegroup_number"]
    op_index: int = src_ops // tgt_ops

    # ── Write answer.json ─────────────────────────────────────────────────────
    answer: dict = {
        "recommended_route": base_chosen["path"],
        "bottleneck_edge": bn_edge,
        "bottleneck_cost": round(bn_cost, round_dec),
        "total_route_cost": round(base_chosen["total_cost"], round_dec),
        "endpoint_relation": {
            "source_spacegroup": src_spg,
            "target_spacegroup": tgt_spg,
            "operation_index": op_index,
        },
        "robust_recommendation": (
            {
                "route": robust["path"],
                "worst_scenario": robust["worst_scenario"],
                "worst_bottleneck_cost": round(robust["max_bottleneck"], round_dec),
                "sum_scenario_total_costs": round(robust["sum_total"], round_dec),
            }
            if robust
            else {
                "route": base_chosen["path"],
                "worst_scenario": "",
                "worst_bottleneck_cost": 0.0,
                "sum_scenario_total_costs": 0.0,
            }
        ),
    }

    with open(os.path.join(results_dir, "answer.json"), "w") as fh:
        json.dump(answer, fh, indent=2)

    # ── Write report.md ───────────────────────────────────────────────────────
    write_report(
        results_dir, sym_out, base_edges, base_chosen,
        scen_audit, robust, protocol, source_id, target_id, op_index,
    )

    print("\nPipeline complete.")
    print(f"  answer.json → {os.path.join(results_dir, 'answer.json')}")


if __name__ == "__main__":
    main()
