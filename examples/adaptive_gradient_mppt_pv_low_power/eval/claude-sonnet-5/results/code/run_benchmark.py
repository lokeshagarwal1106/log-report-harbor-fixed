"""Generate all deliverables for the adaptive-gradient MPPT benchmark.

Produces results/iv_curve_stc.csv, results/pv_curve_psc.csv,
results/metrics.csv, results/answer.json, and the four required figures
under results/figures/. All numbers are computed from mppt_benchmark.py;
nothing here is hard-coded.
"""
import json
import pathlib

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import mppt_benchmark as mb

DATA_DIR = pathlib.Path("/home/agent/data")
RESULTS_DIR = pathlib.Path("/home/agent/results")
FIG_DIR = RESULTS_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)


def build_iv_curve_stc(params):
    voc = params["voc_stc_v"]
    v_grid = np.linspace(1e-6, voc * 1.02, 300)
    rows = []
    for v in v_grid:
        i = mb.cell_current(float(v), 1000.0, 25.0, params)
        rows.append({"v_v": float(v), "i_a": i, "p_w": float(v) * i})
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS_DIR / "iv_curve_stc.csv", index=False)
    idx = df["p_w"].idxmax()
    return df, float(df.loc[idx, "v_v"]), float(df.loc[idx, "p_w"])


def build_psc_curve(params):
    irr = pd.read_csv(DATA_DIR / "irradiance_psc.csv")
    g_subs = [float(irr["g_sub1_w_per_m2"].iloc[0]),
              float(irr["g_sub2_w_per_m2"].iloc[0]),
              float(irr["g_sub3_w_per_m2"].iloc[0])]
    rows = mb.psc_power_curve(g_subs, 25.0, params, n_points=401)
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS_DIR / "pv_curve_psc.csv", index=False)
    p_arr = df["p_w"].to_numpy()
    n_local_maxima = mb._count_local_maxima(p_arr)
    idx = df["p_w"].idxmax()
    return df, n_local_maxima, float(df.loc[idx, "v_v"]), float(df.loc[idx, "p_w"]), g_subs


def build_metrics(params):
    rows, runs = mb.compute_all_metrics(DATA_DIR, params)
    df = pd.DataFrame(rows)[["algorithm", "profile", "eta_pct", "ttrack_ms",
                              "delta_p_ss_pct", "x_comp", "fom"]]
    df.to_csv(RESULTS_DIR / "metrics.csv", index=False)
    return df, runs


def get(df, algo, profile, col):
    return float(df[(df.algorithm == algo) & (df.profile == profile)][col].iloc[0])


def build_answer_json(df, pmpp_stc_mw, vmpp_stc_mv, n_local_maxima, p_gmpp_psc_mw):
    fom_by_algo = df.groupby("algorithm")["fom"].mean()

    baseline_eta_step = get(df, "baseline", "step", "eta_pct")
    adaptive_eta_step = get(df, "adaptive", "step", "eta_pct")
    adaptive_eta_psc = get(df, "adaptive", "psc", "eta_pct")
    baseline_eta_psc = get(df, "baseline", "psc", "eta_pct")
    adaptive_init_eta_psc = get(df, "adaptive_init", "psc", "eta_pct")

    clause1 = fom_by_algo["adaptive_init"] > fom_by_algo["baseline"]
    clause2 = (adaptive_init_eta_psc - baseline_eta_psc) >= 15.0
    clause3 = (adaptive_eta_step - baseline_eta_step) >= -0.5
    acceptance = bool(clause1 and clause2 and clause3)

    answer = {
        "pmpp_stc_mw": pmpp_stc_mw,
        "vmpp_stc_mv": vmpp_stc_mv,
        "n_local_maxima_psc": int(n_local_maxima),
        "p_gmpp_psc_mw": p_gmpp_psc_mw,
        "baseline_eta_step_pct": baseline_eta_step,
        "adaptive_eta_step_pct": adaptive_eta_step,
        "baseline_eta_ramp_pct": get(df, "baseline", "en50530_ramp", "eta_pct"),
        "adaptive_eta_ramp_pct": get(df, "adaptive", "en50530_ramp", "eta_pct"),
        "baseline_eta_psc_pct": baseline_eta_psc,
        "adaptive_eta_psc_pct": adaptive_eta_psc,
        "adaptive_init_eta_psc_pct": adaptive_init_eta_psc,
        "baseline_ttrack_step_ms": get(df, "baseline", "step", "ttrack_ms"),
        "adaptive_ttrack_step_ms": get(df, "adaptive", "step", "ttrack_ms"),
        "fom_baseline_mean": float(fom_by_algo["baseline"]),
        "fom_adaptive_mean": float(fom_by_algo["adaptive_init"]),
        "acceptance_criteria_met": acceptance,
    }
    with open(RESULTS_DIR / "answer.json", "w") as f:
        json.dump(answer, f, indent=2)

    print("Acceptance clauses:")
    print(f"  1) mean FoM adaptive_init ({fom_by_algo['adaptive_init']:.4f}) > "
          f"mean FoM baseline ({fom_by_algo['baseline']:.4f}): {clause1}")
    print(f"  2) adaptive_init - baseline eta on psc "
          f"({adaptive_init_eta_psc:.3f} - {baseline_eta_psc:.3f} = "
          f"{adaptive_init_eta_psc - baseline_eta_psc:.3f} pp) >= 15 pp: {clause2}")
    print(f"  3) adaptive - baseline eta on step "
          f"({adaptive_eta_step:.3f} - {baseline_eta_step:.3f} = "
          f"{adaptive_eta_step - baseline_eta_step:.3f} pp) >= -0.5 pp: {clause3}")
    print(f"  overall acceptance_criteria_met: {acceptance}")
    return answer


