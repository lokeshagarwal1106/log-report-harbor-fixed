#!/usr/bin/env python3
"""Reference solution (oracle) for PHYS-LIT-2026-002 — The Nuclear-Data Error
Budget in Monte Carlo Neutron Transport (Literature Synthesis).

Deterministically generates the golden deliverables under the results directory:

  results/report.md            synthesis (six sections + References)
  results/answer.json          papers / computed_metrics / evidence
  results/figures/methodology_comparison.png
  results/figures/error_budget_map.png
  results/code/generate_synthesis.py   self-copy of this script

The oracle encodes the facts an expert recovers from the three source papers
bundled in data/; it does not parse them at run time. All numeric `computed_metrics` are extracted from the papers or
derived from extracted values and re-derived here so the file stays consistent.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUTPUT_DIR = Path(os.environ.get("SCI_RESULTS_DIR", "/home/agent/results"))

# ---------------------------------------------------------------------------
# Source-reported quantities (locked from the three source papers).
# ---------------------------------------------------------------------------

# Paper 1 (EMC, Biot et al. 2025) — sampling route to physical nuclear-data uncertainty.
EMC_NUBAR_SIGMA_ND_PCM = 330.5        # analytic benchmark, nubar (Table 4, EMC)
EMC_CHI_SIGMA_ND_PCM = 90.89          # analytic benchmark, fission spectrum (Table 4, EMC)
EMC_RHO_SIGMA_ND_PCM = 92.54          # analytic benchmark, 239Pu density (Table 4, EMC)
EMC_COMBINED_SIGMA_ND_PCM = 351.9     # analytic benchmark, combined (Table 4, EMC)
EMC_SPHERICAL_COMBINED_SIGMA_ND_PCM = 431.2  # spherical benchmark, combined (Table 5, EMC)

# Paper 2 (Hashemi et al. 2026) — numerical data-representation error in full-core MC.
HASHEMI_VVER_MEAN_DK_PCM = 29.21      # VVER-1000 k_eff mean |dk| (Table 5)
HASHEMI_VVER_MAX_DK_PCM = 96.79       # VVER-1000 k_eff max |dk| at day 12 (Table 5)
HASHEMI_VVER_SPEEDUP = 1.741          # VVER-1000 wall-time speedup (Table 4)
HASHEMI_EPR_SPEEDUP = 1.217           # EPR wall-time speedup (Table 4)

# Paper 3 (PIFP / EPT, Jo & Lee 2026) — perturbation route to physical sensitivity.
PIFP_PLUS7_BORON_EP_ERROR_PCM = 6.0       # exact-perturbation error at 5000 ppm, PLUS7 boron (Sec 3.3)
PIFP_PLUS7_DOS_ERROR_PCM = 22015.0        # first-order DOS error magnitude at 5000 ppm (Sec 3.3)
PIFP_BORON_SWEEP_DP_TO_EP_SPEEDUP = 15.1  # boron sweep (28 cases) speedup vs direct perturbation (Sec 3.3)


def _derive_computed_metrics() -> dict:
    """Emit the extracted magnitudes and the derived cross-paper quantities.
    The two derived ratios are recomputed from the extracted values so the file
    cannot drift out of internal consistency."""
    metrics = {
        # Paper 1 (EMC) — physical uncertainty by sampling.
        "analytic_nubar_nd_uncertainty_pcm": EMC_NUBAR_SIGMA_ND_PCM,
        "analytic_combined_nd_uncertainty_pcm": EMC_COMBINED_SIGMA_ND_PCM,
        "spherical_combined_nd_uncertainty_pcm": EMC_SPHERICAL_COMBINED_SIGMA_ND_PCM,
        # Quadrature sum of the three independent EMC contributions (Eq. 11), and
        # its small discrepancy from the directly computed combined value: both are
        # recomputed here from the contributions so they cannot drift.
        "combined_quadrature_sum_pcm":
            (EMC_NUBAR_SIGMA_ND_PCM**2 + EMC_CHI_SIGMA_ND_PCM**2 + EMC_RHO_SIGMA_ND_PCM**2) ** 0.5,
        "combined_quadrature_discrepancy_pcm":
            (EMC_NUBAR_SIGMA_ND_PCM**2 + EMC_CHI_SIGMA_ND_PCM**2 + EMC_RHO_SIGMA_ND_PCM**2) ** 0.5
            - EMC_COMBINED_SIGMA_ND_PCM,
        # Paper 2 (Hashemi) — numerical representation error.
        "vver_keff_library_shift_mean_pcm": HASHEMI_VVER_MEAN_DK_PCM,
        "vver_keff_library_shift_max_pcm": HASHEMI_VVER_MAX_DK_PCM,
        "vver_compression_speedup": HASHEMI_VVER_SPEEDUP,
        "epr_compression_speedup": HASHEMI_EPR_SPEEDUP,
        # Paper 3 (PIFP) — physical sensitivity by exact perturbation.
        "plus7_boron_exact_pt_error_pcm": PIFP_PLUS7_BORON_EP_ERROR_PCM,
        "plus7_boron_firstorder_error_pcm": PIFP_PLUS7_DOS_ERROR_PCM,
        "plus7_boron_sweep_speedup": PIFP_BORON_SWEEP_DP_TO_EP_SPEEDUP,
        # Derived cross-paper quantities.
        # (a) Physical nuclear-data uncertainty (EMC combined, hundreds of pcm)
        #     over numerical representation error (Hashemi mean, tens of pcm):
        #     shows the physical budget dominates the representation budget.
        "nd_uncertainty_to_keff_shift_ratio":
            EMC_COMBINED_SIGMA_ND_PCM / HASHEMI_VVER_MEAN_DK_PCM,
        # (b) Largest first-order error (DOS) vs exact perturbation on the same
        #     PLUS7 boron case: shows why exactness matters for large perturbations.
        "exact_to_firstorder_perturbation_error_ratio":
            PIFP_PLUS7_DOS_ERROR_PCM / PIFP_PLUS7_BORON_EP_ERROR_PCM,
    }
    return metrics


def _validate(metrics: dict) -> None:
    """Internal-consistency validation. Raises ValueError on contradiction."""
    if EMC_COMBINED_SIGMA_ND_PCM <= 0 or HASHEMI_VVER_MEAN_DK_PCM <= 0:
        raise ValueError("Uncertainty magnitudes must be strictly positive.")
    if PIFP_PLUS7_BORON_EP_ERROR_PCM <= 0:
        raise ValueError("Exact-perturbation error must be strictly positive.")
    # The physical nuclear-data uncertainty must exceed the representation error.
    if not metrics["nd_uncertainty_to_keff_shift_ratio"] > 1.0:
        raise ValueError("Physical nuclear-data uncertainty should dominate representation error.")
    # The derived ratios must equal their defining quotients.
    if abs(metrics["nd_uncertainty_to_keff_shift_ratio"]
           - EMC_COMBINED_SIGMA_ND_PCM / HASHEMI_VVER_MEAN_DK_PCM) > 1e-9:
        raise ValueError("nd_uncertainty_to_keff_shift_ratio is inconsistent.")
    if abs(metrics["exact_to_firstorder_perturbation_error_ratio"]
           - PIFP_PLUS7_DOS_ERROR_PCM / PIFP_PLUS7_BORON_EP_ERROR_PCM) > 1e-9:
        raise ValueError("exact_to_firstorder_perturbation_error_ratio is inconsistent.")


PAPERS = [
    {
        "paper_id": "paper1",
        "authors_year": "Biot, Ducru, Sobes, Lewis, Forget (2025)",
        "identifier": "10.1051/epjn/2025052",
        "error_budget": "physical nuclear-data uncertainty (stochastic sampling)",
        "mechanism": "Embedded Monte Carlo separates statistical from total variance in one run to infer sigma_ND.",
        "single_calc_or_efficiency": "One MC run with reduced particles instead of Total Monte Carlo's full solve per random data sample.",
        "degradation_regime": "Large 1% 239Pu-density perturbation: fission source not reconverged, so EMC underestimates uncertainty.",
        "headline_pcm": "combined nuclear-data sigma_ND about 352 pcm (analytic), 431 pcm (spherical)",
    },
    {
        "paper_id": "paper2",
        "authors_year": "Hashemi, Macian-Juan, Ohlerich (2026)",
        "identifier": "10.1038/s41598-026-35227-9",
        "error_budget": "numerical data-representation error from ML-compressed cross sections",
        "mechanism": "Adaptive ML resampling thins pointwise energy grids for 23 nuclides and writes reduced OpenMC HDF5 data.",
        "single_calc_or_efficiency": "the compressed library speeds full-core depletion by 1.22x (EPR) to 1.74x (VVER-1000) and lowers peak memory, with no separate uncertainty run",
        "degradation_regime": "Not physical UQ; may degrade for strong absorbers, coolant boron, WMP re-enable, or extrapolated thinning.",
        "headline_pcm": "VVER-1000 k_eff representation error mean 29.2 pcm, max 96.8 pcm",
    },
    {
        "paper_id": "paper3",
        "authors_year": "Jo, Lee (2026)",
        "identifier": "10.1051/epjn/2025068",
        "error_budget": "physical nuclear-data sensitivity by exact perturbation theory",
        "mechanism": "PIFP computes perturbed-system adjoint flux in one forward run for exact k-eigenvalue change.",
        "single_calc_or_efficiency": "a single forward run of the unperturbed system replaces direct perturbation's one run per perturbed case; 15.1x speedup on the 28-case boron sweep",
        "degradation_regime": "the correlated-sampling estimate develops large or unbounded variance for large density perturbations",
        "headline_pcm": "PLUS7 boron EP error 6 pcm; first-order methods err by thousands of pcm.",
    },
]


def _evidence() -> dict:
    return {
        "paper1_governing_relation": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 3.1, Equation (2)",
            "claim": "EMC rests on splitting the total variance of a Monte Carlo output into a statistical part and a nuclear-data part, then subtracting the statistical part to obtain the nuclear-data uncertainty in a single calculation.",
            "value": "sigma_total^2 = sigma_stat^2 + sigma_ND^2 (Eq. 2); sigma_stat scales as 1/sqrt(N)",
        },
        "paper1_estimator": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 3.2, Equations (3) to (8)",
            "claim": "EMC runs one Monte Carlo simulation in which each batch carries a different random nuclear-data sample, estimating inner-loop (aleatoric) and outer-loop (epistemic) moments to reconstruct the output distribution.",
            "value": "<sigma_Z^2> defines the nuclear-data variance (Eq. 6); <Sigma_Y>/N the statistical part (Eq. 7-8)",
        },
        "paper1_headline_uncertainty": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 6.1, Table 4",
            "claim": "On the analytic benchmark EMC reproduces the nuclear-data uncertainty from TMC, dominated by the average neutron multiplicity.",
            "value": "EMC sigma_ND: nubar 330.5 pcm, chi 90.89 pcm, 239Pu density 92.54 pcm, combined 351.9 pcm",
        },
        "paper1_consistency_check": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 6.1.5, Equation (11)",
            "claim": "Summing the individually propagated nuclear-data uncertainties in quadrature reproduces the combined value to within a small discrepancy, confirming independence of the uncertainty sources.",
            "value": "3.14 pcm residual from rounded Table 4 inputs; paper rounds the quadrature check to about 3.5 pcm",
        },
        "paper1_degradation_regime": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 6.2.5 with Table 7",
            "claim": "For a 1% density perturbation the fission source is no longer converged, so EMC shows significant discrepancies against TMC even in the total uncertainty.",
            "value": "EMC combined sigma_ND 363.5 pcm vs TMC 426.7 pcm at sigma=0.01 (source not reconverged)",
        },
        "paper1_cost": {
            "source": "Biot, Ducru, Sobes, Lewis, Forget (2025), 10.1051/epjn/2025052",
            "locator": "Section 6.2.4 with Table 6",
            "claim": "Fast TMC can obtain nuclear-data uncertainties about twice as fast as EMC once the inactive cycles of EMC are accounted for, although EMC reduces particle counts by one to two orders of magnitude.",
            "value": "spherical combined times: TMC 223 min, fast TMC 22 min, EMC 20 inactive + 8 active min",
        },
        "paper2_headline_error": {
            "source": "Hashemi, Macian-Juan, Ohlerich (2026), 10.1038/s41598-026-35227-9",
            "locator": "Section Results, Table 5",
            "claim": "Replacing the full library with the 23-nuclide ML-thinned library shifts the VVER-1000 multiplication factor by only tens of pcm over a one-year depletion; this is a numerical data-representation error, not a physical uncertainty.",
            "value": "VVER-1000 |dk| mean 29.21 pcm, 95th 55.36 pcm, max 96.79 pcm at day 12, EOC 11.12 pcm",
        },
        "paper2_efficiency": {
            "source": "Hashemi, Macian-Juan, Ohlerich (2026), 10.1038/s41598-026-35227-9",
            "locator": "Section Results, Table 4",
            "claim": "The compressed pointwise data speed up full-core depletion while reducing or barely changing peak memory.",
            "value": "speed-up 1.217x (EPR, 17.81% wall-time reduction) and 1.741x (VVER-1000, 42.5%)",
        },
        "paper2_method_scope": {
            "source": "Hashemi, Macian-Juan, Ohlerich (2026), 10.1038/s41598-026-35227-9",
            "locator": "Section Amount of reduction with Table 1",
            "claim": "Adaptive resampling retains roughly 10-50 percent of the original pointwise energy-grid points per nuclide for the 23-nuclide set while preserving thresholds and resonance structure.",
            "value": "23 nuclides, ~6000 retained energies per nuclide; e.g. 237Np 120834 -> 6000 (5.0% retained)",
        },
        "paper3_governing_equation": {
            "source": "Jo, Lee (2026), 10.1051/epjn/2025068",
            "locator": "Section 2.1 to 2.2, Equation (7) and Equation (18)",
            "claim": "The exact k-eigenvalue change is the inner product of the perturbed-system adjoint flux with the perturbed operator times the source; PIFP supplies that perturbed adjoint flux from one forward run.",
            "value": "Delta k / k2 = <phi2*, lambda1 Delta H S1> / <phi2*, lambda1 (H1 + Delta H) S1>",
        },
        "paper3_accuracy_result": {
            "source": "Jo, Lee (2026), 10.1051/epjn/2025068",
            "locator": "Section 3.3 with Figure 6",
            "claim": "On the PLUS7 soluble-boron sweep the exact-perturbation method stays accurate to a few pcm even at 5000 ppm, whereas first-order methods are off by thousands to tens of thousands of pcm; differential operator sampling (DOS) is the worst at -22015 pcm and even adjoint-weighted AWP(DOS) is -2246 pcm.",
            "value": "EP error 6 pcm at 5000 ppm (max 14); DOS -22015 pcm, AWP(DOS) -2246 pcm, AWP(CS) 9481 pcm",
        },
        "paper3_cost": {
            "source": "Jo, Lee (2026), 10.1051/epjn/2025068",
            "locator": "Section 3.3",
            "claim": "The exact-perturbation method needs a single forward run where direct perturbation needs one base run plus one per perturbed case, giving a large speed-up.",
            "value": "15.1x speed-up over direct perturbation on the 28-case boron sweep (0.50 vs 7.54 h); 31.7x on the larger 240-case multi-parameter study",
        },
    }


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

def _figure_methodology_comparison(path: Path) -> None:
    columns = [
        "Error budget",
        "Mechanism",
        "Single-calc /\nefficiency claim",
        "Degradation\nregime",
        "Benchmark",
        "Headline\nmagnitude",
    ]
    rows = [
        [
            "physical ND\nuncertainty\n(sampling)\nBiot+ 2025",
            "Embedded MC:\nsubtract statistical\nfrom total variance\nin one run",
            "1 run, reduced\nparticles vs TMC's\nrun-per-sample\n(~100x fewer)",
            "large density\nperturbation\n(source not\nreconverged)",
            "analytic +\nspherical\nbenchmarks",
            "sigma_ND ~352\n/ 431 pcm",
        ],
        [
            "numerical data-\nrepresentation\nerror\nHashemi+ 2026",
            "ML grid thinning\nof 23 nuclides to\n10-50% (OpenMC\nHDF5)",
            "compressed data:\n1.22x-1.74x faster,\nno extra UQ run",
            "thinning strong\nabsorbers / coolant\nboron; WMP\nre-enabled",
            "EPR + VVER-1000\nfull-core\ndepletion",
            "|dk| mean 29 /\nmax 97 pcm",
        ],
        [
            "physical ND\nsensitivity\n(perturbation)\nJo & Lee 2026",
            "PIFP: perturbed-\nsystem adjoint flux\nfrom one forward\nrun (exact PT)",
            "1 forward run vs\ndirect run-per-case\n(~15.1x boron sweep)",
            "large density\nperturbation:\nunbounded CS\nvariance",
            "2-group, Godiva,\nPLUS7 assembly",
            "EP 6 pcm vs\nfirst-order\n~10^4 pcm",
        ],
    ]
    fig, ax = plt.subplots(figsize=(19, 6.4))
    ax.axis("off")
    ax.set_title(
        "The nuclear-data error budget in Monte Carlo neutron transport",
        fontsize=15, fontweight="bold", pad=16,
    )
    table = ax.table(cellText=rows, colLabels=columns, cellLoc="left", loc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(9)
    table.scale(1.0, 3.6)
    # Blue: physical-uncertainty methods; orange: numerical-representation method.
    budget_color = {0: "#dbe9f6", 1: "#f6e6db", 2: "#dbe9f6"}
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#888888")
        if r == 0:
            cell.set_facecolor("#34495e")
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor(budget_color[r - 1])
    fig.text(0.013, 0.05, "Blue: physical nuclear-data uncertainty   Orange: numerical data-representation error",
             fontsize=9, style="italic")
    fig.tight_layout()
    fig.savefig(path, dpi=100, bbox_inches="tight")
    plt.close(fig)


def _figure_error_budget_map(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(16, 9))
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 9)
    ax.axis("off")
    ax.set_title("Error-budget map: physical uncertainty vs numerical representation",
                 fontsize=16, fontweight="bold")

    def box(x, y, w, h, text, fc):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.08",
                                    fc=fc, ec="#333333", lw=1.5))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=10)

    # Group A: physical nuclear-data uncertainty (two routes)
    ax.text(4.0, 8.4, "PHYSICAL nuclear-data uncertainty", ha="center",
            fontsize=12, fontweight="bold", color="#1f4e79")
    box(0.5, 6.2, 3.4, 1.6,
        "Sampling route\nEmbedded MC\n(Biot et al., 2025)\nsigma_ND ~352 pcm", "#dbe9f6")
    box(4.2, 6.2, 3.4, 1.6,
        "Perturbation route\nPIFP exact PT\n(Jo and Lee, 2026)\nEP error 6 pcm", "#dbe9f6")

    # Group B: numerical representation error
    ax.text(12.5, 8.4, "NUMERICAL representation error", ha="center",
            fontsize=12, fontweight="bold", color="#8a4b1f")
    box(10.8, 6.2, 3.9, 1.6,
        "ML grid thinning\n(Hashemi et al., 2026)\n|dk| ~29 pcm (mean)", "#f6e6db")

    # Domination contrast (cross-group): physical >> representation
    ax.add_patch(FancyArrowPatch((7.6, 7.0), (10.8, 7.0), arrowstyle="<->", lw=2.2,
                                 color="#c0392b", linestyle="--"))
    ax.text(8.0, 4.55,
            "CONTRAST 1 - magnitude:\nphysical sigma_ND ~352 pcm  vs  representation ~29 pcm\n(physical dominates by ~12x)",
            ha="center", fontsize=9.5, color="#c0392b", fontweight="bold",
            bbox=dict(boxstyle="round", fc="#fdecea", ec="#c0392b"))

    # Within physical group: sampling vs perturbation degradation contrast
    ax.add_patch(FancyArrowPatch((2.2, 6.2), (5.9, 6.2), arrowstyle="<->", lw=2.2,
                                 color="#c0392b", linestyle="--",
                                 connectionstyle="arc3,rad=-0.3"))
    ax.text(4.0, 2.7,
            "CONTRAST 2 - regime / cost:\nEMC degrades for large density (source not reconverged);\nPIFP exact PT beats worst first-order (DOS) by ~3700x but its CS variance\ndiverges for large density. EMC ~2x slower than fast TMC; PIFP ~15.1x vs direct (boron sweep).",
            ha="center", fontsize=9, color="#c0392b", fontweight="bold",
            bbox=dict(boxstyle="round", fc="#fdecea", ec="#c0392b"))

    ax.text(8.0, 0.6,
            "Blue: physical nuclear-data uncertainty    Orange: numerical representation error    Dashed red: cross-paper contrast",
            ha="center", fontsize=9, style="italic")
    fig.savefig(path, dpi=100, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _report(metrics: dict, evidence: dict) -> str:
    phys_rep = metrics["nd_uncertainty_to_keff_shift_ratio"]
    exact_fo = metrics["exact_to_firstorder_perturbation_error_ratio"]
    ev_rows = "\n".join(
        f"| `{k}` | {v['source'].split(',')[0]} | {v['locator']} | {v['value']} |"
        for k, v in evidence.items()
    )
    return f"""# The Nuclear-Data Error Budget in Monte Carlo Neutron Transport: A Synthesis

