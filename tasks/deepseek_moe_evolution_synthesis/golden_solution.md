# Golden Solution — DeepSeek MoE Evolution Synthesis

**Task ID:** DATASCI-CODE-2026-019
**Task type:** Literature Synthesis (multi-source, three anchor papers)
**Deliverables produced by `solution/solve.py`:** `report.md` (≥2500 words, six required sections + `## References`, ≥10 citations), `figures/methodology_comparison.png`, `figures/finding_map.png`, `answer.json` (top-level keys `papers`, `hyperparameters`, `computed_metrics`, and `evidence`), and `code/solve.py`.

This document is the hidden reasoning chain that backs the reference solution. It is **not seen by the agent**. Reviewers and QC can use it to audit the intended scientific answer, while the verifier scores only the agent-produced artifacts under `/home/agent/results/`: `report.md`, `answer.json`, the two figures, and copied code.

---

## Step 1 — Scope framing

The rapid scaling of open-weight Mixture-of-Experts (MoE) language models between 2024 and 2026 is defined by a relentless drive to shatter efficiency bottlenecks, mitigate training instabilities at the trillion-parameter scale, and achieve unprecedented ultra-long-context comprehension. This synthesis examines the architectural and mathematical trajectory of the DeepSeek series across a tight three-paper window: DeepSeek-V2 (236B parameters, 128K context), DeepSeek-V3 (671B parameters, 128K context), and the DeepSeek-V4 preview (1.6T parameters, 1M context). By placing these three technical reports in dialogue, we trace the profound architectural shifts required to solve the Key-Value (KV) cache bottleneck and stabilize deep signal propagation, uncovering what the lab retained, modified, and abandoned across the generations.

---

## Step 2 — Per-source summary: DeepSeek-V2

DeepSeek-V2 introduced a highly efficient 236B parameter MoE architecture (activating only 21B parameters per token) capable of supporting a 128K context window. Its foundational innovation for inference was Multi-Head Latent Attention (MLA), a mechanism that drastically reduced the KV cache bottleneck by jointly compressing the attention keys and values into a single low-rank latent vector along the hidden dimension. For Feed-Forward Networks (FFNs), V2 utilized the DeepSeekMoE architecture, relying on fine-grained expert segmentation and isolated shared experts to train strong models at economical costs. To manage expert routing and prevent routing collapse, V2 strictly relied on traditional auxiliary losses, incorporating expert-level, device-level, and communication balance penalties directly into the training objective.

---

## Step 3 — Per-source summary: DeepSeek-V3

DeepSeek-V3 scaled the model to 671B total parameters (37B activated) while explicitly inheriting the MLA and DeepSeekMoE architectures validated in V2. A defining methodological shift in V3 was the abandonment of heavy auxiliary losses, which the researchers found impaired overall model performance. Instead, V3 pioneered an auxiliary-loss-free load balancing strategy, relying on a dynamically adjusted bias term $b_i$ to steer tokens away from overloaded experts. Additionally, V3 introduced an FP8 mixed precision training framework to drastically reduce GPU memory usage and implemented a Multi-Token Prediction (MTP) objective, extending the prediction scope to multiple future tokens to densify training signals and enhance overall performance.

---

## Step 4 — Per-source summary: DeepSeek-V4

