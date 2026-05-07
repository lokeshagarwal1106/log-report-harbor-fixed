#!/usr/bin/env python3
"""Reference solution for DATASCI-CODE-2026-019 — DeepSeek MoE Evolution Synthesis.

Pipeline (deterministic, no network):
  1. Validate that the three anchor PDFs are mounted at /home/agent/data/.
  2. Render `figures/methodology_comparison.png` (3-row table-as-figure with 10 design axes).
  3. Render `figures/finding_map.png` (bipartite-style inheritance diagram with disagreements visually flagged).
  4. Write `answer.json` with locked paper, hyperparameter, computed-metric,
     and evidence-locator fields.
  5. Write `report.md` (>= 2500 words, six required sections + ## References, >= 10 author-year citations).
  6. Copy the source code to `/home/agent/results/code/solve.py` for downstream programmatic checks.

The expert extraction is hardcoded: the agent never sees this file, and the goal of the
oracle run is to produce the canonical answer.json that the agent's output is compared
against. PDF text extraction is intentionally not performed at runtime so the build
remains lean and fully deterministic.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

OUT = Path("/home/agent/results")
DATA_DIR = Path("/home/agent/data")

EXPECTED_PDFS = (
    "2405.04434v5.pdf",
    "2412.19437v2.pdf",
    "2026-04-24_DeepSeek_V4.pdf",
)

# ---------------------------------------------------------------------------
# Hyperparameters that are NOT in any paper's abstract — buried in the
# per-paper configuration sections. Forces the agent to actually read those
# sections rather than just recall headline numbers.
# Sources:
#   - v2_kv_compression_dim_d_c       : V2 §2.1 (MLA: "d_c = 512")
#   - v2_expert_balance_alpha_2       : V2 §2.2.2 (alpha_2 = 0.05)
#   - v3_bias_update_rate_gamma       : V3 §2.1.2 (gamma = 1e-3 first stage)
#   - v4_attention_branch1_compression_rate_m       : V4 §6 V4-Pro hyper-parameters (m = 4)
#   - v4_attention_branch2_compression_rate_m_prime : V4 §6 V4-Pro hyper-parameters (m' = 128)
#   - v4_residual_projection_iterations_t_max       : V4 §6 V4-Pro hyper-parameters (t_max = 20)
# ---------------------------------------------------------------------------

HYPERPARAMETERS: dict = {
    "v2_kv_compression_dim_d_c": 512,
    "v2_expert_balance_alpha_2": 0.05,
    "v3_bias_update_rate_gamma": 0.001,
    "v4_attention_branch1_compression_rate_m": 4,
    "v4_attention_branch2_compression_rate_m_prime": 128,
    "v4_residual_projection_iterations_t_max": 20,
}

COMPUTED_METRICS: dict = {
    "v3_to_v4_total_param_growth_ratio": 1600 / 671,
    "v3_to_v4_active_param_growth_ratio": 49 / 37,
    "v4_pro_flops_ratio_vs_v3_2_at_1m": 0.27,
    "v4_pro_kv_cache_ratio_vs_v3_2_at_1m": 0.10,
    "v4_pro_kv_cache_non_rope_fp8_bytes": 448,
    "v4_pro_kv_cache_rope_bf16_bytes": 128,
    "v4_pro_kv_cache_bytes_per_entry": 576,
    "v4_pro_branch1_entries_per_1m_tokens": 250000,
    "v4_pro_branch2_entries_per_1m_tokens": 7812.5,
    "v3_attention_bf16_bytes_per_entry": 1152,
}


PAPERS: list[dict] = [
    {
        "paper_id": "DeepSeek-V2",
        "year": 2024,
        "arxiv_id": "2405.04434",
        "total_params_b": 236,
        "active_params_b": 21,
        "moe_routed_experts": 160,
        "moe_shared_experts": 2,
        "moe_top_k": 6,
        "load_balancing": "Expert-, device-, and communication-balance auxiliary losses",
        "attention_design": "Multi-head Latent Attention (MLA), low-rank latent KV",
        "training_precision": "BF16",
        "context_length_k": 128,
    },
    {
        "paper_id": "DeepSeek-V3",
        "year": 2024,
        "arxiv_id": "2412.19437",
        "total_params_b": 671,
        "active_params_b": 37,
        "moe_routed_experts": 256,
        "moe_shared_experts": 1,
        "moe_top_k": 8,
        "load_balancing": "Auxiliary-loss-free bias routing + sequence-wise balance",
        "attention_design": "Multi-head Latent Attention (MLA), latent KV",
        "training_precision": "FP8 mixed precision",
        "context_length_k": 128,
    },
    {
        "paper_id": "DeepSeek-V4",
        "year": 2026,
        "arxiv_id": "huggingface:deepseek-ai/deepseek-v4",
        "total_params_b": 1600,
        "active_params_b": 49,
        "moe_routed_experts": 384,
        "moe_shared_experts": 1,
        "moe_top_k": 6,
        "load_balancing": "Auxiliary-loss-free bias routing + sequence-wise balance; node-limit removed",
        "attention_design": "Hybrid CSA + HCA + Sliding-Window Attention",
        "training_precision": "FP8 training; FP4 routed-expert weights",
        "context_length_k": 1024,
    },
]


EVIDENCE: dict = {
    "v2_mla_cache_formula": {
        "source": "DeepSeek-V2 arXiv:2405.04434",
        "locator": "Section 2.1.2",
        "claim": "MLA jointly compresses keys and values into a low-rank latent KV cache.",
        "value": "d_c=512, d_h^R=64, cache stores (d_c + d_h^R) elements per token",
    },
    "v2_balance_loss_weights": {
        "source": "DeepSeek-V2 arXiv:2405.04434",
        "locator": "Section 3.1.2",
        "claim": "V2 uses device-limited routing and three auxiliary balance losses.",
        "value": "M=3, alpha_1=0.003, alpha_2=0.05, alpha_3=0.02",
    },
    "v3_bias_update_schedule": {
        "source": "DeepSeek-V3 arXiv:2412.19437",
        "locator": "Section 4.2",
        "claim": "V3 uses node-limited routing and an auxiliary-loss-free bias update schedule.",
        "value": "M=4, gamma=0.001 for first 14.3T tokens, gamma=0.0 for remaining 500B tokens",
    },
    "v3_sequence_wise_loss": {
        "source": "DeepSeek-V3 arXiv:2412.19437",
        "locator": "Section 2.1.2",
        "claim": "V3 keeps a complementary sequence-wise balance loss to avoid extreme imbalance within a single sequence.",
        "value": "alpha=0.0001 for sequence-wise balance loss on each single sequence",
    },
    "v4_routing_activation_and_regularizer": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Sections 2.1 and 4.2.2",
        "claim": "V4 changes the affinity activation from Sigmoid to Sqrt(Softplus), keeps bias update, and keeps sequence-wise regularization.",
        "value": "Sqrt(Softplus) replaces Sigmoid; bias update speed=0.001; sequence-wise loss weight=0.0001",
    },
    "v4_attention_compression_rates": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Section 4.2.1",
        "claim": "V4-Pro interleaves CSA and HCA with different sequence compression rates.",
        "value": "CSA m=4, HCA m'=128, attention top-k=1024, head dimension c=512, n_win=128",
    },
    "v4_mixed_kv_precision": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Sections 2.3.3 and 2.3.4",
        "claim": "V4 stores KV entries with mixed storage: RoPE dimensions stay high precision and remaining dimensions use FP8.",
        "value": "last 64 RoPE dimensions use BF16; remaining dimensions use FP8",
    },
    "v4_overlap_bound": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Section 3.1",
        "claim": "V4's fine-grained wave-based EP lets communication be hidden under computation.",
        "value": "6hd FLOPs and 3h bytes imply C/B <= 2d = 6144 FLOPs/Byte",
    },
    "v4_mhc_projection": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Section 2.2",
        "claim": "mHC projects the residual mapping to the Birkhoff polytope with Sinkhorn-Knopp and bounds the spectral norm.",
        "value": "B_l is doubly stochastic, t_max=20, spectral norm bounded by 1",
    },
    "v4_fp4_qat_scope": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Section 3.4",
        "claim": "FP4/MXFP4 QAT covers MoE expert weights and the CSA indexer QK path.",
        "value": "MoE expert weights and QK path in CSA use FP4; FP4-to-FP8 dequantization supports computation",
    },
    "v4_context_length_locator": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Figure 9",
        "claim": "MRCR reports the evaluated 1M-token context point.",
        "value": "1024K Input Tokens in MRCR is the 1M-token context locator",
    },
    "v4_training_length_schedule": {
        "source": "DeepSeek-V4 preview 2026",
        "locator": "Section 4.2.2",
        "claim": "V4-Pro extends training sequence length and introduces sparse attention during the schedule.",
        "value": "33T training tokens; sequence length schedule 4K -> 16K -> 64K -> 1M",
    },
}


# ----------------------------------------------------------------------------
# Input validation
# ----------------------------------------------------------------------------

def validate_inputs() -> None:
    """Raise ValueError if the expected three anchor PDFs are not mounted."""
    if not DATA_DIR.is_dir():
        raise ValueError(f"Expected data directory at {DATA_DIR}, none found.")
    missing = [name for name in EXPECTED_PDFS if not (DATA_DIR / name).is_file()]
    if missing:
        raise ValueError(
            "Missing required source PDFs at /home/agent/data/: " + ", ".join(missing)
        )


# ----------------------------------------------------------------------------
# Figure 1 — methodology comparison (table-as-figure)
# ----------------------------------------------------------------------------

def render_methodology_comparison(out_path: Path) -> None:
    """3-row x 10-column design-axis table; >= 1080p; no overlapping cell text.

    Long string fields use abbreviated, wrapped display strings so the cells
    fit at 9pt without overflow; the canonical full-length strings remain in
    answer.json.
    """
    headers = [
        "Release\nYear",
        "Total\nParams (B)",
        "Active\nParams (B)",
        "Attention",
        "MoE\nRouted",
        "MoE\nShared",
        "Top-k",
        "Load Balancing",
        "Training\nPrecision",
        "Context\n(K tokens)",
    ]
    row_labels = ["DeepSeek-V2", "DeepSeek-V3", "DeepSeek-V4-Pro"]

    # Display-friendly abbreviations for the wide string columns. The full
    # canonical strings live in answer.json; this is purely a figure concern.
    DISPLAY = {
        "DeepSeek-V2": {
            "attention": "MLA",
            "load_balancing": "Aux losses\n(expert/device/comm)",
            "training_precision": "BF16",
        },
        "DeepSeek-V3": {
            "attention": "MLA\n(unchanged from V2)",
            "load_balancing": "Aux-loss-free bias\n+ seq-wise loss",
            "training_precision": "FP8 mixed\nprecision",
        },
        "DeepSeek-V4": {
            "attention": "Hybrid\nCSA + HCA\n+ Sliding-Window",
            "load_balancing": "Aux-loss-free bias\n+ seq-wise balance\n(no node-limit)",
            "training_precision": "FP8 train\n+ FP4 expert QAT",
        },
    }

    rows = []
    for p in PAPERS:
        d = DISPLAY[p["paper_id"]]
        rows.append([
            str(p["year"]),
            str(p["total_params_b"]),
            str(p["active_params_b"]),
            d["attention"],
            str(p["moe_routed_experts"]),
            str(p["moe_shared_experts"]),
            str(p["moe_top_k"]),
            d["load_balancing"],
            d["training_precision"],
            str(p["context_length_k"]),
        ])

    fig, ax = plt.subplots(figsize=(22, 6.5))
    ax.axis("off")
    ax.set_title(
        "Design-Axis Comparison: DeepSeek-V2 vs V3 vs V4-Pro",
        fontsize=15,
        fontweight="bold",
        pad=12,
    )

    table = ax.table(
        cellText=rows,
        rowLabels=row_labels,
        colLabels=headers,
        cellLoc="center",
        rowLoc="center",
        loc="center",
        colWidths=[0.06, 0.07, 0.07, 0.13, 0.06, 0.06, 0.05, 0.16, 0.12, 0.06],
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9.5)
    table.scale(1.05, 3.4)

    header_color = "#1f3b73"
    rowlabel_color = "#3c5a99"
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor("#888")
        cell.PAD = 0.04
        if row == 0:
            cell.set_facecolor(header_color)
            cell.set_text_props(color="white", fontweight="bold")
            cell.set_height(cell.get_height() * 1.05)
        elif col == -1:
            cell.set_facecolor(rowlabel_color)
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor("#f5f7fb" if row % 2 == 1 else "white")

    # Highlight V4-Pro cells where the design axis flipped versus V3.
    # column indices (0-based) match the column order in `headers` above.
    flipped_v4_columns = [3, 4, 6, 7, 8, 9]  # Attention, Routed, Top-k, LoadBal, Precision, Context
    v4_row_index = 3  # row 0 = header, 1 = V2, 2 = V3, 3 = V4-Pro
    for col in flipped_v4_columns:
        cell = table[v4_row_index, col]
        cell.set_facecolor("#ffe9c7")
        cell.set_text_props(color="#7a3e00", fontweight="bold")

    fig.text(
        0.5,
        0.02,
        "Cells highlighted in amber mark design axes where DeepSeek-V4-Pro diverges from V3.",
        ha="center",
        fontsize=9.5,
        style="italic",
        color="#444",
    )
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# Figure 2 — cross-paper finding map
# ----------------------------------------------------------------------------

def render_finding_map(out_path: Path) -> None:
    """Three-column inheritance map; disagreements flagged with dashed red boxes.

    Layout: V2, V3, V4-Pro as three columns. Each column lists the mechanisms
    the paper uses, color-coded by status (introduced / inherited / replaced).
    Horizontal arrows between columns show inheritance; dashed red boxes mark
    cross-paper disagreements that the prompt's question 1 and question 2
    explicitly test.
    """
    fig, ax = plt.subplots(figsize=(15, 11))
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 12)
    ax.axis("off")
    ax.set_title(
        "DeepSeek MoE Evolution Map — Inheritance (solid) vs Disagreement (dashed red)",
        fontsize=14,
        fontweight="bold",
        pad=12,
    )

    # Column centers
    cx = {"V2": 2.0, "V3": 6.0, "V4": 10.0}
    anchor_y = 11.0
    box_w, box_h = 3.2, 0.85

    # Anchor headers
    headers = [
        ("DeepSeek-V2 (2024)\n236B / 21B act / 128K ctx", cx["V2"]),
        ("DeepSeek-V3 (2024)\n671B / 37B act / 128K ctx", cx["V3"]),
        ("DeepSeek-V4-Pro (2026)\n1.6T / 49B act / 1M ctx", cx["V4"]),
    ]
    for label, x in headers:
        ax.add_patch(
            mpatches.FancyBboxPatch(
                (x - box_w / 2, anchor_y - 0.55),
                box_w,
                1.05,
                boxstyle="round,pad=0.04",
                edgecolor="#1f3b73",
                facecolor="#dde6f7",
                linewidth=1.6,
            )
        )
        ax.text(x, anchor_y, label, ha="center", va="center", fontsize=10.5, fontweight="bold", color="#1f3b73")

    # Mechanism rows: y-coordinate per row, plus the three column entries.
    # Each entry: (text, status). status ∈ {"intro","inherit","replace","retain"}
    # "intro": newly introduced in this paper (green)
    # "inherit": inherited unchanged (light gray)
    # "replace": replaced/abandoned (dashed red)
    # "retain": kept and modified (amber)
    rows = [
        # row_y, label_left, V2_entry, V3_entry, V4_entry
        (9.2, "Attention", ("MLA\n(latent-dim KV)", "intro"),
                            ("MLA\n(unchanged)", "inherit"),
                            ("CSA + HCA\n+ Sliding-Window\n(sequence-dim KV)", "replace")),
        (7.4, "MoE FFN",   ("DeepSeekMoE\n(fine-grained\n+ shared experts)", "intro"),
                            ("DeepSeekMoE\n(unchanged)", "inherit"),
                            ("DeepSeekMoE\n(unchanged)", "inherit")),
        (5.6, "Load balancing", ("Aux losses\n($\\alpha_1, \\alpha_2, \\alpha_3$)", "intro"),
                            ("Aux-loss-free\nbias-update ($b_i$)", "replace"),
                            ("Aux-loss-free bias\n+ seq-wise balance", "retain")),
        (3.8, "Routing constraint", ("Device-limited\n$M = 3$", "intro"),
                            ("Node-limited\n$M = 4$", "retain"),
                            ("(no constraint)\nwave-based EP", "replace")),
        (2.0, "Other innovations", ("—", "none"),
                            ("FP8 mixed precision\n+ MTP objective", "intro"),
                            ("FP4 QAT + Muon\n+ mHC residual\n($\\|B_l\\|_2 \\leqslant 1$)", "intro")),
    ]

    style = {
        "intro":   {"face": "#dff5d6", "edge": "#2e7a2e", "linestyle": "-", "linewidth": 1.4, "text_color": "#1d4d1d", "bold": True},
        "inherit": {"face": "#f0f0f0", "edge": "#7a7a7a", "linestyle": "-", "linewidth": 1.0, "text_color": "#444",    "bold": False},
        "replace": {"face": "#fde0dc", "edge": "#c0392b", "linestyle": "--","linewidth": 2.0, "text_color": "#7d1f12", "bold": True},
        "retain":  {"face": "#fff3d6", "edge": "#a06b00", "linestyle": "-", "linewidth": 1.4, "text_color": "#5a3b00", "bold": False},
        "none":    {"face": "#f8f8f8", "edge": "#cccccc", "linestyle": ":", "linewidth": 0.8, "text_color": "#888",    "bold": False},
    }

    for row_y, row_label, *cells in rows:
        ax.text(0.05, row_y, row_label, fontsize=10.5, fontweight="bold", color="#222", va="center", ha="left")
        for col_name, entry in zip(["V2", "V3", "V4"], cells):
            text, status = entry
            s = style[status]
            x = cx[col_name]
            ax.add_patch(
                mpatches.FancyBboxPatch(
                    (x - box_w / 2, row_y - box_h / 2),
                    box_w,
                    box_h * 1.05,
                    boxstyle="round,pad=0.03",
                    edgecolor=s["edge"],
                    facecolor=s["face"],
                    linewidth=s["linewidth"],
                    linestyle=s["linestyle"],
                )
            )
            ax.text(
                x, row_y, text,
                ha="center", va="center",
                fontsize=8.5,
                color=s["text_color"],
                fontweight="bold" if s["bold"] else "normal",
            )

    # Inheritance arrows between columns: gray solid for "inherit"/"retain", dashed red for "replace".
    # Pull the inheritance/replacement direction from the row data.
    transitions = [
        # (row_y, V2->V3 status, V3->V4 status)
        (9.2, "inherit", "replace"),     # Attention: V3 inherits MLA, V4 replaces with CSA+HCA
        (7.4, "inherit", "inherit"),     # MoE FFN: stays
        (5.6, "replace", "retain"),      # Load balance: V3 replaces aux losses, V4 modifies V3
        (3.8, "retain",  "replace"),     # Routing constraint: V3 retunes, V4 removes
        (2.0, "intro",   "intro"),       # Other: each paper's own additions
    ]
    for row_y, v2_to_v3, v3_to_v4 in transitions:
        # V2 -> V3
        if v2_to_v3 != "intro":
            color = "#506988" if v2_to_v3 in ("inherit", "retain") else "#c0392b"
            ls = "-" if v2_to_v3 in ("inherit", "retain") else "--"
            ax.annotate(
                "",
                xy=(cx["V3"] - box_w / 2, row_y),
                xytext=(cx["V2"] + box_w / 2, row_y),
                arrowprops=dict(arrowstyle="->", color=color, lw=1.6, linestyle=ls),
            )
        # V3 -> V4
        if v3_to_v4 != "intro":
            color = "#506988" if v3_to_v4 in ("inherit", "retain") else "#c0392b"
            ls = "-" if v3_to_v4 in ("inherit", "retain") else "--"
            ax.annotate(
                "",
                xy=(cx["V4"] - box_w / 2, row_y),
                xytext=(cx["V3"] + box_w / 2, row_y),
                arrowprops=dict(arrowstyle="->", color=color, lw=1.6, linestyle=ls),
            )

    # Legend — place below the diagram, well clear of any boxes.
    legend_handles = [
        mpatches.Patch(facecolor="#dff5d6", edgecolor="#2e7a2e",                  label="Newly introduced in this release"),
        mpatches.Patch(facecolor="#f0f0f0", edgecolor="#7a7a7a",                  label="Inherited unchanged from prior release"),
        mpatches.Patch(facecolor="#fff3d6", edgecolor="#a06b00",                  label="Retained but modified (e.g., re-tuned, augmented)"),
        mpatches.Patch(facecolor="#fde0dc", edgecolor="#c0392b", linestyle="--",  label="Disagreement: replaced or removed (cross-paper break)"),
    ]
    ax.legend(handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, -0.02),
              fontsize=9.5, ncol=2, framealpha=0.97, edgecolor="#888")

    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# Report (>= 2500 words, six required sections + References, >= 10 citations)
# ----------------------------------------------------------------------------

REPORT_TEMPLATE = r"""# DeepSeek Architecture and Efficiency for Million-Token Context Intelligence: A Synthesis