## Scope

A Monte Carlo neutron-transport result carries several distinct error budgets, and the
2025-2026 literature attacks them by very different machinery. Two are *physical*
uncertainties in the evaluated nuclear data (cross sections, neutron multiplicity, fission
spectra), propagated either by stochastic sampling of perturbed data libraries
(Rochman et al., 2009) or by perturbation and sensitivity theory. A third is a *numerical*
error: the bias introduced by how the pointwise data are represented or compressed before
transport. These budgets are routinely conflated or reported in incompatible ways, and no
single paper places them on a common footing. This synthesis covers mid-2025 to 2026 for
Monte Carlo neutron transport and integrates three sources: a sampling method, Embedded
Monte Carlo (Biot et al., 2025); a data-representation study using machine-learned thinned
cross sections (Hashemi et al., 2026); and an exact-perturbation method (Jo and Lee, 2026).

All three start from the same evaluated libraries (Brown et al., 2018) processed into
pointwise form (MacFarlane and Kahler, 2010), so they share a common input and differ only
in what they do downstream: perturb the data values, compress the data representation, or
propagate a sensitivity. That shared starting point is what makes a unified error-budget
view possible at all, and is why their incompatible reporting conventions, some in pcm of
$k$, some in relative variance, some in wall-clock factors, are worth reconciling rather
than merely listing. The benchmarks differ too: an analytic transport benchmark with known
flux and eigenvalue solutions (Sobes et al., 2021), a bare fast-metal sphere, and full-core
depletion models, which is itself a confound the synthesis must hold fixed when comparing
magnitudes across the three.

