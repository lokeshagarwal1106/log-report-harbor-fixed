# Browsing Sources — DATASCI-CODE-2026-019

## Anchor paper 1 (V2)

- **Title.** DeepSeek-V2: A Strong, Economical, and Efficient Mixture-of-Experts Language Model
- **Authors.** DeepSeek-AI
- **Year / venue.** 2024 (arXiv:2405.04434, latest revision Jun 2024).
- **URL.** https://arxiv.org/abs/2405.04434
- **Local copy.** `2405.04434v5.pdf` at the task root (filename matches the arXiv identifier with revision tag).
- **Anchor sections.** §2.1 *Multi-head Latent Attention*; §2.2 *DeepSeekMoE*; §2.2.2 *Load Balance* (Eqs. 18–22); §3.1.4 *Long-context extension*; §4 *Inference efficiency* (FP8 inference, 6-bit KV cache).
- **Why anchor.** Establishes the architectural primitives that the V3 and V4 reports later modify: MLA (representation-space KV compression with decoupled RoPE), DeepSeekMoE (fine-grained routed + shared experts), and the original auxiliary-loss-based load-balancing scheme. Without V2 the synthesis cannot trace the V2 → V3 paradigm shift on load balancing.

## Anchor paper 2 (V3)

- **Title.** DeepSeek-V3 Technical Report
- **Authors.** DeepSeek-AI
- **Year / venue.** 2025 (arXiv:2412.19437, latest revision Feb 2025).
- **URL.** https://arxiv.org/abs/2412.19437
- **Local copy.** `2412.19437v2.pdf` at the task root (filename matches the arXiv identifier with revision tag).
- **Anchor sections.** §2.1.1 (MLA inheritance from V2); §2.1.2 *Auxiliary-Loss-Free Load Balancing* (Eq. 16); §2.2 *Multi-Token Prediction* (Table 4); §3.2.1 *DualPipe*; §3.3 *FP8 Training* (Appendix B.1 ablation).
- **Why anchor.** V3 is the load-balancing and training-precision pivot. Section 2.1.2 cites Wang et al. (2024a) and shows in Table 5 that auxiliary-loss-free routing beats the V2 scheme; §3.3 + Appendix B.1 are the strongest empirical claims in the family for FP8 training at 671B.

## Anchor paper 3 (V4)

- **Title.** DeepSeek-V4: Towards Highly Efficient Million-Token Context Intelligence (preview)
- **Authors.** DeepSeek-AI
- **Year / venue.** 2026 (preview release; technical report).
- **URL.** https://huggingface.co/collections/deepseek-ai/deepseek-v4
- **Local copy.** `2026-04-24_DeepSeek_V4.pdf` at the task root (V4 has no arXiv identifier; the descriptive date-prefixed name is retained).
- **Anchor sections.** §2.2 *Mixture-of-Experts* (Sigmoid → Sqrt(Softplus) routing change; mHC residual block); §2.3 *Hybrid Attention with CSA and HCA*; §2.4 + §3.5.1 *Muon optimizer + hybrid ZeRO*; §3.5.2 *FP4 Quantization-Aware Training*.
- **Why anchor.** V4 is the long-context release and the source of every "what changed since V3" claim in the synthesis. Section 2.3 introduces the structural break from MLA's representation-space compression to hybrid CSA + HCA sequence-space compression at million-token contexts; §3.5.2 introduces FP4 expert QAT; §2.2 introduces mHC and the routing-activation change. Post-Aug-31-2025 anchor (satisfies the AutoQC primary-source-cutoff requirement).

## Historical references (cited by the rubric, not committed)