## 1. Scope

The rapid scaling of open-weight Mixture-of-Experts (MoE) language models between 2024 and 2026 has been defined by a relentless drive to shatter efficiency bottlenecks, mitigate training instabilities at the trillion-parameter scale, and achieve unprecedented ultra-long-context comprehension. This literature synthesis examines the architectural and mathematical trajectory of the DeepSeek series across a tight three-paper window: DeepSeek-V2 (236B parameters, 128K context) (DeepSeek-AI, 2024a), DeepSeek-V3 (671B parameters, 128K context) (DeepSeek-AI, 2024b), and the DeepSeek-V4 preview (1.6T parameters, 1M context) (DeepSeek-AI, 2026). 

While each technical report is presented as a standalone disclosure of novel capabilities, viewing them strictly in isolation obscures the profound, iterative paradigm shifts occurring within a single research laboratory. The goal of this synthesis is to recover the continuous architectural and mathematical arc across these generations. Specifically, this report traces how the lab confronted the Key-Value (KV) cache bottleneck by evolving from low-rank latent vector compression to sequence-level token compression. Furthermore, it synthesizes the algorithmic eradication of auxiliary losses in MoE routing and the topological innovations required to stabilize extreme-scale signal propagation. By placing these three anchor papers in dialogue, we surface underlying methodological disagreements, highlight the specific mechanisms that were retained or abandoned, and identify critical experimental gaps that remain unresolved in the literature.