To efficiently support a one-million-token context, DeepSeek-V4 scaled to 1.6T parameters (49B activated) and introduced radical architectural upgrades. Recognizing that standard attention complexity was a prohibitive bottleneck for ultra-long contexts, V4 completely abandoned standard MLA in favor of a hybrid attention architecture that interleaves Compressed Sparse Attention (CSA) and Heavily Compressed Attention (HCA). Unlike MLA, which compresses the latent dimension, CSA and HCA compress the KV cache along the *sequence dimension* (consolidating $m$ or $m'$ tokens into a single entry) and recover lost local dependencies using an additional Sliding Window Attention branch. To stabilize deep signal propagation at the trillion-parameter scale, V4 introduced Manifold-Constrained Hyper-Connections (mHC), projecting residual mapping matrices onto the Birkhoff polytope to strictly bound the spectral norm. Training efficiency was further bolstered by FP4 quantization-aware training for expert weights and the adoption of the Muon optimizer.

---

## Step 5 — Cross-source integration

- **Methodological Agreements.** Across all three generations, the lab consistently retained the core DeepSeekMoE paradigm — relying on fine-grained and shared experts — as their primary driver for scaling Feed-Forward Networks. Furthermore, the Multi-Token Prediction (MTP) strategy introduced in V3 proved so beneficial that it was inherited by V4 without modification. All papers share a core objective of maximizing computation-communication overlap to maintain highly economical training costs.
- **Methodological Disagreements.** The most distinct cross-paper disagreements center on attention compression dimensions, MoE load balancing, and training precision limits. While V2 and V3 firmly positioned MLA (latent-dimension compression) as the optimal solution to the KV cache bottleneck, V4 explicitly abandoned it for ultra-long sequences, arguing that sequence-dimension compression (CSA/HCA) is required to break the 1M-token efficiency barrier. Regarding load balancing, V2 argued for the necessity of strict auxiliary losses to manage MoE load, a stance V3 explicitly repudiated and replaced with auxiliary-loss-free bias adjustments, which V4 retained. V4 also disagreed with V2 and V3's strict node-limited routing configurations by removing the constraint on the number of target nodes, justified by a new wave-based Expert Parallelism scheme. Finally, while V2 restricted low precision (FP8) to inference and cache quantization, V3 validated FP8 for Wgrad/Dgrad training, and V4 pushed the frontier further to FP4 Quantization-Aware Training for expert weights.
- **Experimental Gaps.** First, a significant experimental gap exists regarding the isolated ablation of V4's hybrid attention. Because DeepSeek-V4 simultaneously introduces the Muon optimizer, mHC residual topologies, and the CSA/HCA hybrid, none of the papers provide an isolated head-to-head ablation comparing standard MLA against CSA/HCA at the exact same 1.6T parameter scale to definitively isolate the attention mechanism's impact. Second, a major theoretical gap remains regarding the training stabilizers introduced in V4. In Section 4.2.3, V4 introduces Anticipatory Routing and SwiGLU Clamping to halt irrecoverable loss spikes, but explicitly states that a "comprehensive theoretical understanding of their underlying mechanisms remains an open question," relying on heuristic observation rather than mathematical proof.

The grader checks that the agent's `Disagreements` section answers cross-source question 1 and at least one of questions 2–3 above, names both papers per disagreement, and identifies the resolution adopted by the later release.

The strengthened quality gate also checks section-level evidence. The oracle's report includes an evidence audit table tying each hidden value to its source locator, for example V2 Section 3.1.2 for `alpha_1=0.003`, `alpha_2=0.05`, `alpha_3=0.02`, V3 Section 4.2 for the `gamma` schedule, and V4 Section 4.2.1 for the V4-Pro CSA/HCA compression constants. This prevents high-scoring generic summaries that mention mechanisms without extracting buried constants.

---

## Step 6 — Key derivations and quantitative checks

The reference answer is not just a list of extracted constants. The report must show how the constants combine into cross-paper comparisons and hardware-efficiency quantities.

**Parameter growth from V3 to V4-Pro.** From the V3 and V4-Pro headline model sizes:

$$
r_{\mathrm{total}} = \frac{P_{\mathrm{total}}^{\mathrm{V4Pro}}}{P_{\mathrm{total}}^{\mathrm{V3}}}
= \frac{1600}{671}
\approx 2.3845.
$$

$$
r_{\mathrm{active}} = \frac{P_{\mathrm{active}}^{\mathrm{V4Pro}}}{P_{\mathrm{active}}^{\mathrm{V3}}}
= \frac{49}{37}
\approx 1.3243.
$$

**V4-Pro mixed-precision compressed-KV entry size.** V4-Pro uses compressed head dimension `c=512`, with the last `64` RoPE dimensions stored in BF16 and the remaining dimensions stored in FP8:

$$
B_{\mathrm{entry}}
= (512 - 64) \cdot 1 + 64 \cdot 2
= 448 + 128
= 576\ \mathrm{bytes}.
$$

**Compressed entries per one million raw tokens.** The two V4-Pro compressed-attention branches produce:

$$
N_{\mathrm{CSA}} = \frac{1{,}000{,}000}{4} = 250{,}000
$$

and

$$
N_{\mathrm{HCA}} = \frac{1{,}000{,}000}{128} = 7812.5.
$$

These calculations explain why the V4-Pro FLOPs ratio `0.27` and accumulated KV-cache ratio `0.10` at one million tokens can fall far below V3.2 even though total parameters increase: the dominant long-context attention/cache terms scale with compressed sequence entries, not with total parameter count.

**Expert-parallelism communication bound.** V4's fine-grained wave-based Expert Parallelism hides communication when the compute-to-communication ratio satisfies:

$$
\frac{C}{B} \leq \frac{6hd}{3h} = 2d.
$$

For the V4-Pro hidden dimension `d=3072`, this gives:

$$
2d = 2 \cdot 3072 = 6144\ \mathrm{FLOPs/Byte}.
$$

**Residual constraint.** V4's mHC mechanism constrains the residual mapping matrix to the Birkhoff polytope:

$$
\mathcal{M} = \{M \in \mathbb{R}^{n \times n} \mid M\mathbf{1}=\mathbf{1},\ \mathbf{1}^{\top}M=\mathbf{1}^{\top},\ M \geq 0\}.
$$

Sinkhorn-Knopp projection with `t_max=20` enforces approximate double stochasticity. A nonnegative doubly stochastic matrix has spectral norm bounded by one, so the residual mapping satisfies:

$$
\|B_l\|_2 \leq 1.
$$

This is the mathematical link between the extracted V4 residual mechanism and the report's stability conclusion.

---

## Step 7 — Synthesis conclusion

The architectural trajectory from DeepSeek-V2 to V4 reflects a continuous effort to shatter efficiency bottlenecks and conquer training instabilities as parameter scales and context lengths exponentially increase. By transitioning from latent-dimension KV compression to sequence-level compression, discarding traditional auxiliary losses for bias-driven routing, and upgrading standard residual connections to manifold-constrained topologies, DeepSeek successfully established a highly efficient foundation for million-token intelligence. Moving forward, closing the existing literature gaps will require formally theorizing empirical stabilizers like Anticipatory Routing and conducting rigorous ablations to identify the absolute hardware limits of sequence-dimension compression versus latent-dimension compression.

This conclusion drives the `Future Work` section in `report.md`: each future-work item must be tied to a gap or disagreement identified in Step 5.

---

## Step 8 — Figure plan

Both required figures are produced by `solution/solve.py` and saved into `solution/` (golden) and `/home/agent/results/figures/` (oracle run):

- **`methodology_comparison.png`** — table-as-figure, three rows (V2, V3, V4-Pro), at least seven design-axis columns covering: release year, total parameters, activated parameters, attention design, MoE routed-expert count, MoE shared-expert count, top-$k$, load-balancing method, training precision, context length. Rendered at $\geq 1080\mathrm{p}$ with no overlapping cell text.
- **`finding_map.png`** — bipartite/annotated diagram linking each anchor paper to its key innovations and the predecessor mechanism it builds on. Cross-paper *disagreements* — the MLA → CSA/HCA jump and the auxiliary-loss → bias-update jump — must be marked with a distinct visual cue (a dashed connector, a contrasting colour, or a delta annotation). At least two such disagreements must be visually present.

Both filenames must match exactly — the LLM-as-Judge looks for them by name when scoring Figure Quality.

---

## Step 9 — Final mapping to `answer.json`

`solve.py` writes a single JSON object with four top-level keys: `papers`, `hyperparameters`, `computed_metrics`, and `evidence`. The `papers` list is ordered V2 → V3 → V4. The twelve-key per-paper schema is enforced by the grader; numeric tolerances are ±5 % on `total_params_b` / `active_params_b`, exact integer matching is expected for the other integer fields, and the free-form string fields must use source terminology specific enough to distinguish the three releases. The `hyperparameters` block checks values buried in configuration sections. The `computed_metrics` block checks derived cross-paper quantities so a solution cannot pass by naming mechanisms without performing the requested math. The `evidence` block checks twelve source-locator records with exact section/table/figure pointers and extracted values.

```json
{
  "papers": [
    {
      "paper_id":           "DeepSeek-V2",
      "year":               2024,
      "arxiv_id":           "2405.04434",
      "total_params_b":     236,
      "active_params_b":    21,
      "moe_routed_experts": 160,
      "moe_shared_experts": 2,
      "moe_top_k":          6,
      "load_balancing":     "Expert-, device-, and communication-balance auxiliary losses",
      "attention_design":   "Multi-head Latent Attention (MLA), low-rank latent KV",
      "training_precision": "BF16",
      "context_length_k":   128
    },
    {
      "paper_id":           "DeepSeek-V3",
      "year":               2024,
      "arxiv_id":           "2412.19437",
      "total_params_b":     671,
      "active_params_b":    37,
      "moe_routed_experts": 256,
      "moe_shared_experts": 1,
      "moe_top_k":          8,
      "load_balancing":     "Auxiliary-loss-free bias routing + sequence-wise balance",
      "attention_design":   "Multi-head Latent Attention (MLA), latent KV",
      "training_precision": "FP8 mixed precision",
      "context_length_k":   128
    },
    {
      "paper_id":           "DeepSeek-V4",
      "year":               2026,
      "arxiv_id":           "huggingface:deepseek-ai/deepseek-v4",
      "total_params_b":     1600,
      "active_params_b":    49,
      "moe_routed_experts": 384,
      "moe_shared_experts": 1,
      "moe_top_k":          6,
      "load_balancing":     "Auxiliary-loss-free bias routing + sequence-wise balance; node-limit removed",
      "attention_design":   "Hybrid CSA + HCA + Sliding-Window Attention",
      "training_precision": "FP8 training; FP4 routed-expert weights",
      "context_length_k":   1024
    }
  ],
  "hyperparameters": {
    "v2_kv_compression_dim_d_c": 512,
    "v2_expert_balance_alpha_2": 0.05,
    "v3_bias_update_rate_gamma": 0.001,
    "v4_attention_branch1_compression_rate_m": 4,
    "v4_attention_branch2_compression_rate_m_prime": 128,
    "v4_residual_projection_iterations_t_max": 20
  },
  "computed_metrics": {
    "v3_to_v4_total_param_growth_ratio": 2.384500745156483,
    "v3_to_v4_active_param_growth_ratio": 1.3243243243243243,
    "v4_pro_flops_ratio_vs_v3_2_at_1m": 0.27,
    "v4_pro_kv_cache_ratio_vs_v3_2_at_1m": 0.10,
    "v4_pro_kv_cache_non_rope_fp8_bytes": 448,
    "v4_pro_kv_cache_rope_bf16_bytes": 128,
    "v4_pro_kv_cache_bytes_per_entry": 576,
    "v4_pro_branch1_entries_per_1m_tokens": 250000,
    "v4_pro_branch2_entries_per_1m_tokens": 7812.5,
    "v3_attention_bf16_bytes_per_entry": 1152
  },
  "evidence": {
    "v2_mla_cache_formula": {
      "source": "DeepSeek-V2 arXiv:2405.04434",
      "locator": "Section 2.1.2",
      "claim": "MLA jointly compresses keys and values into a low-rank latent KV cache.",
      "value": "d_c=512, d_h^R=64, cache stores (d_c + d_h^R) elements per token"
    },
    "v2_balance_loss_weights": {
      "source": "DeepSeek-V2 arXiv:2405.04434",
      "locator": "Section 3.1.2",
      "claim": "V2 uses device-limited routing and three auxiliary balance losses.",
      "value": "M=3, alpha_1=0.003, alpha_2=0.05, alpha_3=0.02"
    },
    "v3_bias_update_schedule": {
      "source": "DeepSeek-V3 arXiv:2412.19437",
      "locator": "Section 4.2",
      "claim": "V3 uses node-limited routing and an auxiliary-loss-free bias update schedule.",
      "value": "M=4, gamma=0.001 for first 14.3T tokens, gamma=0.0 for remaining 500B tokens"
    },
    "v3_sequence_wise_loss": {
      "source": "DeepSeek-V3 arXiv:2412.19437",
      "locator": "Section 2.1.2",
      "claim": "V3 keeps a complementary sequence-wise balance loss to avoid extreme imbalance within a single sequence.",
      "value": "alpha=0.0001 for sequence-wise balance loss on each single sequence"
    },
    "v4_routing_activation_and_regularizer": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Sections 2.1 and 4.2.2",
      "claim": "V4 changes the affinity activation from Sigmoid to Sqrt(Softplus), keeps bias update, and keeps sequence-wise regularization.",
      "value": "Sqrt(Softplus) replaces Sigmoid; bias update speed=0.001; sequence-wise loss weight=0.0001"
    },
    "v4_attention_compression_rates": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Section 4.2.1",
      "claim": "V4-Pro interleaves CSA and HCA with different sequence compression rates.",
      "value": "CSA m=4, HCA m'=128, attention top-k=1024, head dimension c=512, n_win=128"
    },
    "v4_mixed_kv_precision": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Sections 2.3.3 and 2.3.4",
      "claim": "V4 stores KV entries with mixed storage: RoPE dimensions stay high precision and remaining dimensions use FP8.",
      "value": "last 64 RoPE dimensions use BF16; remaining dimensions use FP8"
    },
    "v4_overlap_bound": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Section 3.1",
      "claim": "V4's fine-grained wave-based EP lets communication be hidden under computation.",
      "value": "6hd FLOPs and 3h bytes imply C/B <= 2d = 6144 FLOPs/Byte"
    },
    "v4_mhc_projection": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Section 2.2",
      "claim": "mHC projects the residual mapping to the Birkhoff polytope with Sinkhorn-Knopp and bounds the spectral norm.",
      "value": "B_l is doubly stochastic, t_max=20, spectral norm bounded by 1"
    },
    "v4_fp4_qat_scope": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Section 3.4",
      "claim": "FP4/MXFP4 QAT covers MoE expert weights and the CSA indexer QK path.",
      "value": "MoE expert weights and QK path in CSA use FP4; FP4-to-FP8 dequantization supports computation"
    },
    "v4_context_length_locator": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Figure 9",
      "claim": "MRCR reports the evaluated 1M-token context point.",
      "value": "1024K Input Tokens in MRCR is the 1M-token context locator"
    },
    "v4_training_length_schedule": {
      "source": "DeepSeek-V4 preview 2026",
      "locator": "Section 4.2.2",
      "claim": "V4-Pro extends training sequence length and introduces sparse attention during the schedule.",
      "value": "33T training tokens; sequence length schedule 4K -> 16K -> 64K -> 1M"
    }
  }
}
```