## Methods Across Sources

The three methods are read along four axes: (i) which error budget each one characterizes,
(ii) the mechanism it uses, (iii) the regime in which it degrades, and (iv) its cost
relative to a brute-force or reference baseline. Two of the methods quantify the *physical*
uncertainty of the data: Embedded Monte Carlo by stochastic sampling, descended from Total
Monte Carlo (Rochman et al., 2009), and the exact-perturbation method by adjoint-weighted
sensitivity, descended from the iterated-fission-probability technique (Nagaya and Mori,
2005). The third quantifies
a *numerical* error from compressing the pointwise library, building on adaptive cross-
section resampling and the OpenMC transport code (Romano et al., 2015). Holding these three
against one another exposes a structure none of them states on its own: two of the budgets
are physical and directly comparable, the third is numerical and must not be compared
like-for-like, and on a common pcm scale the physical budget dwarfs the numerical one.

## Findings

### Three error budgets and their mechanisms

Embedded Monte Carlo (EMC) folds nuclear-data uncertainty into a single transport
calculation by separating the statistical from the total variance,

$$\\sigma_{{\\mathrm{{total}}}}^2 = \\sigma_{{\\mathrm{{stat}}}}^2 + \\sigma_{{\\mathrm{{ND}}}}^2 ,$$