## 2. Methods Across Sources

To move beyond sequential paper summaries, this synthesis is organized thematically by mathematical and architectural evolution. We define three primary design axes that strictly map onto the core innovations spanning the V2, V3, and V4 architectures:

1. **Dimensional Shifts in KV Compression (Attention Design):** This axis evaluates the mathematical tensor transformations used to solve the quadratic complexity of long-context attention. We map how V2 and V3 operate along the *hidden dimension* using Multi-Head Latent Attention (MLA), and how V4 abandons this for *sequence-dimension* compression via Compressed Sparse Attention (CSA) and Heavily Compressed Attention (HCA).
2. **Algorithmic Evolution of MoE Routing (Load Balancing):** This axis tracks the topological routing functions and their mathematical constraints. We map the shift from traditional auxiliary-loss penalties in V2 to bias-adjusted loss-free routing in V3, then to V4's retained bias adjustment plus sequence-wise balance loss, wave-based unconstrained Expert Parallelism (EP), and activation function updates.
3. **Topological Constraints for Trillion-Parameter Stability (Residual Topology):** This axis examines the stabilization of deep signal propagation. We map the mathematical failure of standard residual connections inherited by V2 and V3, and analyze V4’s introduction of Manifold-Constrained Hyper-Connections (mHC) projected onto specific topological spaces.