- **Wang, L., Gao, H., Zhao, C., Sun, X., and Dai, D.** *Auxiliary-Loss-Free Load Balancing Strategy for Mixture-of-Experts*, 2024. https://arxiv.org/abs/2408.15664 — Cited by V3 §2.1.2 as the source of the bias-adjustment routing scheme.
- **Dai, D., Deng, C., et al.** *DeepSeekMoE: Towards Ultimate Expert Specialization in Mixture-of-Experts Language Models*, 2024. https://arxiv.org/abs/2401.06066 — Cited by V2 §2.2 as the source of fine-grained expert segmentation + shared-expert isolation.
- **Jordan, K., Jin, Y., et al.** *Muon: An Optimizer for Hidden Layers in Neural Networks*, 2024. https://kellerjordan.github.io/posts/muon/ — Cited by V4 §2.4 / §3.5.1 as the optimizer V4 adopts in place of pure AdamW.
- **Zhu, D., Huang, H., et al.** *Hyper-Connections*, 2024. https://arxiv.org/abs/2409.19606 — Cited by V4 §2.2 as the predecessor of the mHC residual block.
- **Ainslie, J., Lee-Thorp, J., et al.** *GQA: Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints*, 2023. https://arxiv.org/abs/2305.13245 — Used by V2 §2.1 as the comparison baseline for MLA's KV-cache reduction claim.
- **Shazeer, N., Mirhoseini, A., et al.** *Outrageously Large Neural Networks: The Sparsely-Gated Mixture-of-Experts Layer*, 2017. https://arxiv.org/abs/1701.06538 — Foundational MoE paper.
- **Lepikhin, D., Lee, H., et al.** *GShard: Scaling Giant Models with Conditional Computation and Automatic Sharding*, 2021. https://arxiv.org/abs/2006.16668 — Predecessor large-scale MoE work.
- **Fedus, W., Zoph, B., and Shazeer, N.** *Switch Transformers: Scaling to Trillion Parameter Models with Simple and Efficient Sparsity*, 2022 (JMLR). https://arxiv.org/abs/2101.03961 — Predecessor trillion-parameter sparse-MoE work.

## Access and licensing

The two arXiv anchors (V2, V3) are publicly available under standard arXiv non-exclusive distribution terms. The V4 anchor is publicly available via the DeepSeek HuggingFace collection (model card + technical report) under DeepSeek's public release license. All historical references are publicly available on arXiv, JMLR, or the authors' personal pages. No closed-source, proprietary, or licensed-only resources are required. The runtime allowlist is `numpy`, `scipy`, `matplotlib`, plus optional internet access for the agent to retrieve historical references at solve time.

## Source-type classification

- **Source type.** Multi-paper synthesis; three primary anchors. V4 (2026) is the post-Aug-31-2025 primary-source anchor that satisfies AutoQC §6.1 (primary cutoff). V2 (2024) and V3 (latest revision Feb 2025) predate the post-Mar-31-2025 secondary-source bar, but they are included under the predecessor-source exception: V3 directly builds on and cites V2, and V4 explicitly extends the V2/V3 architecture lineage. The V2 -> V3 -> V4 comparison is the core scientific object, so V2 and V3 are necessary historical anchors rather than optional background sources.
- **Source diversity rationale.** The task is by construction a longitudinal synthesis across three releases of a single research program, so the three anchors are tightly coupled: V3 cites V2; V4 cites V3 and V2; the cross-source questions in `instruction.md` §2 are not answerable from any one paper alone. Eight historical references are cited but not committed; the agent retrieves them from public arXiv / web at solve time (`allow_internet = true`).

## Rationale for inclusion under SCI-06

The task lives under SCI-06 (Literature Research) → `architecture_synthesis`. SCI-06 is the canonical domain for `literature_synthesis` task type per `docs/references/agentic-scicode-instructions_v3.md` §"Domain Labels". The synthesis spans the design axes that have changed across V2 → V3 → V4 (attention, routing, load balancing, training precision, training stability, long-context handling), so the rubric weights Literature Research and Scientific Reasoning heaviest, with cross-source integration items embedded inside Scientific Reasoning per AutoQC's 5-fixed-categories rule.

## Reviewer notes

- The 12-key `answer.json` schema is locked in `instruction.md` §3 and enforced by `tests/check_programmatic.py`. Numerical fields (`total_params_b`, `active_params_b`) tolerate ±5% reporting variation; categorical fields are exact-match.
- The `load_balancing` and `attention_design` literals are deliberately distinguishable across the three releases (`auxiliary-loss` / `auxiliary-loss-free` / `auxiliary-loss-free+activation-change`; `MLA` / `MLA` / `MLA+CSA+HCA`) so the programmatic check separates an agent that read all three papers from one that reused a single-paper summary.
- The withholding strategy in `instruction.md` (no naming of "auxiliary-loss-free", "Sinkhorn-Knopp", "CSA", "HCA", "Sqrt(Softplus)", "Muon", "FP4 QAT", or "MTP") is the primary difficulty lever. An agent that does not read the three papers cannot produce the required categorical literals.
- Per v3 §"Self-Check Before Submitting": the Deliverables block at the end of `instruction.md` matches Template C verbatim with no `code/` deliverable, all inputs are mounted at `/home/agent/data/`, and the approach is non-controversial (literature-synthesis is a routine research-writing task).