and subtracting the statistical part (which scales as $1/\\sqrt{{N}}$) from the total
(Biot et al., 2025, Eq. 2). Each batch carries a different random nuclear-data sample, so
the spread of batch means estimates $\\sigma_{{\\mathrm{{ND}}}}$ directly, in contrast to Total
Monte Carlo which runs one full transport solve per random sample. The estimator that makes
the single-run subtraction unbiased separates an inner-loop (aleatoric) history variance
from the outer-loop (epistemic) spread across data samples, and crucially normalizes the
statistical term by the number of neutron *histories*, not by the number of batches as in
Total Monte Carlo (Biot et al., 2025, Sec. 3.2). That history-count normalization is the
specific feature that lets one run with one to two orders of magnitude fewer particles
recover the same nuclear-data uncertainty TMC obtains from many full solves. The exact-perturbation
method holds the data fixed in a single forward run and instead propagates a sensitivity:
it computes the adjoint flux of the *perturbed* system and forms the exact $k$-eigenvalue
change

$$\\frac{{\\Delta k}}{{k_2}} = \\frac{{\\langle \\phi_2^{{*}},\\, \\lambda_1 \\Delta H\\, S_1\\rangle}}{{\\langle \\phi_2^{{*}},\\, \\lambda_1 (H_1 + \\Delta H)\\, S_1\\rangle}}$$

