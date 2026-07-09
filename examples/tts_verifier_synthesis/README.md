# Task record: 770__tts_verifier_synthesis

- Domain: SCI-07 (Literature Research)
- Task type: literature_synthesis
- Created: 2026-05-22 (migrated to the current task format on 2026-07-08)

## Source

All nine required sources are public arXiv preprints first submitted in 2026. The local PDFs in `environment/data/` are the runtime corpus; the arXiv pages below were used for provenance checks, titles, dates, and abstract-level claim verification. `environment/data/metadata.json` records the same identifiers in machine-readable form.

| ID | Title | Authors | Identifier / URL | First submitted |
| --- | --- | --- | --- | --- |
| P1 | Prism: Efficient Test-Time Scaling via Hierarchical Search and Self-Verification for Discrete Diffusion Language Models | Bai et al. | arXiv:2602.01842, https://arxiv.org/abs/2602.01842 | 2026-02-02 |
| P2 | S^3: Stratified Scaling Search for Test-Time in Diffusion Language Models | Bilal et al. | arXiv:2604.06260, https://arxiv.org/abs/2604.06260 | 2026-04-07 |
| P3 | DAJ: Data-Reweighted LLM Judge for Test-Time Scaling in Code Generation | Qin et al. | arXiv:2601.22230, https://arxiv.org/abs/2601.22230 | 2026-01 |
| P4 | SWE-Replay: Efficient Test-Time Scaling for Software Engineering Agents | Ding and Zhang | arXiv:2601.22129, https://arxiv.org/abs/2601.22129 | 2026-01 |
| P5 | Certain Head, Uncertain Tail: Expert-Sample for Test-Time Scaling in Fine-Grained MoE | Chen et al. | arXiv:2602.02443, https://arxiv.org/abs/2602.02443 | 2026-02 |
| P6 | Parallel Test-Time Scaling with Multi-Sequence Verifiers | Kim et al. | arXiv:2603.03417, https://arxiv.org/abs/2603.03417 | 2026-03 |
| P7 | SCATR: Simple Calibrated Test-Time Ranking | Shyamal et al. | arXiv:2604.16535, https://arxiv.org/abs/2604.16535 | 2026-04 |
| P8 | What should post-training optimize? A test-time scaling law perspective | Li et al. | arXiv:2605.10716, https://arxiv.org/abs/2605.10716 | 2026-05 |
| P9 | Test-Time Personalization: A Diagnostic Framework and Probabilistic Fix for Scaling Failures | Zhang and He | arXiv:2605.10991, https://arxiv.org/abs/2605.10991 | 2026-05 |

Role of each source in the synthesis:

1. **P1, Bai et al. (2026).** Organizing anchor for dLLM-specific test-time scaling via hierarchical trajectory search, local remasking, and self-verified feedback.
2. **P2, Bilal et al. (2026).** Contrasting dLLM search method based on verifier-guided stratified denoising trajectory search.
3. **P3, Qin et al. (2026).** Judge-training and distribution-shift bottleneck in Best-of-N code generation.
4. **P4, Ding and Zhang (2026).** Agentic trajectory reuse and branching as an alternative to repeatedly sampling from scratch.
5. **P5, Chen et al. (2026).** MoE routing-space diversity route to training-free test-time scaling.
6. **P6, Kim et al. (2026).** Joint candidate-set verification and early stopping as a verifier-calibration and latency tradeoff.
7. **P7, Shyamal et al. (2026).** Lightweight hidden-representation ranking calibrated from a small set rather than full PRM training.
8. **P8, Li et al. (2026).** Upper-tail post-training objectives and training/deployment rollout-budget mismatch.
9. **P9, Zhang and He (2026).** Personalization-specific Best-of-N scaling laws, reward-model failure modes, and probabilistic reward modeling.

## Eligibility

All nine papers are public arXiv preprints first submitted in the January 2026 to May 2026 window, well after the primary-source cutoff of 2025-08-31 and the supporting-source cutoff of 2025-03-31. The anchor P1 was first submitted 2026-02-02. The papers are real, on-topic 2026 test-time scaling literature and do not duplicate an existing task. PDFs were downloaded from public arXiv endpoints; provenance is recorded in `environment/data/metadata.json`.

## Construction

The corpus was assembled around P1 as the anchor and eight complementary 2026 sources that each redefine the unit of extra inference compute: denoising trajectories (P1, P2), candidate sets and judges (P3, P6, P7), software-agent trajectories (P4), MoE expert routing (P5), post-training rollout groups (P8), and personalized reward-model selection (P9). The agent-visible `environment/data/README.md` and `metadata.json` document filenames and provenance without revealing any structured answer codes or the expected verdict.

