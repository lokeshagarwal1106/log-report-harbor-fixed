# Literature Synthesis: DeepSeek Architecture and Mixture-of-Experts Evolution (2024–2026)

## 1. Scope of Synthesis

Open-weight Mixture-of-Experts (MoE) language models have driven structural changes in attention mechanisms, expert routing algorithms, and residual topologies to solve the Key-Value (KV) cache bottleneck and achieve ultra-long-context efficiency between 2024 and 2026. The DeepSeek series — DeepSeek-V2 (2024), DeepSeek-V3 (2024), and the DeepSeek-V4 preview (2026) — provides a tight three-paper window into how a single research lab iterated on these design choices while pushing context lengths from 128K-class up toward one million tokens. A synthesis is needed because the three reports are written largely as standalone technical disclosures: each paper documents what is *new* in its release but does not always foreground what was *changed*, *retained*, or *abandoned* relative to its immediate predecessor. The goal of this synthesis is to recover that arc by extracting the exact mathematical mechanisms from the papers, computing cross-release efficiency quantities, and explaining which earlier design assumptions no longer hold at the V4-Pro scale. Avoid relying on mechanism names from memory; recover terminology, equations, tables, and hardware ratios from the PDFs themselves.

Time window: **May 2024 – 2026**. Sub-discipline: **open-source MoE LLM systems** (architecture, routing, training precision, long-context efficiency).

## 2. Source Papers and Cross-source Questions

Read and integrate the following three primary sources.

1. **DeepSeek-AI et al. (2024)**, "DeepSeek-V2: A Strong, Economical, and Efficient Mixture-of-Experts Language Model." arXiv:2405.04434. 
2. **DeepSeek-AI et al. (2024)**, "DeepSeek-V3 Technical Report." arXiv:2412.19437. 
3. **DeepSeek-AI (2026)**, "DeepSeek-V4: Towards Highly Efficient Million-Token Context Intelligence" (preview). Available at `https://huggingface.co/collections/deepseek-ai/deepseek-v4`. 

You must answer **all three** of the following cross-source questions. Each requires synthesizing technical details and mathematical formulations across at least two of the three DeepSeek technical reports (V2, V3, V4). Single-paper summaries will be rejected.

1. **Quantitative Hardware & Dimensional Shifts in KV Compression (Attention).** To accommodate scaling up to a one-million-token context, DeepSeek V4 changes the attention/cache compression design used by V2/V3. **Briefly** identify the V2/V3 attention method, the two V4 compressed-attention branches, the V4 local-attention supplement, and the compression axis used by each family. The core of your response must be a **quantitative cross-paper computation** to demonstrate the efficiency of this shift. Extract the necessary values from the V3 and V4 reports and **explicitly show your mathematical formulas in LaTeX** for the following computations:
   - **Parameter Growth Ratios.** Compute the growth multiplier for both *total parameters* and *activated parameters* from DeepSeek-V3 to DeepSeek-V4-Pro.
   - **Inference Compute & Storage Scaling.** State the single-token inference FLOPs ratio and the accumulated KV cache size ratio of V4-Pro relative to V3.2 at the 1M-token context.
   - **V4-Pro KV-Cache Bytes-Per-Entry.** Calculate the exact storage size (in bytes) of a single compressed KV entry in DeepSeek-V4-Pro's compressed-attention layers. To construct your formula, extract the compressed head dimension, the number of dimensions allocated to RoPE, and the byte-size used for each precision regime in the mixed-format cache.

   Conclude by analyzing this quantitative divergence: mathematically explain why the inference FLOPs and KV cache ratios at 1M context drop substantially below V3.2 even though V4-Pro has materially more total parameters, linking this explicitly to the architectural shift in the compression axis. The exact ratios must be derived and reported from the values you extract — do not state them by recall. *(Note: a ±15 % tolerance is permitted for the final calculated ratios, but the underlying extraction formulas must be explicitly shown.)*