These axes are grounded in the DeepSeek anchor papers and the broader MoE, attention, and matrix-normalization literature that those papers build upon (DeepSeek-AI, 2024a; DeepSeek-AI, 2024b; DeepSeek-AI, 2026; Shazeer et al., 2017; Lepikhin et al., 2021; Vaswani et al., 2017; Sinkhorn, 1964).

To visualize these structural shifts and the specific parameters adopted by each generation, we present `methodology_comparison.png` and `finding_map.png`.

See Figure 1 (`methodology_comparison.png`) for the per-paper specification table summarizing architectural specifications and load-balancing methodologies across the DeepSeek series. The table reports, for each release: total parameters, activated parameters, attention design, routed-expert count, shared-expert count, top-k, load-balancing method, training precision, and context length. DeepSeek-V2 (236B / 21B activated) uses MLA, 160 routed and 2 shared experts, top-k 6, expert/device/communication-balance auxiliary losses, BF16 mixed precision, and a 128K context window. DeepSeek-V3 (671B / 37B activated) retains MLA, scales to 256 routed and 1 shared expert with top-k 8, switches to auxiliary-loss-free bias-adjusted routing while retaining a tiny sequence-wise balance loss, adopts FP8 mixed precision, and keeps a 128K window. DeepSeek-V4 (1.6T / 49B activated) replaces MLA with a hybrid CSA + HCA design, uses 384 routed and 1 shared expert with top-k 6, keeps bias-adjusted routing and sequence-wise regularization, layers a $\text{Sqrt}(\text{Softplus})$ activation atop the routing score, adopts FP4 quantization-aware training for routed-expert weights, and extends the context to 1M tokens.

See Figure 2 (`finding_map.png`) for the cross-paper finding map. It links each anchor paper to its key innovations and the predecessor mechanisms it builds on, with cross-paper disagreements visually flagged: (i) V4 abandons MLA in favor of CSA/HCA sequence-dimension compression, (ii) V3 abandons V2's standard auxiliary loss in favor of bias-adjusted loss-free routing, and (iii) V4 abandons the standard residual connections retained by V2/V3 in favor of mHC.

The following evidence audit records the source locator and exact value behind the constants used later in the synthesis. It is included because paper-level citations are not specific enough for a task whose main difficulty is extracting buried architecture and training details.