(Jo and Lee, 2026, Eq. 7). Both of these characterize the *physical* uncertainty or
sensitivity of the evaluated data. The third method characterizes a different budget
entirely: Hashemi et al. (2026) measure the *numerical* error introduced when the pointwise
energy grid of 23 nuclides is thinned to 10-50% of its points and written back to OpenMC,
defining the representation error in per-cent-mille as

$$|\\Delta k|_{{\\mathrm{{pcm}}}}(t) = 10^5\\,\\bigl|k_{{\\mathrm{{reduced}}}}(t) - k_{{\\mathrm{{original}}}}(t)\\bigr| .$$

This is not an uncertainty on the data values; it is a bias from how the data are stored.
Comparing it like-for-like against $\\sigma_{{\\mathrm{{ND}}}}$ would be a category error.

### Sampling versus perturbation for the physical uncertainty

The two physical-uncertainty methods both reach their result from far fewer full transport
solves than the brute force, but by opposite routes, and they break down in different
regimes. EMC needs a single run (with the particle count reduced by one to two orders of
magnitude relative to Total Monte Carlo), but it relies on the fission source being
converged for the unperturbed data; for a 1% perturbation of the $^{{239}}$Pu density the
source is no longer converged and EMC underestimates the uncertainty, showing significant
discrepancies against Total Monte Carlo even in the total variance (Biot et al., 2025,
Table 7). The exact-perturbation method needs a single forward run and is precise exactly
where first-order methods fail: on the PLUS7 soluble-boron sweep its error is 6 pcm at
5000 ppm, against thousands to tens of thousands of pcm for the first-order methods
(Jo and Lee, 2026, Fig. 6). The reason is specific: the first-order methods assume the
perturbed fission-source change $\\Delta S$ is negligible and drop it (Jo and Lee, 2026,
Sec. 2.1, Eq. 4), whereas the exact method retains $\\Delta S$ through the perturbed-system
adjoint flux (Eq. 7, the Nagaya and Mori (2005) perturbed-source effect); for a global
absorber like soluble boron $\\Delta S$ is large, so the dropped term dominates. The
first-order family itself fails by two *different* mechanisms, not two accuracy tiers:
differential operator sampling (DOS) expands the perturbed kernels in a truncated Taylor
series (Sec. 2.2), so it carries a truncation *bias*, while correlated sampling (CS) scores
the exact perturbed-to-unperturbed kernel ratio with no truncation but develops a large or
unbounded *variance* as the perturbation grows (Sec. 2.2). The errors at 5000 ppm are
method-dependent accordingly: the worst is DOS at $-22015$ pcm, while even adjoint-weighted
perturbation AWP(DOS) is off by $-2246$ pcm and AWP(CS) by $9481$ pcm. The exact
method uses the perturbed adjoint and the exact kernel ratio, so it removes the source-term
bias - but inherits CS's vulnerability: its correlated-sampling estimate develops large or
unbounded variance for large density perturbations (Jo and Lee, 2026, Sec. 3.2), the same
regime that defeats EMC. The
first-order-versus-exact gap is stark: the worst first-order error (DOS) of $22015$ pcm
against the exact $6$ pcm is a factor of $22015/6 = {exact_fo:.0f}$, which is the
quantitative case for the exact treatment.