2. **Topological and Algorithmic Evolution of MoE Routing (Load Balancing).** Across V2, V3, and V4, the mechanism for routing tokens to experts undergoes a strict algorithmic evolution to reduce the performance penalties of auxiliary losses. Trace this trajectory by detailing the exact mathematical modifications made to token-to-expert affinity calculations, including the activation functions, bias terms, and any remaining local regularizer. Secondly, identify the routing constraint enforced in V2/V3 to manage communication overhead that is removed in V4. Explain mathematically how V4's revised expert-parallelism scheme justifies the removal of this constraint without bottlenecking interconnect bandwidth, and identify the scheme by the paper's terminology.
3. **Residual Constraints and Signal Propagation at Trillion-Parameter Scale (Stability).** As the architecture scales to 1.6T parameters, V4 changes the residual topology to reduce loss spikes and deep-stack signal degradation. Identify the residual mechanism by the paper's terminology, state the constrained set for the residual mapping matrix $B_l$, identify the iterative projection algorithm used to enforce that constraint, and explain the precise spectral property this constraint guarantees.

## 3. Methodology

The report must be **analytical rather than extractive**. Do not copy long passages from the papers, and do not merely paraphrase each paper in sequence. Each Findings subsection must combine evidence from at least two of the three anchor papers and must add at least one derived comparison, calculation, equation-level contrast, or tradeoff analysis that is not stated verbatim in any single source.

Do not structure your synthesis as sequential paper summaries (e.g., a paragraph on V2, followed by a paragraph on V3, followed by V4). Sequential single-paper summaries will be rejected and will not earn credit.

Instead, structure the synthesis **thematically by mathematical and architectural evolution**. Within the **Findings** section of `report.md`, organize the substantive synthesis into three thematic subsections that directly answer the prompt's cross-source questions:

1. **Quantitative and Dimensional Shifts in KV Compression.** Beyond contrasting the compression axes, you must dedicate the **core of this subsection to the cross-paper computations**. Explicitly show the LaTeX formulas for parameter growth multipliers, 1M-context inference scaling ratios, compressed-entry byte decomposition, and the per-million-token entry counts implied by V4's two compression rates.
2. **Algorithmic Evolution of MoE Routing.** Track the transition from V2's loss-penalized routing to V3/V4's bias-adjusted routing. Explicitly compare the gating/affinity score equations across the generations and **show the computation-to-communication argument** that mathematically justifies removing the V2/V3 routing constraint in V4.
3. **Residual Constraints for Trillion-Parameter Stability.** Analyze the mathematical failure mode of unconstrained deep residual mixing at scale and the constrained residual solution introduced in V4. Identify and name the mechanism, the constrained matrix set, and the iterative projection algorithm used to bound the spectral norm.

**Citation and integration requirement.** Within each thematic subsection, you must actively integrate at least two of the three anchor papers. Every major mathematical claim, architectural shift, or **extracted hardware specification** must be supported by an explicit citation pointing to the specific **equation numbers, tables, or architectural section headers** within the source papers (for example, citing the V3 bias-routing equation by its section number versus the corresponding V4 update by its section number, or citing the V4 mixed-precision storage section when you report the byte-size of a single KV entry).

### Academic-publication quality bar

The report must be written at the quality bar of an arXiv preprint or peer-reviewed-journal submission. Three specific consequences of this bar:

1. **Mathematical notation in LaTeX.** All parameter symbols, Greek letters, dimensions, scalar values, and equations must be rendered in proper LaTeX. Inline math uses single dollars (formatting-only examples — these are *not* the values you must report; treat the symbols and numbers below as illustrative placeholders only): e.g., a generic scalar $a = 10^{-2}$, a generic weight $w$, or a generic per-something dimension $d_{\text{example}}$. **Display equations** (`$$\,...\,$$`, on their own line) must be used for the load-bearing formulas of each release: the V4 residual update form, the auxiliary-loss expressions in V2, the bias-adjustment updates in V3/V4, and the iterative-projection normalizations used by V4's residual mechanism — but the *specific* equations and parameter values must be extracted from the source PDFs, not from this instruction. As a *formatting* template only:
   $$y_{t+1} = f_\theta(y_t).$$
   Plain-text approximations such as "a = 0.01" or "d = 64" instead of `$a = 0.01$` and `$d = 64$` will be severely penalized as a presentation failure.