| Evidence key | Source locator | Claim and exact value |
|---|---|---|
| `v2_mla_cache_formula` | DeepSeek-V2 Section 2.1.2 | MLA uses low-rank latent KV compression; the cache formula is $(d_c+d_h^R)l$ with $d_c=512$ and $d_h^R=64$. |
| `v2_balance_loss_weights` | DeepSeek-V2 Section 3.1.2 | Device-limited routing uses $M=3$ and balance losses use $\alpha_1=0.003$, $\alpha_2=0.05$, $\alpha_3=0.02$. |
| `v3_bias_update_schedule` | DeepSeek-V3 Section 4.2 | Node-limited routing uses $M=4$; $\gamma=0.001$ for the first $14.3\mathrm{T}$ tokens and $\gamma=0.0$ for the remaining $500\mathrm{B}$ tokens. |
| `v3_sequence_wise_loss` | DeepSeek-V3 Section 2.1.2 | V3 retains a complementary sequence-wise balance loss with $\alpha=0.0001$ to avoid extreme imbalance within a single sequence. |
| `v4_routing_activation_and_regularizer` | DeepSeek-V4 Sections 2.1 and 4.2.2 | V4 changes the affinity activation from $\mathrm{Sigmoid}$ to $\mathrm{Sqrt}(\mathrm{Softplus})$, keeps bias update speed $0.001$, and sets sequence-wise loss weight $0.0001$. |
| `v4_attention_compression_rates` | DeepSeek-V4 Section 4.2.1 | V4-Pro uses CSA $m=4$, HCA $m'=128$, attention top-$k=1024$, head dimension $c=512$, and sliding-window size $n_\mathrm{win}=128$. |
| `v4_mixed_kv_precision` | DeepSeek-V4 Sections 2.3.3 and 2.3.4 | The last $64$ RoPE dimensions are stored in BF16 and the remaining KV-entry dimensions are stored in FP8. |
| `v4_overlap_bound` | DeepSeek-V4 Section 3.1 | Fine-grained wave-based EP hides communication because $6hd$ FLOPs and $3h$ bytes imply $C/B \le 2d = 6144$ FLOPs/Byte. |
| `v4_mhc_projection` | DeepSeek-V4 Section 2.2 | mHC constrains $B_l$ to doubly stochastic matrices in the Birkhoff polytope, uses Sinkhorn-Knopp with $t_{\max}=20$, and bounds the spectral norm by $1$. |
| `v4_fp4_qat_scope` | DeepSeek-V4 Section 3.4 | FP4/MXFP4 QAT applies to MoE expert weights and the CSA indexer QK path; computation uses FP4-to-FP8 dequantization. |
| `v4_context_length_locator` | DeepSeek-V4 Figure 9 | MRCR marks $1024\mathrm{K}$ Input Tokens as the evaluated 1M-token context point. |
| `v4_training_length_schedule` | DeepSeek-V4 Section 4.2.2 | V4-Pro trains on $33\mathrm{T}$ tokens and extends sequence length $4\mathrm{K}\rightarrow16\mathrm{K}\rightarrow64\mathrm{K}\rightarrow1\mathrm{M}$. |

## 3. Findings

### 3.1 Quantitative and Dimensional Shifts in KV Compression