### Common scale, dominant error, and cost

Placed on a common pcm scale, the three budgets are not comparable in size. The physical
nuclear-data uncertainty is *hundreds* of pcm: EMC reports a combined
$\\sigma_{{\\mathrm{{ND}}}}$ of $351.9$ pcm on the analytic benchmark, dominated by the average
neutron multiplicity at $330.5$ pcm, and $431.2$ pcm on the spherical benchmark
(Biot et al., 2025, Tables 4-5); the exact-perturbation work confirms that physical
perturbations move $k$ by hundreds to thousands of pcm (Jo and Lee, 2026). The numerical
representation error is only *tens* of pcm: the ML-thinned library shifts the VVER-1000
$k_{{\\mathrm{{eff}}}}$ by a mean of $29.21$ pcm and at most $96.79$ pcm over a full year
(Hashemi et al., 2026, Table 5). Before comparing the two budgets it is worth checking the
internal consistency of the physical one: the combined $\\sigma_{{\\mathrm{{ND}}}}$ should be
the quadrature sum of its independent contributions (multiplicity, fission spectrum, and
$^{{239}}$Pu density), and indeed

$$\\sqrt{{330.5^2 + 90.89^2 + 92.54^2}} = \\sqrt{{126055}} = 355.0\\ \\mathrm{{pcm}} ,$$

which differs from the directly computed combined value of $351.9$ pcm by $3.14$ pcm from the rounded table inputs; the paper rounds this consistency check to about $3.5$ pcm (Biot et al., 2025, Eq. 11), confirming the sources are independent. Placing the physical
budget against the numerical one, the derived ratio

$$\\frac{{\\sigma_{{\\mathrm{{ND}}}}^{{\\mathrm{{combined}}}}}}{{\\overline{{|\\Delta k|}}_{{\\mathrm{{repr}}}}}} = \\frac{{351.9}}{{29.21}} = {phys_rep:.1f}$$