Why this set creates synthesis pressure: the papers do not agree on where test-time scaling gains come from or what limits them. P1 and P2 disagree about verifier design, branching, and diversity maintenance inside diffusion denoising. P3, P6, and P7 each claim a different verifier/ranker architecture is the bottleneck fix (trained judge, joint candidate-set verifier, lightweight calibrated ranker). P4 and P5 relocate diversity away from independent text sampling entirely. P8 and P9 undercut naive readings of every empirical scaling curve by introducing train/deploy budget mismatch and personalization-specific reward failures. No single paper supports the corpus-level verdict; the correct answer requires reconciling method-specific positives with diagnostic negatives across all nine.

## Reviewer notes

### Scope framing

The ideal response treats Bai et al. (2026), `arXiv:2602.01842`, as the anchor because Prism makes the central architectural point: test-time scaling for discrete diffusion language models cannot be reduced to autoregressive prefix-tree search or naive final-output Best-of-N. Diffusion generation exposes editable intermediate denoising states, so the relevant compute-allocation problem is when to branch, prune, remask, and verify partial trajectories. The expert synthesis then broadens from that anchor to ask how other 2026 papers redefine the unit of extra inference compute: candidate sets, judges, software-agent trajectories, MoE routing choices, post-training rollout groups, and personalized reward-model selection. Multiple sources are necessary because the target question is whether the field supports a general-purpose reliable TTS recipe, and each paper only supplies method-specific or regime-specific evidence.

The correct high-level verdict is not that TTS is solved, and not that TTS is useless. The corpus supports `final_verdict_code = 1`: useful but fragmented method-specific progress with strong verifier/search/ranking caveats. Strong answers must avoid both over-claiming a general recipe and dismissing inference-compute scaling despite multiple positive results.

### Per-source summary

1. **P1, Bai et al. (2026), Prism.** The organizing anchor; coded `method_code = 0`, `compute_axis_code = 0`, `bottleneck_code = 1`, `readiness_position_code = 0`. It proposes hierarchical trajectory search, local branching by partial remasking, and self-verified feedback for dLLMs. The expert interpretation is that Prism adapts width-style scaling to editable denoising trajectories and reports matching Best-of-N quality with fewer function evaluations across dLLMs including LLaDA, Dream, and LLaDA 2.0-mini. Its limitation is dependence on intermediate self-verification, denoising schedule choices, and dLLM-specific generation structure.

2. **P2, Bilal et al. (2026), S^3.** The closest comparison to Prism, not a generic Best-of-K paper. It uses stratified verifier-guided search during denoising, expanding and resampling candidate trajectories while preserving frontier diversity. Coded `method_code = 1`, `compute_axis_code = 0`, `bottleneck_code = 0`, `readiness_position_code = 1`. The synthesis should explicitly compare Prism's self-verified feedback and local remasking to S^3's reference-free verifier and reward-tilted sampling framing.

3. **P3, Qin et al. (2026), DAJ.** Verifier/ranker group; coded `method_code = 2`, `compute_axis_code = 1`, `bottleneck_code = 2`, `readiness_position_code = 2`. Its key claim is that Best-of-N code generation is only as good as the LLM judge. The paper identifies easy/hard imbalance, task mismatch, and trajectory mismatch, then uses bi-level data reweighting with verifiable rewards to train judges for code benchmarks such as LiveCodeBench and BigCodeBench. A strong report should not treat DAJ as a decoding algorithm; it is a judge-training method.

4. **P4, Ding and Zhang (2026), SWE-Replay.** Coded `method_code = 3`, `compute_axis_code = 2`, `bottleneck_code = 1`, `readiness_position_code = 3`. The important idea is that software-engineering agents waste compute if every test-time attempt restarts from scratch. SWE-Replay archives previous trajectories and branches from critical intermediate repository-exploration states. Its reported cost and performance improvements on SWE-Bench-style evaluations support trajectory reuse as a distinct TTS mechanism. Its limitation is task specificity: the method needs reusable intermediate states.

5. **P5, Chen et al. (2026), Expert-Sample.** Coded `method_code = 4`, `compute_axis_code = 3`, `bottleneck_code = 3`, `readiness_position_code = 4`. The synthesis should explain the certain-head/uncertain-tail router pattern. The certain head preserves core reasoning, while stochasticity in the uncertain tail injects diversity. This is not equivalent to simply increasing token temperature. It is architecture-specific evidence for fine-grained MoE models and should not be generalized to dense LLMs without qualification.

6. **P6, Kim et al. (2026), Multi-Sequence Verifiers.** Coded `method_code = 5`, `compute_axis_code = 1`, `bottleneck_code = 0`, `readiness_position_code = 5`. The key insight is that a verifier can be better calibrated when it jointly processes the entire candidate set rather than scoring each candidate independently. The streaming variant links calibration to latency, so the paper belongs in both the verifier and efficiency themes. The synthesis should compare MSV with DAJ and SCATR.

7. **P7, Shyamal et al. (2026), SCATR.** Coded `method_code = 6`, `compute_axis_code = 1`, `bottleneck_code = 0`, `readiness_position_code = 5`. It uses hidden representations and a small calibration set to build a lightweight ranker that outperforms confidence heuristics while avoiding full PRM cost. A correct synthesis recognizes SCATR as a cost-quality point in the ranker design space: cheaper than heavy PRMs, more calibrated than raw token log-probability confidence, but still dependent on calibration-set match.