def make_pv_curves_figure(iv_df, psc_df, vmpp_stc, pmpp_stc, n_local_maxima,
                           v_gmpp, p_gmpp):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))

    ax = axes[0]
    ax.plot(iv_df["v_v"], iv_df["i_a"] * 1000, color="#3b6fa0", label="I-V")
    ax.set_xlabel("Cell voltage V (V)")
    ax.set_ylabel("Cell current I (mA)", color="#3b6fa0")
    ax.tick_params(axis="y", labelcolor="#3b6fa0")
    ax2 = ax.twinx()
    ax2.plot(iv_df["v_v"], iv_df["p_w"] * 1000, color="#c0392b", label="P-V")
    ax2.scatter([vmpp_stc], [pmpp_stc], color="black", zorder=5,
                label=f"Cell MPP ({vmpp_stc:.3f} V, {pmpp_stc:.2f} mW)")
    ax2.set_ylabel("Cell power P (mW)", color="#c0392b")
    ax2.tick_params(axis="y", labelcolor="#c0392b")
    ax.set_title("(a) Single-cell STC I-V / P-V")
    ax2.legend(loc="lower right", fontsize=8)
    ax.grid(alpha=0.3)

    ax = axes[1]
    ax.plot(psc_df["v_v"], psc_df["p_w"] * 1000, color="#c0392b")
    ax.scatter([v_gmpp], [p_gmpp], color="black", zorder=5,
               label=f"GMPP ({v_gmpp:.3f} V, {p_gmpp:.2f} mW)")
    ax.set_xlabel("String voltage V (V)")
    ax.set_ylabel("String power P (mW)")
    ax.set_title(f"(b) Partial-shading string P-V ({n_local_maxima} local maxima)")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(FIG_DIR / "pv_curves.png", dpi=150)
    plt.close(fig)


def make_step_trace_figure(runs):
    run_b = runs[("baseline", "step")]
    run_a = runs[("adaptive", "step")]
    t = run_b["t_s"]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.plot(t, run_b["p_max_w"] * 1000, color="gray", lw=1.2, ls="--", label="$P_{max}(t)$")
    ax.plot(t, run_b["p_pv_w"] * 1000, color="#c0392b", lw=1.0, label="Baseline (fixed-step P&O)")
    ax.plot(t, run_a["p_pv_w"] * 1000, color="#1f6f43", lw=1.0, label="Adaptive gradient P&O")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Harvested PV power (mW)")
    ax.set_title("Step-profile tracking: baseline vs. adaptive reference controller")
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "mppt_step_trace.png", dpi=150)
    plt.close(fig)


def make_psc_trace_figure(runs, p_gmpp_mw):
    run_b = runs[("baseline", "psc")]
    run_a = runs[("adaptive", "psc")]
    run_ai = runs[("adaptive_init", "psc")]
    t = run_b["t_s"]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.axhline(p_gmpp_mw, color="gray", lw=1.2, ls="--", label="$P_{GMPP}$")
    ax.plot(t, run_b["p_pv_w"] * 1000, color="#c0392b", lw=1.0, label="Baseline (fixed-step P&O)")
    ax.plot(t, run_a["p_pv_w"] * 1000, color="#1f6f43", lw=1.0, label="Adaptive (no init)")
    ax.plot(t, run_ai["p_pv_w"] * 1000, color="#2c3e91", lw=1.2, label="Adaptive + initialization")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Harvested PV power (mW)")
    ax.set_title("Partial-shading tracking: local-optimum avoidance")
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "mppt_psc_trace.png", dpi=150)
    plt.close(fig)


def make_fom_comparison_figure(df):
    profiles = ["step", "en50530_ramp", "psc"]
    baseline_vals = [get(df, "baseline", p, "fom") for p in profiles]
    init_vals = [get(df, "adaptive_init", p, "fom") for p in profiles]
    x = np.arange(len(profiles))
    width = 0.35
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.bar(x - width / 2, baseline_vals, width, color="#c0392b", label="Baseline (fixed-step P&O)")
    ax.bar(x + width / 2, init_vals, width, color="#2c3e91", label="Adaptive + initialization")
    ax.set_xticks(x)
    ax.set_xticklabels(["Step", "EN50530 ramp", "PSC"])
    ax.set_ylabel("Figure of merit (%/(s$\\cdot$X))")
    ax.set_title("Per-profile figure of merit")
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fom_comparison.png", dpi=150)
    plt.close(fig)


def main():
    params = mb.load_pv_params(DATA_DIR / "pv_module.json")

    iv_df, vmpp_stc, pmpp_stc = build_iv_curve_stc(params)
    print(f"Cell STC: Vmpp={vmpp_stc:.4f} V, Pmpp={pmpp_stc*1000:.3f} mW")

    psc_df, n_local_maxima, v_gmpp, p_gmpp, g_subs = build_psc_curve(params)
    print(f"PSC string: {n_local_maxima} local maxima, GMPP="
          f"{p_gmpp*1000:.3f} mW at V={v_gmpp:.4f} V (g_subs={g_subs})")

    metrics_df, runs = build_metrics(params)
    print(metrics_df.to_string(index=False))

    answer = build_answer_json(metrics_df, pmpp_stc * 1000.0, vmpp_stc * 1000.0,
                                n_local_maxima, p_gmpp * 1000.0)

    make_pv_curves_figure(iv_df, psc_df, vmpp_stc, pmpp_stc * 1000.0,
                           n_local_maxima, v_gmpp, p_gmpp * 1000.0)
    make_step_trace_figure(runs)
    make_psc_trace_figure(runs, p_gmpp * 1000.0)
    make_fom_comparison_figure(metrics_df)

    print(json.dumps(answer, indent=2))


if __name__ == "__main__":
    main()