shows the physical budget dominates the representation budget by about an order of
magnitude. This ratio must be read with care, for three independent reasons. First, it is
not a same-system comparison: the $351.9$ pcm is EMC's uncertainty on a simple
analytic/spherical $^{{239}}$Pu benchmark (a single homogeneous medium or bare sphere),
whereas the $29.21$ pcm is a full-core VVER-1000 depletion result; the true full-core
physical $\\sigma_{{\\mathrm{{ND}}}}$, aggregating many more uncertain nuclides over a
heterogeneous core, is not measured by any of the three papers and would plausibly be
larger still. Second, the numerator and denominator are different *statistics*: $351.9$ pcm
is an RMS standard deviation (a zero-mean random spread), whereas Hashemi's $29.21$ pcm is a
mean of $|\\Delta k|$ (a positive, deterministic library-to-library difference), so the
quotient is pcm/pcm only nominally and is not a like-for-like ratio of comparable
quantities. Third, the numerator is itself incomplete: the analytic-benchmark
$\\sigma_{{\\mathrm{{ND}}}}$ omits resonance-parameter (MF32) covariance and uses a
non-physical fission spectrum because the real PFNS contribution was too small to propagate
(Biot et al., 2025, Sec. 4.5, Sec. 5), so it is a floor, not a complete physical
uncertainty. Taken together, the order-of-magnitude dominance is a defensible qualitative
ordering, not a precise quantitative figure.

A subtler point governs how these budgets should be *combined* rather than ranked, and the
two combinations in this section are not the same operation. The three EMC contributions
($\\bar\\nu$, $\\chi$, $^{{239}}$Pu density) are independent random uncertainties, which is
exactly why they add in quadrature to recover $355$ pcm above. The representation error is
a different kind of quantity: it is a deterministic, signed library-to-library shift under
identical conditions (Hashemi et al. report the mean of $|\\Delta k|$ between the full and
thinned libraries), i.e. a systematic *bias*, not a random standard deviation. A bias and a
random uncertainty do not combine in quadrature; quadrature is only valid for independent
random errors. Combining the representation error with $\\sigma_{{\\mathrm{{ND}}}}$ as
$\\sqrt{{351.9^2 + 29.21^2}} = 353.1$ pcm would therefore be a category error. The
metrologically correct statement corrects the central value for the bias and carries only
the genuine random uncertainty as the error bar,

$$k_{{\\mathrm{{best}}}} = k_{{\\mathrm{{reduced}}}} - 29.21\\ \\mathrm{{pcm}} \\;\\pm\\; \\sqrt{{\\sigma_{{\\mathrm{{stat}}}}^2 + \\sigma_{{\\mathrm{{ND}}}}^2}} ,$$

with $\\sigma_{{\\mathrm{{ND}}}} \\approx 352$ pcm dominating the band. So the same arithmetic
operation (root-sum-square) is correct for the EMC internal contributions and wrong for the
bias-plus-uncertainty combination; which one applies is set by whether the terms are
independent randoms or a systematic shift. With that caveat, in a realistic full-core
analysis the evaluated-data uncertainty, not the storage scheme, sets the error bar. The
cost structures differ accordingly and must be stated against named baselines. For the
spherical combined case in EMC, the standard TMC baseline takes $223$ min, fast TMC takes
$22$ min, and EMC takes $20+8=28$ min if inactive and active cycles are both counted
(Biot et al., 2025, Table 6), so

$$\\mathrm{{TMC/EMC}}=\\frac{{223}}{{20+8}}=7.96,\\qquad \\mathrm{{EMC/fast\\ TMC}}=\\frac{{20+8}}{{22}}=1.27.$$

Thus EMC is far cheaper than standard TMC but still slower than the fast-TMC reference for
this benchmark. For the ML-compressed library, the wall-time speed-ups are explicitly the
original-library time divided by the reduced-library time:

$$\\mathrm{{EPR}}=\\frac{{65859}}{{54127}}=1.217,\\qquad \\mathrm{{VVER}}=\\frac{{55515}}{{31907}}=1.741$$

(Hashemi et al., 2026, Table 4). For the PLUS7 boron sweep, direct perturbation uses a
base case plus $28$ perturbed cases and takes $7.54$ h, whereas EPP/PIFP needs one
unperturbed run of $0.50$ h, so

$$\\mathrm{{DP/EPP}}=\\frac{{7.54}}{{0.50}}=15.08\\approx 15.1$$

(Jo and Lee, 2026, Sec. 3.3). The data-thinning approach is not an uncertainty method at
all, but its speed-up is a genuine transport-throughput gain.

### Evidence audit

| key | source | locator | value |
|---|---|---|---|
{ev_rows}

## Disagreements

The central disagreement is regime-dependent reliability of the two physical-uncertainty
routes (cross-source question 2). EMC and the exact-perturbation method both promise a
single-calculation answer, yet they fail in the same place - a large material-density
perturbation - for different reasons: EMC because the fission source is not reconverged for
the perturbed data (Biot et al., 2025, Table 7), the perturbation method because its
correlated-sampling variance becomes unbounded (Jo and Lee, 2026, Sec. 3.2). The
consequence is the load-bearing synthesis point: because the two physical-uncertainty
routes fail in the *same* regime rather than complementary ones, they do not cover each
other's blind spot. A practitioner facing a large density or composition change cannot
rescue the calculation by switching from EMC to exact perturbation (or back); both routes
are unreliable there, and neither is a fallback for the other. For a strong
localized perturbation such as soluble boron they diverge sharply in the opposite direction:
the exact-perturbation method is accurate to a few pcm while first-order methods are off by
thousands to tens of thousands of pcm (worst for differential operator sampling). A second,
framing-level disagreement is that the data-thinning
study reports its $k$ shift in the same pcm currency as the uncertainty studies, inviting a
direct comparison that is in fact a category error - one is a physical uncertainty, the
other a numerical bias - which the common-scale analysis above resolves by showing the
physical budget is roughly $12\\times$ larger.

## Gaps