2. **Formal `References` section.** The report must end with a `## References` heading at the same heading level as the six required body sections. Each cited work must appear there as a full bibliographic entry containing, at minimum, the author list (use up to three authors plus "et al." when appropriate), the title in italics or in quotes, the venue (conference / journal / "arXiv preprint" / blog), the year, and a resolvable identifier (arXiv id, DOI, or URL). Every distinct inline citation in the body must correspond to exactly one entry in `References`, and vice versa — no orphan inline citations and no unused References entries.
3. **Consistent academic citation style.** Inline citations use the parenthetical author-year format (Author et al., Year) — e.g., (DeepSeek-AI, 2024), (Wang et al., 2024a), (Dai et al., 2024). When citing multiple works in the same parenthetical, separate them with semicolons: (Shazeer et al., 2017; Lepikhin et al., 2021; Fedus et al., 2022). Do not use numeric `[12]`-style references; do not mix styles within the report; do not write "as shown in [Smith]" without a year. The `References` section is at the end of the report, after `Future Work`, and is in addition to — not a substitute for — the six required body sections.

**Minimum quantitative bar for Findings.** The Findings section must contain at least three display equations and at least three explicit derived calculations. A *derived calculation* is a value computed by you from paper-reported quantities (a parameter multiplier, context-scaling ratio, memory footprint, communication-to-computation ratio, or norm/stability bound) — not a number copied from the paper text. Each derived calculation must show the formula, the substituted source values, the final value, and a citation for each input value to the specific section, table, equation, or figure where the input appears.

Required figures:

- `methodology_comparison.png` — a table-as-figure with one row per anchor paper and at least seven columns covering: release year, total parameters, activated parameters, attention design, MoE routed-expert count, MoE shared-expert count, top-k, load-balancing method, training precision, and context length. The rendered figure must be legible at 1080p (no overlapping cell text, no overflowing column headers).
- `finding_map.png` — a map (bipartite graph, table, or annotated diagram) that links each anchor paper to its key innovations and the predecessor mechanisms it builds on, with cross-paper *disagreements* marked using a distinct visual cue (color, a dashed connector, or an annotation). The figure must show at least two cross-paper disagreements visually.

Required `report.md` sections, in this exact order, each at heading level 1 or 2:

1. **Scope** — restate the topic and time window in your own words; place the three anchors in context.
2. **Methods Across Sources** — describe the design axes you will use to synthesize and how each axis maps onto the three papers.
3. **Findings** — the substantive synthesis, organized thematically per the above guidance.
4. **Disagreements** — explicitly answer cross-source question 1 and at least one of questions 2–3, naming the disagreement, citing both papers, and identifying the resolution adopted by the later release.
5. **Gaps** — at least two named experimental or methodological gaps with paper-level pointers (which paper would have needed to run which experiment to close the gap).
6. **Future Work** — concrete research directions that follow from the synthesis, each tied to a gap or disagreement above.

Length and citation requirements:

- `report.md` must be **at least 2500 words** (excluding fenced code blocks).
- The report must contain **at least 10 distinct citations** with author surname(s) and year (e.g., "DeepSeek-AI, 2024", "Wang et al., 2024a"). The three anchor papers each count as one citation; the remaining citations must be drawn from the references the anchor papers themselves cite (load-balancing precursors, prior MoE architectures, the optimizer used in V4, the residual-connection precursor to V4's residual mechanism, low-precision quantization literature, etc.). Fabricated DOIs, arXiv IDs, or author names will be penalized; the LLM judge cross-checks identifiable citations.
- Each of the six required sections must contain at least one citation.

`answer.json` schema. The file must be a single JSON object with exactly four top-level keys: `papers`, `hyperparameters`, `computed_metrics`, and `evidence`. The `papers` key maps to a **three-element list**, one entry per anchor paper, in the order V2 → V3 → V4. Each entry must be a dict with **exactly** the following twelve keys:

```text
paper_id            — str, one of "DeepSeek-V2" | "DeepSeek-V3" | "DeepSeek-V4"
year                — int, release year
arxiv_id            — str, arXiv identifier (or "huggingface:<collection>" if no arXiv id)
total_params_b      — int, total parameter count in billions
active_params_b     — int, activated parameter count in billions
moe_routed_experts  — int, number of routed (non-shared) experts per MoE layer
moe_shared_experts  — int, number of shared experts per MoE layer
moe_top_k           — int, top-k routed experts selected per token
load_balancing      — str, ≤80 chars, naming the load-balancing mechanism the
                      paper uses, in the paper's own terminology
attention_design    — str, ≤80 chars, naming the attention mechanism(s) the
                      paper uses, in the paper's own terminology
training_precision  — str, ≤40 chars, naming the dominant numerical precision
                      regime for training and any distinct precision used for
                      routed-expert weight memory if different
context_length_k    — int, supported context length in thousands of tokens
```

For the V4 entry, use the `DeepSeek-V4-Pro` configuration (the larger of the two preview variants) for any choice that depends on model size. All twelve keys are checked. Numerical fields `total_params_b` and `active_params_b` must match the values reported in each paper within a small tolerance. Integer fields `moe_routed_experts`, `moe_shared_experts`, `moe_top_k`, `context_length_k`, and `year` must match the values reported in each paper's MoE / attention / context-extension sections. The free-form string fields `load_balancing`, `attention_design`, and `training_precision` must use the terminology each source paper itself uses and must be specific enough to distinguish the three releases — a value for V2 that omits the V2 paper's own distinguishing naming will fail, and the same string copied verbatim across all three papers will fail because the three releases use different mechanisms.

In addition to the `papers` list, the JSON object must contain a second top-level key, `hyperparameters`, mapping to a dict with **exactly** the following six numeric fields. None of these values appear in any paper's abstract — they are buried in each paper's per-model hyper-parameter section, so reproducing them faithfully demonstrates that the agent actually read the configurations rather than recalled the headline numbers.

```text
v2_kv_compression_dim_d_c          — int,   exact match.    KV-compression latent
                                              dimension d_c reported in the V2
                                              hyper-parameter section.
v2_expert_balance_alpha_2          — float, ±10 % rel. tol.  Device-level balance
                                              loss weight alpha_2 used in V2 training.
v3_bias_update_rate_gamma          — float, ±20 % rel. tol.  Bias-update rate gamma
                                              used by V3's auxiliary-loss-free
                                              load-balancing strategy during the
                                              first training stage.
v4_attention_branch1_compression_rate_m
                                    — int,   exact match.    Compression rate m used
                                              by the less aggressively compressed
                                              V4-Pro attention branch.
v4_attention_branch2_compression_rate_m_prime
                                    — int,   exact match.    Compression rate m' used
                                              by the more aggressively compressed
                                              V4-Pro attention branch.
v4_residual_projection_iterations_t_max
                                    — int,   exact match.    Number of iterations
                                              t_max used by V4's iterative residual
                                              projection algorithm.
```

These six values must be reported as JSON numbers (no quotes, no units). Each is an exact-match programmatic check (with the relative tolerances noted above for the two float fields).

The JSON object must also contain a third top-level key, `computed_metrics`, mapping to a dict with **exactly** the following ten numeric fields. These are derived quantities; do not copy them from prose without showing the corresponding formulas in `report.md`.

```text
v3_to_v4_total_param_growth_ratio          — float, V4-Pro total parameters divided by V3 total parameters.
v3_to_v4_active_param_growth_ratio         — float, V4-Pro activated parameters divided by V3 activated parameters.
v4_pro_flops_ratio_vs_v3_2_at_1m           — float, V4-Pro single-token inference FLOPs divided by V3.2 at 1M context.
v4_pro_kv_cache_ratio_vs_v3_2_at_1m        — float, V4-Pro accumulated KV cache divided by V3.2 at 1M context.
v4_pro_kv_cache_non_rope_fp8_bytes         — int, bytes contributed by non-RoPE FP8 dimensions in one V4-Pro compressed KV entry.
v4_pro_kv_cache_rope_bf16_bytes            — int, bytes contributed by RoPE BF16 dimensions in one V4-Pro compressed KV entry.
v4_pro_kv_cache_bytes_per_entry            — int, total bytes in one V4-Pro compressed KV entry.
v4_pro_branch1_entries_per_1m_tokens       — int, compressed entries produced by the first V4-Pro attention branch from 1,000,000 raw tokens.
v4_pro_branch2_entries_per_1m_tokens       — float, compressed entries produced by the second V4-Pro attention branch from 1,000,000 raw tokens.
v3_attention_bf16_bytes_per_entry          — int, bytes in one V3 cached attention entry using BF16 storage for the latent and RoPE dimensions.
```

The JSON object must also contain a fourth top-level key, `evidence`, mapping to a dict with **exactly** the following twelve records. Each record is a dict with exactly four string fields: `source`, `locator`, `claim`, and `value`. The `locator` must be specific enough to let a verifier find the evidence inside the source paper: use section, equation, table, or figure labels such as "Section 2.1.2", "Table 1", "Figure 9", or "Section 4.2.1"; paper-level citations alone are not sufficient. The `claim` field states the extracted fact in your own words, and the `value` field records the exact symbols, constants, equations, or schedules needed to support the claim.

```text
v2_mla_cache_formula
v2_balance_loss_weights
v3_bias_update_schedule
v3_sequence_wise_loss
v4_routing_activation_and_regularizer
v4_attention_compression_rates
v4_mixed_kv_precision
v4_overlap_bound
v4_mhc_projection
v4_fp4_qat_scope
v4_context_length_locator
v4_training_length_schedule
```

Your `report.md` must contain a compact evidence audit table or equivalent prose that covers these twelve records. A valid synthesis cannot rely on broad citations such as "(DeepSeek-AI, 2026)" for extracted constants; the section/table/figure locator and the exact value must both be visible in the report or `answer.json`.

## 4. Deliverables

```
Deliverables:
- /home/agent/results/report.md            — synthesis with required sections
                                             (Scope, Methods Across Sources,
                                             Findings, Disagreements, Gaps,
                                             Future Work), at least 2500 words,
                                             at least 10 citations with author
                                             surname(s) and year
- /home/agent/results/figures/methodology_comparison.png
                                           — table-as-figure, three rows
                                             (one per anchor paper), at
                                             least seven design-axis columns,
                                             readable at 1080p
- /home/agent/results/figures/finding_map.png
                                           — cross-paper finding map showing
                                             at least two disagreements with
                                             a distinct visual cue
- /home/agent/results/answer.json          — top-level keys `papers` (a
                                             three-element list, one entry per
                                             anchor paper, with the twelve-key
                                             schema in §3), `hyperparameters`
                                             (a dict with the six scalar fields
                                             specified in §3), and
                                             `computed_metrics` (a dict with the
                                             ten derived numeric fields in §3),
                                             and `evidence` (a dict with the
                                             twelve source-locator records in §3)
- /home/agent/results/code/solve.py        — a copy of the Python script or
                                             notebook-exported script used to
                                             generate the submitted artifacts
```

All deliverables must be written to the paths above before the run ends. Do not leave deliverables only in the final chat response.