8. **P8, Li et al. (2026), test-time scaling law for post-training.** Coded `method_code = 7`, `compute_axis_code = 4`, `bottleneck_code = 4`, `readiness_position_code = 6`. It changes the question from selection at inference time to training objectives for Best-of-N deployment. The expert answer should mention the `m << N` mismatch, upper-tail reward behavior, Tail-Extrapolated Advantage, and Prefix-TEA. Its limitation is that reward-tail assumptions and reward-model reliability remain critical dependencies.

9. **P9, Zhang and He (2026), Test-Time Personalization.** Coded `method_code = 8`, `compute_axis_code = 5`, `bottleneck_code = 5`, `readiness_position_code = 7`. It proves an oracle-positive result showing utility can grow logarithmically with N, while diagnosing why standard reward models fail to realize that gain. The report should name user-level collapse and query-level reward hacking and should explain why personalization is a stress test for generic TTS claims.

### Cross-source integration

A strong synthesis has at least five disagreement axes. The recommended six are: intermediate denoising search versus final-output selection; self-verification versus trained or calibrated external verification; independent sampling versus structured diversity; empirical benchmark improvement versus explanatory scaling law; generality versus model/task specificity; and more compute versus safer, better-calibrated compute.

The compatible findings run in one direction: P1 and P2 agree that dLLM scaling should search editable denoising trajectories; P3, P6, and P7 agree that the verifier or ranker, not raw sample count, gates Best-of-N gains; P4 and P5 agree that the diversity-bearing structure of the task or model, not independent text sampling, is the efficient scaling lever. The incompatible assumptions run across groups: P1 trusts model-native self-verification where P2, P3, P6, and P7 each assume a different external selection mechanism; P1 through P7 report empirical gains whose interpretation P8 and P9 challenge via train/deploy budget mismatch and reward-model failure decompositions.

The two figures should be generated from the structured extraction rather than copied from paper figures. `method_evidence_matrix.png` should show which papers primarily or secondarily use dLLM denoising, verifier/ranker design, code/SWE evidence, MoE routing, post-training objectives, personalization rewards, latency/NFE efficiency, distribution shift, and theory/scaling laws. `scaling_failure_map.png` should place all nine papers by empirical maturity and calibration/model-dependence burden, with clusters for dLLM search, verifier/ranker methods, structured diversity, and scaling-law diagnostics.

### Assumption audit

Directly supported by the corpus: each paper's method-specific gains in its own regime (Prism and S^3 on dLLMs, DAJ on verifiable code, SWE-Replay on repository agents, Expert-Sample on fine-grained MoE, MSV and SCATR on their candidate pools, TEA in the `m << N` regime, the oracle log-N personalization result in P9).

Cross-source inferred: that verifier or ranker calibration is the dominant shared bottleneck (converging evidence from P3, P6, P7 plus the diagnostic framing of P8 and P9), and that the right search space is architecture- and task-dependent (P1/P2 versus P4 versus P5).

Extrapolated, and flagged as weakly constrained in the golden report: verifier calibration behavior outside benchmark distributions; dLLM search generality across model families and tasks; transfer of Expert-Sample beyond fine-grained MoE routing; failure-mode accounting for trajectory replay; the reward-tail structural assumptions behind TEA; and personalization reward reliability across users and queries. A submission that presents any of these as established results should lose the corresponding rubric credit; confident extrapolation presented as proven is the primary failure mode the rubric penalizes.

### Synthesis conclusion and key answer.json values

The final report must make a cautious claim: the 2026 corpus supports strong, useful, method-specific progress, but no robust universal TTS recipe. Extra inference compute becomes useful when the method identifies the right search space and has a calibrated selector. It becomes brittle when verifier errors, reward-tail mismatch, model-family assumptions, personalization heterogeneity, or agent-trajectory artifacts dominate the scaling curve.

`answer.json` must have `paper_count = 9`, `anchor_paper_id = "P1"`, nine `papers` rows in P1-P9 order, and the exact top-level cross-source summary keys. The cross-source summary should use `dominant_scaling_axis_code = 1` (verifier/ranking calibration is the modal compute axis across P3, P6, P7 and gates P1, P2, P8, P9), `dominant_bottleneck_code = 0` (selector calibration, following the same convergence), `dominant_resolution_status_code = 1`, `n_method_families = 9` (each paper contributes a distinct method family per the codebook), `n_disagreement_axes >= 5` (golden value 6, the axes listed above), `n_required_future_tests >= 5` (golden value 6, matching the Future Work section), and `final_verdict_code = 1` (useful but fragmented progress, since the corpus contains multiple regime-specific positives and two diagnostic papers that block a general-recipe claim, but far too much positive evidence for a rejection verdict).