First, neither physical-uncertainty method is reliable for large perturbations: EMC needs a
source-reconvergence step it does not yet implement, and the perturbation method needs a
variance-control scheme for its correlated-sampling estimate (Biot et al., 2025;
Jo and Lee, 2026). Second, the data-representation study (Hashemi et al., 2026) thins only
23 nuclides and explicitly excludes strong absorbers and coolant boron - precisely the
reactivity-controlling nuclides. This exclusion is what keeps the representation error in
the tens of pcm and underwrites the physical-dominates conclusion above; extending the
thinning to those strong absorbers could raise the representation error to rival or exceed
the physical nuclear-data uncertainty, reversing the dominance for the very nuclides that
matter most. Third, no
paper places the physical-uncertainty and representation-error budgets in a single
calculation, so a practitioner cannot yet read off, from one run, how much of a reported
$k$ error is evaluated-data uncertainty versus numerical storage bias.

## Future Work

A unified workflow would propagate the physical nuclear-data uncertainty (by EMC or exact
perturbation, chosen by perturbation magnitude) on top of a compressed library
(Hashemi et al., 2026), reporting the representation bias and the physical uncertainty
separately so the dominant term is visible. Because both budgets ultimately trace to the
same evaluated covariances (Brown et al., 2018), a single run that tags each contribution
to its originating nuclide and reaction would let an analyst see at a glance whether a
reported $k$ error is dominated by evaluated-data uncertainty or by storage bias, rather
than inferring it from separate studies. Closing the large-perturbation gap - source
reconvergence for EMC, variance control for the correlated-sampling perturbation estimate
(Rochman et al., 2011) - would let either method serve a density or boron search where it
currently fails, and would remove the one regime in which the two physical routes share a
blind spot. Extending the ML thinning to the strong absorbers it currently excludes, with
the representation error re-checked against the physical uncertainty established here, would
test whether the order-of-magnitude separation survives for the reactivity-controlling
nuclides; if it does not, the thinning tolerance would have to be tightened for exactly
those nuclides, trading some of the $1.22$-$1.74\\times$ speed-up (Hashemi et al., 2026) for
fidelity where it matters most. Finally, cross-validating the exact-perturbation $k$
sensitivities against an independent EMC sampling run on the same benchmark would test
whether the perturbation and sampling routes agree in the regime where both are valid, a
check no current paper performs.

## References

- Biot, G., Ducru, P., Sobes, V., Lewis, A., Forget, B. (2025). *Extending Embedded Monte Carlo as a novel method for nuclear data uncertainty quantification.* EPJ Nuclear Sciences and Technologies 11, 63. doi:10.1051/epjn/2025052.
- Hashemi, A., Macian-Juan, R., Ohlerich, M. (2026). *Evaluating machine learned nuclear data precision in full core nuclear reactor Monte Carlo neutronics and computational efficiency analyses.* Scientific Reports 16, 1314. doi:10.1038/s41598-026-35227-9.
- Jo, Y., Lee, D. (2026). *Development of an adjoint flux calculation technique for exact perturbation theory in Monte Carlo transport.* EPJ Nuclear Sciences and Technologies 12, 4. doi:10.1051/epjn/2025068.
- Rochman, D., Koning, A. J., van der Marck, S. C. (2009). *Uncertainty propagation for criticality safety benchmarks using random nuclear data libraries.* Annals of Nuclear Energy 36, 810.
- Rochman, D., Koning, A. J., Sciolla, C. M. (2011). *Perturbation and Monte Carlo methods for uncertainty propagation in reactor physics calculations.* Annals of Nuclear Energy 38, 942.
- Sobes, V., et al. (2021). *An analytic benchmark for Neutron Boltzmann transport with downscattering - Part I: Flux and eigenvalue solutions.* Nuclear Science and Engineering 195, 795.
- Brown, D., et al. (2018). *ENDF/B-VIII.0: The 8th major release of the nuclear reaction data library.* Nuclear Data Sheets 148, 1.
- Romano, P. K., et al. (2015). *OpenMC: A state-of-the-art Monte Carlo code for research and development.* Annals of Nuclear Energy 82, 90.
- Nagaya, Y., Mori, T. (2005). *Impact of Perturbed Fission Source on the Effective Multiplication Factor in Monte Carlo Perturbation Calculations.* Journal of Nuclear Science and Technology 42(5), 428-441.
- MacFarlane, R., Kahler, A. (2010). *Methods for processing ENDF/B-VII with NJOY.* Nuclear Data Sheets 111, 2739.
"""


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "figures").mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "code").mkdir(parents=True, exist_ok=True)

    metrics = _derive_computed_metrics()
    _validate(metrics)
    evidence = _evidence()

    answer = {"papers": PAPERS, "computed_metrics": metrics, "evidence": evidence}
    (OUTPUT_DIR / "answer.json").write_text(json.dumps(answer, indent=2))
    (OUTPUT_DIR / "report.md").write_text(_report(metrics, evidence))

    _figure_methodology_comparison(OUTPUT_DIR / "figures" / "methodology_comparison.png")
    _figure_error_budget_map(OUTPUT_DIR / "figures" / "error_budget_map.png")

    shutil.copyfile(Path(__file__).resolve(), OUTPUT_DIR / "code" / "generate_synthesis.py")
    print(f"Wrote deliverables to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