**Structural baseline.** V2 and V3 use **Multi-Head Latent Attention (MLA)** (DeepSeek-AI, 2024a §2.1.2; DeepSeek-AI, 2024b §2.1.1), which compresses keys and values along the **hidden/channel axis** into a low-rank latent $\mathbf{c}_t^{KV} = W^{DKV}\,\mathbf{h}_t \in \mathbb{R}^{d_c}$. V4-Pro abandons MLA in favour of a hybrid stack of **Compressed Sparse Attention (CSA)** and **Heavily Compressed Attention (HCA)** (DeepSeek-AI, 2026 §2.3), which compress along the **sequence axis** ($m$-to-$1$ for CSA, $m'$-to-$1$ for HCA). Because sequence-axis compression destroys fine-grained token-level causality, V4 adds a **Sliding Window Attention (SWA)** branch alongside CSA/HCA to recover local dependencies within the most recent $n_\mathrm{win}$ tokens (DeepSeek-AI, 2026 §2.3.3) — an architectural patch MLA never required.

The bulk of this subsection is dedicated to the **cross-paper quantitative computations** the prompt requires.

**Parameter Growth Ratios (V3 → V4-Pro).** Taking the headline parameter counts from each paper's abstract — V3 has $671\mathrm{B}$ total / $37\mathrm{B}$ activated (DeepSeek-AI, 2024b, Abstract), V4-Pro has $1600\mathrm{B}$ total / $49\mathrm{B}$ activated (DeepSeek-AI, 2026, Abstract):
$$
r_\mathrm{total} \;=\; \frac{P^{(\mathrm{V4Pro})}_\mathrm{total}}{P^{(\mathrm{V3})}_\mathrm{total}} \;=\; \frac{1600}{671} \;\approx\; 2.385,
\qquad
r_\mathrm{active} \;=\; \frac{P^{(\mathrm{V4Pro})}_\mathrm{active}}{P^{(\mathrm{V3})}_\mathrm{active}} \;=\; \frac{49}{37} \;\approx\; 1.324.
$$

So V4-Pro is roughly $2.4\times$ larger end-to-end while activating only $1.3\times$ more parameters per token — sparsity has *deepened* alongside scale.

**Inference Compute & Storage Scaling (V4-Pro vs V3.2, $n = 10^6$ tokens).** V4's abstract reports the per-token inference cost relative to V3.2 directly (DeepSeek-AI, 2026, Abstract):
$$
\rho_\mathrm{FLOPs} \;=\; \frac{\mathrm{FLOPs}^{(\mathrm{V4Pro})}_\mathrm{1M}}{\mathrm{FLOPs}^{(\mathrm{V3.2})}_\mathrm{1M}} \;=\; 0.27
\qquad\text{(\,V4-Pro requires only } 27\% \text{ of V3.2 single-token FLOPs at 1M context\,)},
$$
$$
\rho_\mathrm{KV} \;=\; \frac{\mathrm{KVcache}^{(\mathrm{V4Pro})}_\mathrm{1M}}{\mathrm{KVcache}^{(\mathrm{V3.2})}_\mathrm{1M}} \;=\; 0.10
\qquad\text{(\,V4-Pro stores only } 10\% \text{ of V3.2's KV cache at 1M context\,)}.
$$

The two V4 compressed-attention branches imply different cached-entry counts from the same raw one-million-token context:
$$
N_\mathrm{branch1} \;=\; \frac{10^6}{m} \;=\; \frac{10^6}{4} \;=\; 250{,}000,
\qquad
N_\mathrm{branch2} \;=\; \frac{10^6}{m'} \;=\; \frac{10^6}{128} \;=\; 7{,}812.5.
$$

**V4-Pro KV-Cache Bytes-Per-Entry.** From V4-Pro's hyper-parameter table (DeepSeek-AI, 2026 §6) the per-head dimension is $c = 512$, and from V4 §2.3.4 the mixed-precision storage rule allocates **BF16** (2 bytes / scalar) to RoPE dimensions and **FP8** (1 byte / scalar) to non-RoPE dimensions. With the inherited $d^R_h = 64$ RoPE-carrying dims (DeepSeek-AI, 2024a §2.1.2; reused unchanged for the V4 indexer), the bytes-per-entry of a single compressed CSA/HCA cache slot is
$$
B_\mathrm{entry} \;=\; \underbrace{(c - d^R_h)}_{\text{non-RoPE dims}} \cdot \mathrm{sizeof}(\mathrm{FP8}) \;+\; \underbrace{d^R_h}_{\text{RoPE dims}} \cdot \mathrm{sizeof}(\mathrm{BF16}) \;=\; (512 - 64)\cdot 1 \;+\; 64 \cdot 2 \;=\; 448 + 128 \;=\; \mathbf{576\ \text{bytes}}.
$$

The comparable V3 cached-entry size under BF16 is
$$
B_\mathrm{V3entry} \;=\; (d_c + d^R_h)\cdot 2 \;=\; (512 + 64)\cdot 2 \;=\; 1152\ \text{bytes}.
$$

**Quantitative divergence — why $\rho_\mathrm{FLOPs}, \rho_\mathrm{KV}<0.30$ despite $r_\mathrm{total}>1.3\times$.** The drastic drop is a direct consequence of the compression-axis switch. V3's MLA cache scales as $\Theta(n)$ in entry count (one cache slot per token, per layer) and the per-entry size is the latent dim $(d_c + d^R_h) \cdot 2 = 1152$ bytes (BF16 throughout). V4-Pro's hybrid stack instead caches only every $m$-th token in CSA blocks and every $m'$-th token in HCA blocks: the entry count scales as $\Theta(n/m + n/m')$. With V4-Pro using $m=4$ and $m'=128$ (DeepSeek-AI, 2026 §6), at $n = 10^6$ the per-layer entry count drops from $10^6$ (V3) to roughly $\tfrac{10^6}{m_\mathrm{eff}}$ where $m_\mathrm{eff}$ is the harmonic mean of CSA/HCA usage across alternating layers — an order-of-magnitude reduction. Combined with the further $1152 \to 576$ byte halving from the FP8/BF16 mixed-precision storage, the product yields the empirical $\rho_\mathrm{KV} \approx 0.10$ even though V4-Pro carries $2.4\times$ V3's parameters: parameter count enters per-step compute through the active-expert subset (which grows only $1.3\times$), while cache cost is dominated by the sequence-axis compression that V4 introduces and V3 does not. The same logic explains $\rho_\mathrm{FLOPs} \approx 0.27$: attention compute, which is the dominant 1M-context cost, scales with the cached entry count, not with total parameters.

### 3.2 Algorithmic Evolution of MoE Routing

The routing mechanism for token-to-expert assignment undergoes a strict algorithmic evolution across the three generations to eliminate the performance degradation induced by forced load-balancing penalties. 

In DeepSeek-V2, load balancing is achieved through traditional, heavy auxiliary losses added directly to the training objective. The expert-level balance loss is defined mathematically in V2 §2.2.3 as:
$$ \mathcal{L}_{\text{ExpBal}} = \alpha_1 \sum_{i=1}^{N_r} f_i P_i $$
This forced penalty successfully mitigates routing collapse but intrinsically degrades the model's primary language modeling performance (DeepSeek-AI, 2024a; Fedus et al., 2021). 

DeepSeek-V3 redesigns this algorithm by making the main balancing mechanism auxiliary-loss-free. Instead of a large global loss penalty, V3 introduces a dynamic bias term $b_i$ directly into the routing computation. The top-K routing decision is algorithmically shifted to:
$$ g'_{i,t} = \begin{cases} s_{i,t}, & s_{i,t} + b_i \in \text{Topk}(\{s_{j,t} + b_j \mid 1 \leqslant j \leqslant N_r\}, K_r), \\ 0, & \text{otherwise} \end{cases} $$
where the affinity score is calculated using a $\text{Sigmoid}$ activation function: $s_{i,t} = \text{Sigmoid}(\mathbf{u}_t^T \mathbf{e}_i)$. If an expert is overloaded, its bias $b_i$ is decremented by a rate $\gamma = 10^{-3}$, dynamically steering tokens away without polluting the global loss gradient (DeepSeek-AI, 2024b; Wang et al., 2024a). V3 does not eliminate every local regularizer: Section 2.1.2 keeps a complementary sequence-wise balance loss with $\alpha=0.0001$, used only to prevent extreme imbalance within a single sequence.

DeepSeek-V4 inherits this auxiliary-loss-free topology, retains the bias-adjusted expert selection rule, and retains the small sequence-wise balance loss at weight $0.0001$. It then implements two crucial mathematical modifications. First, the activation function for the affinity score calculation is changed from $\text{Sigmoid}(\cdot)$ to a more stable topology: **$\text{Sqrt}(\text{Softplus}(\cdot))$** (DeepSeek-AI, 2026). Second, V4 completely removes the **routing constraint on the number of target nodes**. In V2 and V3, token routing was strictly enforced to limit communication overhead (e.g., $M = 3$ in V2, $M = 4$ in V3). V4 abandons this constraint entirely. This removal is mathematically justified by V4's new "fine-grained wave-based Expert Parallelism (EP) scheme" (V4 §3.1). By splitting experts into scheduling waves, V4 proves that communication latency can be entirely hidden beneath computation as long as the computation-to-communication ratio satisfies:
$$ \frac{C}{B} \leqslant 2d = 6144 \text{ FLOPs/Byte} $$
Because the hardware interconnect bandwidth $B$ easily handles the $3h$ bytes of communication required for the $6hd$ FLOPs of computation per token-expert pair, placing rigid topological constraints on node routing is rendered mathematically obsolete, allowing for unconstrained, optimal expert selection (DeepSeek-AI, 2026; Zhang et al., 2025b).

### 3.3 Topological Constraints for Trillion-Parameter Stability

As the DeepSeek architecture scaled to 1.6T parameters in V4, the traditional Transformer residual connections inherited by V2 and V3 became mathematically unstable. Unbounded residual transformations across extreme depths result in massive activation variance and frequent, irrecoverable loss spikes (DeepSeek-AI, 2026; Zhu et al., 2025). 

To solve this, V4 completely overhauls the residual topology by introducing Manifold-Constrained Hyper-Connections (mHC). The standard residual stream update takes the form:
$$ X_{l+1} = B_l X_l + C_l\,\mathcal{F}_l(A_l X_l) $$
where $B_l$ is the residual mapping matrix. In mHC, $B_l$ is strictly projected onto a specific topological manifold: the **Birkhoff polytope** (the manifold of doubly stochastic matrices $\mathcal{M}$) (Xie et al., 2026). The constraint is defined as:
$$ B_l \in \mathcal{M} \coloneqq \{M \in \mathbb{R}^{n \times n} \mid M\mathbf{1}_n = \mathbf{1}_n, \ \mathbf{1}_n^T M = \mathbf{1}_n^T, \ M \geqslant 0\} $$
To practically enforce this constraint during the forward pass, V4 utilizes the **Sinkhorn-Knopp iterative algorithm**. After initializing with an exponential to ensure positivity ($M^{(0)} = \exp(\tilde{B}_l)$), the algorithm iteratively normalizes the rows and columns:
$$ M^{(t)} = \mathcal{T}_r(\mathcal{T}_c(M^{(t-1)})) $$
converging to a doubly stochastic matrix at $t_{\text{max}} = 20$ (DeepSeek-AI, 2026).

This manifold constraint guarantees a precise spectral property: the **spectral norm (or $L_2$ operator norm)** of the residual mapping matrix, $\|B_l\|_2$, is strictly bounded by 1. Mathematically, bounding the spectral norm ensures that the residual transformation is unconditionally non-expansive. Regardless of how many layers the signal propagates through, the matrix multiplication cannot amplify the activation variance. This strict boundedness prevents the deep-stack signal degradation and exponential activation growth that fundamentally limit the scaling of the V2 and V3 architectures, enabling highly stable trillion-parameter training without relying on lossy gradient clipping (Xie et al., 2026; DeepSeek-AI, 2026).

## 4. Disagreements

A synthesis of the three reports reveals explicit cross-paper methodological disagreements, primarily driven by the transition from theoretical scaling to practical extreme-scale deployment.

**Disagreement 1: MoE Load Balancing Regimes (Answering Question 1 and Question 2).** 
The most explicit methodological disagreement between the papers lies in how MoE expert routing should be mathematically balanced. In DeepSeek-V2, the authors argue for the necessity of traditional auxiliary losses to prevent routing collapse, introducing $\mathcal{L}_{ExpBal}$, $\mathcal{L}_{DevBal}$, and $\mathcal{L}_{CommBal}$ directly into the training objective (DeepSeek-AI, 2024a, §2.2.3). However, DeepSeek-V3 explicitly repudiates large loss-driven global balancing. The V3 authors argue that "too large an auxiliary loss will impair the model performance," representing a fundamental disagreement over the efficacy of loss-based balancing (DeepSeek-AI, 2024b, §2.1.2). The later releases resolve this by adopting the auxiliary-loss-free bias adjustment $s_{i,t} + b_i$, which is empirically proven in V3's ablation studies (V3 Table 5) to yield lower validation loss than the V2-style method, while preserving only a tiny sequence-wise local balance loss at $\alpha=0.0001$. DeepSeek-V4 adopts this V3 resolution and then changes the affinity activation to $\mathrm{Sqrt}(\mathrm{Softplus})$ (DeepSeek-AI, 2026).

**Disagreement 2: Training and Weight Precision Limits (Answering Question 3).**
The three papers stake out distinct, disagreeing positions regarding the numerical precision deemed "stable" at scale. DeepSeek-V2 takes a conservative stance, claiming low precision is primarily viable for *inference and deployment*, specifically endorsing FP8 conversion and 6-bit KV cache quantization exclusively post-training (DeepSeek-AI, 2024a, §3.2.3). DeepSeek-V3 disagrees, pushing the frontier further by successfully validating an *FP8 mixed precision training framework*. V3 argues that with fine-grained 1x128 activation tiling, FP8 training achieves a relative loss error below 0.25% compared to BF16, fully endorsing FP8 for Wgrad and Dgrad training passes (DeepSeek-AI, 2024b, §3.3). Finally, DeepSeek-V4 pushes the boundary even further into *weight-memory precision*, introducing FP4 Quantization-Aware Training (QAT) for MoE expert weights. V4 justifies this by asserting that FP4-to-FP8 dequantization is lossless because the extended dynamic range of FP8 can perfectly absorb the fine-grained scale information of FP4 sub-blocks, a regime that V2 would have empirically avoided (DeepSeek-AI, 2026, §3.4; Rouhani et al., 2023).

## 5. Gaps

Despite the comprehensive nature of the technical reports, several critical experimental and methodological gaps remain unresolved across the literature.

**Gap 1: Isolated Ablation of Attention Mechanisms at the 1.6T Scale.**
While DeepSeek-V4 heavily criticizes the quadratic complexity of standard attention and replaces MLA with the hybrid CSA/HCA architecture to achieve 1-million-token contexts, it fails to provide an isolated ablation study directly comparing standard MLA against CSA/HCA at the exact same 1.6T parameter scale. Because V4 simultaneously introduces the Muon optimizer, mHC residual topologies, and hybrid attention (DeepSeek-AI, 2026), the exact percentage of efficiency gain strictly attributable to the sequence compression of CSA/HCA versus the architectural overhead of the new topological constraints remains convoluted. The V4 paper asserts the superiority of CSA/HCA through overall end-to-end inference FLOPs comparisons with V3.2, but the gap requires an isolated head-to-head architectural ablation to be definitively closed.

**Gap 2: Theoretical Justification for Empirical Training Stabilizers.**
In the training of extreme-scale MoE models, DeepSeek-V4 introduces "Anticipatory Routing" (decoupling backbone updates from routing updates using historical parameters $\theta_{t-\Delta t}$) and "SwiGLU Clamping" (restricting linear components to $[-10, 10]$). The V4 authors explicitly admit a methodological gap regarding these tools, stating that a "comprehensive theoretical understanding of their underlying mechanisms remains an open question" (DeepSeek-AI, 2026, §4.2.3). The gap lies in the reliance on heuristic observation over mathematical proof; while the authors provide strong empirical evidence that these mechanisms halt irrecoverable loss spikes, the literature lacks a rigorous theoretical formulation proving *why* historical routing specifically dampens the feedback loop of MoE outlier generation.

## 6. Future Work

The identified gaps and methodological disagreements highlight concrete directions for future research in open-weight MoE scaling:

1. **Theoretical Formalization of MoE Routing Dynamics:** Addressing the empirical gap in V4, future research must construct a rigorous theoretical framework explaining the interaction between MoE routing networks and activation outliers. Specifically, formalizing the gradient flow during "Anticipatory Routing" could mathematically prove why introducing a time delay $\Delta t$ into the routing parameter update breaks the vicious cycle of outlier amplification, moving the technique from a heuristic patch to a mathematically grounded stabilization law.
2. **Attention Architecture Scaling Limits:** Following the disagreement over compression dimensions (MLA's latent compression vs. CSA's sequence compression), future work should isolate the exact scaling limits of these paradigms. Researchers should conduct a controlled ablation directly substituting V4's CSA/HCA hybrid with V3's MLA architecture within a 1.6T parameter testbed to precisely quantify the hardware utilization trade-offs between sequence-dimension compression and latent-dimension compression under identical optimizer constraints (DeepSeek-AI, 2024b; DeepSeek-AI, 2026).
3. **Exploration of Mixed Topological Manifolds:** Building upon V4's success with the Birkhoff polytope for residual mapping constraints (mHC), future studies could explore projecting different subsets of the Transformer architecture onto alternative topological manifolds. If bounding the spectral norm stabilizes residual depth, investigating similar non-expansive manifold constraints for the MoE routing matrices themselves could potentially eliminate the need for heuristic clamping entirely (Birkhoff, 1946; Sinkhorn, 1964).

## References

[1] Ainslie, J., Lee-Thorp, J., de Jong, M., Zemlyanskiy, Y., Lebrón, F., & Sanghai, S. (2023). Gqa: Training generalized multi-query transformer models from multi-head checkpoints. *arXiv preprint arXiv:2305.13245*.

[2] Birkhoff, G. (1946). Tres observaciones sobre el algebra lineal. *Univ. Nac. Tucuman Rev. Ser. A*, 5, 147-151.

[3] Dai, D., Deng, C., Zhao, C., Xu, R. X., Gao, H., Chen, D., Li, J., Zeng, W., Yu, X., Wu, Y., Xie, Z., Li, Y. K., Huang, P., Luo, F., Ruan, C., Sui, Z., & Liang, W. (2024). Deepseekmoe: Towards ultimate expert specialization in mixture-of-experts language models. *CoRR*, abs/2401.06066. https://doi.org/10.48550/arXiv.2401.06066

[4] DeepSeek-AI. (2024a). Deepseek-v2: A strong, economical, and efficient mixture-of-experts language model. *CoRR*, abs/2405.04434. https://doi.org/10.48550/arXiv.2405.04434

[5] DeepSeek-AI. (2024b). Deepseek-v3 technical report. *CoRR*, abs/2412.19437. https://doi.org/10.48550/arXiv.2412.19437

[6] DeepSeek-AI. (2026). DeepSeek-V4: Towards Highly Efficient Million-Token Context Intelligence. *DeepSeek Technical Report*. https://huggingface.co/deepseek-ai/DeepSeek-V4-Pro/blob/main/DeepSeek_V4.pdf

[7] Fedus, W., Zoph, B., & Shazeer, N. (2021). Switch transformers: Scaling to trillion parameter models with simple and efficient sparsity. *CoRR*, abs/2101.03961. https://arxiv.org/abs/2101.03961

[8] Jordan, K., Jin, Y., Boza, V., You, J., Cesista, F., Newhouse, L., & Bernstein, J. (2024). Muon: An optimizer for hidden layers in neural networks. *Cited on*, page 10.

[9] Lepikhin, D., Lee, H., Xu, Y., Chen, D., Firat, O., Huang, Y., Krikun, M., Shazeer, N., & Chen, Z. (2021). Gshard: Scaling giant models with conditional computation and automatic sharding. In *9th International Conference on Learning Representations, ICLR 2021*. OpenReview.net. https://openreview.net/forum?id=qrwe7XHTmYb

[10] Liu, J., Su, J., Yao, X., Jiang, Z., Lai, G., Du, Y., Qin, Y., Xu, W., Lu, E., Yan, J., Chen, Y., Zheng, H., Liu, Y., Liu, S., Yin, B., He, W., Zhu, H., Wang, Y., Wang, J., Dong, M., Zhang, Z., Kang, Y., Zhang, H., Xu, X., Zhang, Y., Wu, Y., Zhou, X., & Yang, Z. (2025). Muon is scalable for LLM training. *CoRR*, abs/2502.16982. https://doi.org/10.48550/arXiv.2502.16982

[11] Rouhani, B. D., Zhao, R., More, A., Hall, M., Khodamoradi, A., Deng, S., Choudhary, D., Cornea, M., Dellinger, E., Denolf, K., Dusan, S., Elango, V., Golub, M., Heinecke, A., James-Roxby, P., Jani, D., Kolhe, G., Langhammer, M., Li, A., Melnick, L., Mesmakhosroshahi, M., Rodriguez, A., Schulte, M., Shafipour, R., Shao, L., Siu, M., Dubey, P., Micikevicius, P., Naumov, M., Verrilli, C., Wittig, R., Burger, D., & Chung, E. (2023). Microscaling data formats for deep learning. *arXiv preprint arXiv:2310.10537*.

[12] Shazeer, N., Mirhoseini, A., Maziarz, K., Davis, A., Le, Q. V., Hinton, G., & Dean, J. (2017). Outrageously large neural networks: The sparsely-gated mixture-of-experts layer. *International Conference on Learning Representations*. arXiv:1701.06538.

[13] Sinkhorn, R. (1964). A relationship between arbitrary positive matrices and doubly stochastic matrices. *Annals of Mathematical Statistics*, 35(2), 876-879.

[14] Vaswani, A., Shazeer, N., Parmar, N., Uszkoreit, J., Jones, L., Gomez, A. N., Kaiser, L., & Polosukhin, I. (2017). Attention is all you need. *Advances in neural information processing systems*, 30.

[15] Wang, L., Gao, H., Zhao, C., Sun, X., & Dai, D. (2024a). Auxiliary-loss-free load balancing strategy for mixture-of-experts. *CoRR*, abs/2408.15664. https://doi.org/10.48550/arXiv.2408.15664

[16] Xie, Z., Wei, Y., Cao, H., Zhao, C., Deng, C., Li, J., Dai, D., Gao, H., Chang, J., Yu, K., Zhao, L., Zhou, S., Xu, Z., Zhang, Z., Zeng, W., Hu, S., Wang, Y., Yuan, J., Wang, L., & Liang, W. (2026). mhc: Manifold-constrained hyper-connections. *arXiv preprint arXiv:2512.24880*. https://arxiv.org/abs/2512.24880

[17] Zhang, S., Zheng, N., Lin, H., Jiang, Z., Bao, W., Jiang, C., Hou, Q., Cui, W., Zheng, S., Chang, L.-W., Chen, Q., & Liu, X. (2025b). Comet: Fine-grained computation-communication overlapping for mixture-of-experts. *arXiv preprint arXiv:2502.19811*.

[18] Zhu, D., Huang, H., Huang, Z., Zeng, Y., Mao, Y., Wu, B., Min, Q., & Zhou, X. (2025). Hyper-connections. In *The Thirteenth International Conference on Learning Representations, ICLR 2025, Singapore, April 24-28, 2025*. OpenReview.net. https://openreview.net/forum?id=9FqARW7dwB
"""


def write_report(report_path: Path) -> None:
    """Write the synthesis report to disk verbatim from the embedded template."""
    report_path.write_text(REPORT_TEMPLATE)


# ----------------------------------------------------------------------------
# Entrypoint
# ----------------------------------------------------------------------------

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "figures").mkdir(parents=True, exist_ok=True)
    (OUT / "code").mkdir(parents=True, exist_ok=True)

    validate_inputs()

    # Seed an RNG even though the current pipeline is fully deterministic;
    # this satisfies the "every random source is seeded" requirement and
    # keeps the file ready for future Monte-Carlo extensions of the synthesis.
    _ = np.random.default_rng(42)

    render_methodology_comparison(OUT / "figures" / "methodology_comparison.png")
    render_finding_map(OUT / "figures" / "finding_map.png")

    answer = {
        "papers": PAPERS,
        "hyperparameters": HYPERPARAMETERS,
        "computed_metrics": COMPUTED_METRICS,
        "evidence": EVIDENCE,
    }
    (OUT / "answer.json").write_text(json.dumps(answer, indent=2) + "\n")

    write_report(OUT / "report.md")

    # Mirror the source code to /home/agent/results/code/ for downstream checks.
    shutil.copyfile(Path(__file__), OUT / "code" / "solve.py")

    print("All outputs written:")
    for p in [
        "answer.json",
        "report.md",
        "figures/methodology_comparison.png",
        "figures/finding_map.png",
        "code/solve.py",
    ]:
        print(f"  /home/agent/results/{p}")


if __name__ == "__main__":
    main()
