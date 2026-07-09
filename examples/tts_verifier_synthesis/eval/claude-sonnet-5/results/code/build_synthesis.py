"""
Reproducible build script for the 2026 test-time-scaling literature synthesis.

Reads no external network resources. Encodes the structured extraction table
(derived from a full read of the nine bundled PDFs under /home/agent/data/)
as plain Python data, then:

  1. Writes /home/agent/results/answer.json
  2. Renders /home/agent/results/figures/method_evidence_matrix.png
  3. Renders /home/agent/results/figures/scaling_failure_map.png

Run with:  python3 build_synthesis.py
"""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

RESULTS_DIR = "/home/agent/results"
FIGURES_DIR = os.path.join(RESULTS_DIR, "figures")
os.makedirs(FIGURES_DIR, exist_ok=True)

# ---------------------------------------------------------------------------
# 1. Structured per-paper extraction (P1-P9, in order)
# ---------------------------------------------------------------------------

PAPERS = [
    {
        "paper_id": "P1",
        "arxiv_id": "2602.01842",
        "author_year": "Bai et al. (2026)",
        "title": "Prism: Efficient Test-Time Scaling via Hierarchical Search and "
                 "Self-Verification for Discrete Diffusion Language Models",
        "source_role": "Anchor paper; diffusion-LM search method",
        "model_family": "Discrete/masked diffusion LLMs (LLaDA-8B-Instruct, "
                         "Dream-7B-Instruct, LLaDA-2.0-mini); external Qwen verifiers "
                         "used only as ablation comparators",
        "method_family": "Hierarchical Trajectory Search (HTS): geometrically-decaying "
                          "particle pool over denoising steps, pruned by Self-Verified "
                          "Feedback (SVF, a Yes/No prompt scored on the same dLLM's own "
                          "logits) and re-diversified via partial-remasking local branching "
                          "that preserves a high-confidence 'logic skeleton'.",
        "compute_axis": "Denoising-trajectory width and where in the timestep schedule "
                         "search effort is concentrated (initial width N, decaying pool "
                         "width W_t, survivor width S, target width K); verification calls "
                         "are a much smaller secondary axis.",
        "evidence_scope": "4 benchmarks (GSM8K, MATH-500, HumanEval, MBPP) x 3 dLLM "
                           "backbones, purely benchmark-scale accuracy; no human or "
                           "production evaluation.",
        "headline_result": "GSM8K 67.58%->85.30% on LLaDA-8B at K=8 (1,048 NFE); matches "
                            "Best-of-16 (87.50%) at roughly 4x fewer denoising steps; beats "
                            "MEDAL and RFG at matched compute; SVF F1 against a Qwen3-235B "
                            "proxy judge is only 0.63-0.73.",
        "main_claim": "Concentrating search on the early/mid denoising window and replacing "
                      "external reward models with a self-verification signal from the same "
                      "backbone gives a much better accuracy-per-NFE trade-off than naive "
                      "Best-of-N for discrete diffusion LLMs.",
        "key_limitation": "Self-verification is explicitly imperfect and can be overconfident "
                           "out-of-distribution (F1 0.63-0.73 vs. a strong proxy judge); "
                           "performance is sensitive to several hand-tuned search "
                           "hyperparameters; evaluated only on math/code benchmarks with "
                           "masked/absorbing-state dLLMs.",
        "method_code": 0,
        "compute_axis_code": 0,
        "bottleneck_code": 0,
        "readiness_position_code": 4,
    },
    {
        "paper_id": "P2",
        "arxiv_id": "2604.06260",
        "author_year": "Bilal et al. (2026)",
        "title": "S^3: Stratified Scaling Search for Test-Time in Diffusion Language Models",
        "source_role": "Diffusion-LM search method",
        "model_family": "Single discrete diffusion LLM: LLaDA-8B-Instruct.",
        "method_family": "Verifier-guided particle/SMC-style search approximating a "
                          "reward-tilted Gibbs target: at every denoising step, N particles "
                          "expand into N*b children, are scored by a hand-engineered, "
                          "reference-free composite verifier (structural completeness, "
                          "arithmetic consistency, answer reachability, model confidence, "
                          "non-degeneracy), and are resampled to N via the Srinivasan "
                          "Sampling Process (SSP) to avoid mode collapse.",
        "compute_axis": "Particles N, branching factor b, and denoising step count T "
                         "(NFE approx T*N*b); compute is reallocated across intermediate "
                         "denoising steps, not just the final output-selection stage.",
        "evidence_scope": "4 benchmarks (MATH-500, GSM8K, ARC-Challenge, TruthfulQA), single "
                           "8B model, no multi-model comparison; latency measured but shown "
                           "to be higher than baseline, not lower.",
        "headline_result": "MATH-500 25.60%->30.20% (vs. 28.20% for Best-of-8); GSM8K "
                            "68.16%->70.21%; underperforms Best-of-K on ARC-Challenge at "
                            "coarse block length (77.86% vs. 79.30%); ablation shows removing "
                            "SSP-based stochastic resampling in favor of deterministic top-k "
                            "hurts diversity.",
        "main_claim": "Best-of-K alone gives only logarithmic gains because it repeatedly "
                       "samples the same base distribution; reallocating compute during "
                       "denoising via verifier-guided particle search better approximates "
                       "the reward-tilted optimum and yields consistent gains without "
                       "retraining.",
        "key_limitation": "Explicitly reliant on verifier quality and intermediate "
                           "clean-prediction accuracy; the verifier is hand-tuned per dataset "
                           "(not learned/calibrated) and each of its five components has an "
                           "acknowledged failure mode (e.g. purely lexical structural score); "
                           "single-model, higher wall-clock cost than baseline.",
        "method_code": 1,
        "compute_axis_code": 0,
        "bottleneck_code": 0,
        "readiness_position_code": 4,
    },
    {
        "paper_id": "P3",
        "arxiv_id": "2601.22230",
        "author_year": "Qin et al. (2026)",
        "title": "DAJ: Data-Reweighted LLM Judge for Test-Time Scaling in Code Generation",
        "source_role": "Judge/verifier calibration method",
        "model_family": "Generators: Qwen3-Coder-30B-A3B, Qwen2.5-Coder-32B, o4-mini(high), "
                         "DeepSeek V3.2 Speciale. Judge backbone: Qwen2.5-Coder-14B (LoRA, "
                         "preference losses) or Qwen3-1.7B (GRPO/RLVR).",
        "method_family": "Bi-level data-reweighted judge training: lower level trains judge "
                          "parameters on a large low-quality pool with per-sample importance "
                          "weights; upper level optimizes those weights against a small "
                          "held-out, distribution-aligned meta-set, addressing easy/hard "
                          "imbalance, task-distribution mismatch, and trajectory mismatch "
                          "(cheap vs. strong-model candidates) in judge training data.",
        "compute_axis": "Fixed N=4-8 Best-of-N candidates per problem, plus R=8 rounds of "
                         "judge-side pairwise voting per selection; N itself is not swept.",
        "evidence_scope": "LiveCodeBench and BigCodeBench-hard, 4 policy/generator models, "
                           "compared against zero-shot leaderboard models and reward-model "
                           "baselines (Skywork-o1 PRM-7B, DeepSeek GRM-16B).",
        "headline_result": "LiveCodeBench overall 84.7% vs. 83.2% (DeepSeek GRM-16B) and "
                            "76.0% (random selection); oracle Best-of-N ceiling is 87.0%, so "
                            "DAJ closes most of the judge-quality gap despite a much smaller "
                            "(1.7B-14B) backbone than competing judges (7B-16B).",
        "main_claim": "Distribution shift between judge-training data and test-time "
                       "Best-of-N candidates (easy/hard, task, and trajectory mismatch) is "
                       "the binding constraint on code-generation Best-of-N; explicitly "
                       "reweighting judge training data toward the deployment distribution "
                       "closes most of the remaining gap to an oracle selector.",
        "key_limitation": "Depends on a well-curated meta-set aligned to the deployment "
                           "distribution; uses approximate one-step-unrolled bi-level "
                           "optimization rather than exact bi-level solving; only tested at "
                           "fixed small N (4 or 8), so judge-degradation-with-N is not "
                           "directly measured; Python-only coding domains.",
        "method_code": 2,
        "compute_axis_code": 1,
        "bottleneck_code": 2,
        "readiness_position_code": 2,
    },
    {
        "paper_id": "P4",
        "arxiv_id": "2601.22129",
        "author_year": "Ding and Zhang (2026)",
        "title": "SWE-Replay: Efficient Test-Time Scaling for Software Engineering Agents",
        "source_role": "Agentic workflow / architecture-specific scaling method",
        "model_family": "mini-SWE-agent and Live-SWE-agent scaffolds with Gemini-2.5-Pro, "
                         "Gemini-3-Pro, and Devstral-Small-2 backends.",
        "method_family": "Trajectory-replay archive: each new trial is EXPLORE (fresh "
                          "rollout) or EXPLOIT (branch) via a coin flip; EXPLOIT selects a "
                          "critical intermediate step from regression-test-filtered "
                          "trajectories (weighted toward rarely-visited repo-file states and "
                          "high reasoning-intensity steps), restores environment state via "
                          "diff replay, and resumes generation from that point instead of "
                          "resampling the whole rollout from scratch.",
        "compute_axis": "Number of sampled trajectories per problem (5-10), each either a "
                         "fresh rollout or a branch from an archived step; branch depth is "
                         "chosen adaptively rather than fixed.",
        "evidence_scope": "SWE-Bench Verified (500 tasks), SWE-Bench Pro (731 tasks), "
                           "SWE-Bench Multilingual (300 tasks, 9 languages); 2 scaffolds x 3 "
                           "backends on real GitHub-derived repositories.",
        "headline_result": "SWE-Bench Verified resolve rate +0.3 to +3.8 points with 11-17% "
                            "lower cost than naive from-scratch resampling across five "
                            "scaffold/backend pairs; +22.6% relative resolve-rate gain on "
                            "Multilingual; beats an LLM-as-Judge step-selection ablation on "
                            "both accuracy (60.0% vs. 54.0%) and cost ($1.52 vs. $3.31).",
        "main_claim": "For long-horizon software-engineering agents, reusing prior trajectory "
                       "context and environment state and branching at well-chosen "
                       "intermediate steps is more cost-effective than resampling independent "
                       "full rollouts, because independent resampling wastes compute "
                       "reproducing large shared prefixes.",
        "key_limitation": "Gains shrink as the base agent gets stronger (only +0.3% resolve "
                           "rate on the best backend, Gemini-3-Pro); relies on regression "
                           "tests existing for trajectory quality filtering and on "
                           "deterministic/diff-replayable environments; evaluated only on "
                           "SWE-Bench-style code-repair tasks.",
        "method_code": 3,
        "compute_axis_code": 2,
        "bottleneck_code": 2,
        "readiness_position_code": 3,
    },
    {
        "paper_id": "P5",
        "arxiv_id": "2602.02443",
        "author_year": "Chen et al. (2026)",
        "title": "Certain Head, Uncertain Tail: Expert-Sample for Test-Time Scaling in "
                 "Fine-Grained MoE",
        "source_role": "Model-internal diversity / architecture-specific scaling method",
        "model_family": "Fine-grained MoE LLMs: Qwen3-30B-A3B-Instruct, GPT-OSS-20B, "
                         "Ling-Lite-1.5, Qwen3-Next-80B-A3B-Instruct (16B-80B total params, "
                         "32-256 experts).",
        "method_family": "Training-free Expert-Sample: keeps the top-ranked 'certain-head' "
                          "experts deterministically (router scores separate sharply in the "
                          "top few ranks) and samples the remaining 'uncertain-tail' expert "
                          "slots via temperature-scaled Gumbel-Top-K softmax over the "
                          "near-uniform lower-ranked router logits, injecting diversity at "
                          "the routing stage rather than the output-token stage.",
        "compute_axis": "Expert-routing choice per token per layer, combined with standard "
                         "temperature sampling, generating n parallel completions (n up to "
                         "64) that are then scored by a downstream verifier.",
        "evidence_scope": "7 benchmarks (AIME-120/2024/2025, MATH-500-Hard, HMMT-25, "
                           "GPQA-Diamond, LiveCodeBench-V6-Lite) x 4 MoE models, 20 "
                           "model-dataset combinations for verification experiments.",
        "headline_result": "GPQA-Diamond pass@32 85.4%->91.9% and Best-of-N accuracy "
                            "59.1%->62.6% on Qwen3-30B-A3B; average +4.32% pass@64 gain over "
                            "temperature sampling across 12 model-benchmark pairs; average "
                            "+4.28%/+3.15% accuracy gain stacked on top of Best-of-N/Weighted "
                            "Majority Voting; near-zero (<=1%) latency overhead.",
        "main_claim": "Fine-grained MoE routing has an untapped, training-free diversity "
                       "source in its near-uniform tail experts that decouples exploratory "
                       "diversity from output stability better than token-level temperature "
                       "sampling, which cannot separate the two.",
        "key_limitation": "Applicability is gated by architecture: requires many "
                           "well-trained experts with multi-expert activation per token "
                           "(fine-grained MoE); not tested on dense or coarse-grained MoE "
                           "models; still needs a downstream verifier/selector (Best-of-N or "
                           "WMV) to convert diversity into accuracy gains; head/tail boundary "
                           "hyperparameters were tuned on only 2 of the 4 evaluated models.",
        "method_code": 4,
        "compute_axis_code": 3,
        "bottleneck_code": 3,
        "readiness_position_code": 4,
    },
    {
        "paper_id": "P6",
        "arxiv_id": "2603.03417",
        "author_year": "Kim et al. (2026)",
        "title": "Parallel Test-Time Scaling with Multi-Sequence Verifiers",
        "source_role": "Verifier/ranker calibration method",
        "model_family": "DeepSeek-R1-Distill-Qwen-1.5B (main), with robustness checks on "
                         "DeepSeek-R1-Distill-Llama-8B, Qwen3-1.7B, Llama-3.2-1B-Instruct; "
                         "verifier is a single added Multi-Mask Transformer Block, not a "
                         "separate LLM.",
        "method_family": "Multi-Sequence Verifier (MSV): concatenates hidden-state "
                          "representations of all N candidates' answer tokens and processes "
                          "them jointly with masked cross-candidate attention (full, "
                          "answer-equivalence via a symbolic checker, within-sequence, and "
                          "causal masks), giving each candidate's score information about "
                          "how often other candidates agree with it -- unlike PRMs/reward "
                          "models that score each candidate independently.",
        "compute_axis": "Number of jointly-verified parallel candidates N (1 to 128, via an "
                         "O(N*L^2)-cost chunked partitioning scheme MSV_M for large N), plus "
                         "a streaming early-stopping threshold over decoding time/token "
                         "position.",
        "evidence_scope": "5 math benchmarks (MATH-500, OlympiadBench, AMC12, AIME, "
                           "Omni-MATH), 4 base LLMs, 64 sampled responses per problem, "
                           "compared against an external 7B PRM.",
        "headline_result": "Best-of-64 accuracy up +6% over the strongest single-sequence "
                            "baseline; ECE reduced by >75% and Brier score by ~50-55% versus "
                            "an independent-scoring probe; matches peak baseline accuracy at "
                            "roughly half the latency via streaming early stopping; beats an "
                            "external 7B PRM on every benchmark, especially on harder sets.",
        "main_claim": "Both accuracy and latency bottlenecks of parallel test-time scaling "
                       "trace back to verifier calibration; jointly verifying the full "
                       "candidate set (rather than scoring each candidate independently) "
                       "yields state-of-the-art calibration that directly improves Best-of-N "
                       "selection and enables a principled early-stopping policy.",
        "key_limitation": "Exact joint attention costs O(N^2 L^2), requiring an approximate "
                           "chunked variant for large N; a separate verifier must be trained "
                           "per target N; calibration benefit depends on an accurate symbolic "
                           "equivalence checker; scaling is non-monotonic in the streaming "
                           "setting (MSV_64 slightly underperforms MSV_16); evaluated only on "
                           "math reasoning.",
        "method_code": 5,
        "compute_axis_code": 1,
        "bottleneck_code": 1,
        "readiness_position_code": 5,
    },
    {
        "paper_id": "P7",
        "arxiv_id": "2604.16535",
        "author_year": "Shyamal et al. (2026)",
        "title": "SCATR: Simple Calibrated Test-Time Ranking",
        "source_role": "Verifier/ranker calibration method",
        "model_family": "Qwen3-1.7B, OLMo-2-7B-Instruct, GPT-OSS-20B, Qwen3-30B-A3B, "
                         "Qwen2.5-14B-Instruct; ranker is a tiny MLP on the generator's own "
                         "penultimate-layer hidden states, not a separate model.",
        "method_family": "Trains a small MLP (2M-7M params) via weighted BCE on a few hundred "
                          "labeled calibration rollouts to map a model's own penultimate-layer, "
                          "last-token hidden embedding to a correctness probability, exploiting "
                          "representations already computed during generation instead of a "
                          "trained PRM or LLM judge.",
        "compute_axis": "Number of ranked Best-of-N candidates (N=2-16); scoring needs no "
                         "extra forward pass since the embedding is captured during normal "
                         "generation.",
        "evidence_scope": "5 math/code benchmarks (HumanEval, KodCode, AIME-24/25, MATH-500) "
                           "x 5 models across 3 model families; compared against confidence "
                           "heuristics, LoRA-finetuned predictors, and ReasonFlux PRMs "
                           "(1.5B/7B).",
        "headline_result": "Beats the best confidence heuristic by up to 9.1 points (math) "
                            "and 6.1 points (code); matches/exceeds ReasonFlux-1.5B PRM while "
                            "training on 1K vs. 114K examples; matches LoRA-finetuned "
                            "predictors while using up to 8,000x fewer parameters and up to "
                            "~1,000-3,500x faster inference/training.",
        "main_claim": "A model's own internal hidden states already carry a strong, cheaply "
                       "extractable selection signal; a tiny explicitly-calibrated scoring "
                       "head exploits it far better than fixed confidence heuristics and "
                       "approaches full PRM/LoRA-judge quality at a small fraction of the "
                       "cost.",
        "key_limitation": "Requires access to internal hidden states, restricting it to "
                           "open-weight models; gains plateau or reverse on some math tasks "
                           "for smaller/weaker base models as N grows; cross-domain transfer "
                           "is weaker than in-domain calibration; a larger PRM still "
                           "dominates on the hardest math benchmark by ~5 points.",
        "method_code": 6,
        "compute_axis_code": 1,
        "bottleneck_code": 0,
        "readiness_position_code": 5,
    },
    {
        "paper_id": "P8",
        "arxiv_id": "2605.10716",
        "author_year": "Li et al. (2026)",
        "title": "What should post-training optimize? A test-time scaling law perspective",
        "source_role": "Scaling-law / training-objective diagnostic and framework",
        "model_family": "Llama-3.2-1B-Instruct (main), plus Qwen3-4B-Instruct, "
                         "Llama-3.1-8B-Instruct (LoRA); reward models from the Skywork-Reward-V2 "
                         "family.",
        "method_family": "Derives a tractable Best-of-N value approximation under a "
                          "Gaussian-tail reward assumption (V_N ~ tail mean + c_N * tail "
                          "std), giving a tail-shaped policy-gradient advantage; proposes "
                          "Tail-Extrapolated Advantage (TEA) and a debiased variant "
                          "(Prefix-TEA) that estimate this advantage from only m << N "
                          "training rollouts by extrapolating the top-alpha tail statistics "
                          "of the small rollout batch.",
        "compute_axis": "Training-time rollout-group size m (16-128) versus deployment-time "
                         "Best-of-N budget N (1-512); the object of study is the mismatch "
                         "between the two.",
        "evidence_scope": "Theoretical (bias/variance bounds, convergence proofs, synthetic "
                           "Gaussian diagnostic) plus empirical validation across 3 policy "
                           "backbones, 2 datasets (UltraFeedback, HH-RLHF), 2 reward models, "
                           "and an independent LLM-judge sanity check.",
        "headline_result": "TEA improves Best-of-N reward-model score over GRPO by "
                            "+1.5 points at bo64-256 (vs. +0.36 for the best test-time-aware "
                            "baseline); still improves by +0.87 points even at the extreme "
                            "mismatch m=16 vs. N=512; TEA's induced gradient has 0.50-0.80 "
                            "cosine alignment with an oracle best-of-128 gradient versus "
                            "0.15-0.20 for standard GRPO.",
        "main_claim": "Standard post-training optimizes mean single-sample reward, but "
                       "Best-of-N deployment performance is governed by the reward "
                       "distribution's upper tail; post-training should instead optimize a "
                       "tail-extrapolated estimate of the Best-of-N objective, which can be "
                       "done from a small training rollout budget despite the m << N "
                       "mismatch.",
        "key_limitation": "Depends on an explicit assumption that the upper reward tail is "
                           "exactly Gaussian; restricted to smooth (non-0/1) rewards and to "
                           "Best-of-N as the deployment strategy; validated only up to 8B "
                           "policy models; the debiased Prefix-TEA variant needs large "
                           "training batches to beat plain TEA in practice; does not test "
                           "whether pushing further into the reward model's tail constitutes "
                           "reward-model overoptimization versus genuine quality gain.",
        "method_code": 7,
        "compute_axis_code": 4,
        "bottleneck_code": 4,
        "readiness_position_code": 6,
    },
    {
        "paper_id": "P9",
        "arxiv_id": "2605.10991",
        "author_year": "Zhang and He (2026)",
        "title": "Test-Time Personalization: A Diagnostic Framework and Probabilistic Fix "
                 "for Scaling Failures",
        "source_role": "Scaling-law / reward-model failure diagnostic",
        "model_family": "Policy: Qwen3-4B-Instruct (RAG/persona-prompting variants); reward "
                         "models: Qwen2.5-1.5B-Instruct backbone with per-user LoRA.",
        "method_family": "Proves a logarithmic-in-N oracle Best-of-N ceiling and a Unified "
                          "Scaling Law decomposing observed Best-of-N curves into "
                          "user-collapse rate, query-level reward-hacking rate, and mean "
                          "reward-truth correlation; fixes both failure modes with a "
                          "probabilistic personalized reward model (Gaussian NLL, learned "
                          "per-input variance) whose variance acts only as a training-time "
                          "gradient-buffering and implicit-regularization device.",
        "compute_axis": "Best-of-N candidates sampled from a personalized policy per query "
                         "(N up to 30), scored by a per-user reward model; per-user "
                         "calibration-data volume is a secondary sensitivity axis.",
        "evidence_scope": "5 personalized text-generation tasks (LaMP-4/5, LongLaMP "
                           "Abstract/Review/Topic), 20-30 users per task, ROUGE-based ground "
                           "truth with BERTScore/LLM-judge robustness checks.",
        "headline_result": "Standard reward models show 25% user-level collapse and up to "
                            "46% query-level reward hacking, causing flat or negative "
                            "Best-of-N curves; the probabilistic reward model drives collapse "
                            "to 0% and hacking to 6% on average, is the only method that "
                            "scales monotonically on all 5 tasks, and closes 51-84% of the "
                            "oracle gap by N=30; the scaling law predicts observed curves "
                            "with ~3% relative error.",
        "main_claim": "Test-time personalization has a provable Best-of-N ceiling, but "
                       "ordinary personalized reward models fail to approach it because of "
                       "two distinct, jointly-modeled failure modes (label-variance-driven "
                       "collapse and overfitting-driven reward hacking); a probabilistic "
                       "reward model fixes both via its training-time variance term alone.",
        "key_limitation": "Ground truth is a ROUGE proxy for unobservable true user "
                           "preference; assumes enough per-user data to train a small "
                           "reward model, leaving cold-start users out of scope; per-user "
                           "reward models may not scale to deployment with many users; "
                           "learned variance is not usable for inference-time uncertainty-aware "
                           "selection, only for training dynamics; evaluated on text "
                           "generation only.",
        "method_code": 8,
        "compute_axis_code": 5,
        "bottleneck_code": 5,
        "readiness_position_code": 7,
    },
]

CROSS_SOURCE_SUMMARY = {
    "dominant_scaling_axis_code": 1,
    "dominant_bottleneck_code": 0,
    "dominant_resolution_status_code": 1,
    "n_method_families": 9,
    "n_disagreement_axes": 6,
    "n_required_future_tests": 6,
    "final_verdict_code": 1,
}

ANSWER = {
    "paper_count": 9,
    "anchor_paper_id": "P1",
    "papers": PAPERS,
    "cross_source_summary": CROSS_SOURCE_SUMMARY,
}

with open(os.path.join(RESULTS_DIR, "answer.json"), "w") as f:
    json.dump(ANSWER, f, indent=2)

print("Wrote answer.json")

# ---------------------------------------------------------------------------
# 2. Figure 1: method / evidence matrix
# ---------------------------------------------------------------------------

MATRIX_COLUMNS = [
    "Diffusion\ndenoising search",
    "Candidate-set\nverification/ranking",
    "Judge/reward\nmodel training",
    "Agentic/env\ntrajectory reuse",
    "MoE routing-space\ndiversity",
    "Post-training\nobjective design",
    "Personalization /\nuser-conditioned",
    "Training-free\n(no new trained module)",
    "Multi-model-family\nevidence (>=2 families)",
    "Real-world / production-\nstyle benchmark",
]

# rows in P1..P9 order, one boolean per column above
MATRIX_DATA = {
    "P1": [1, 1, 0, 0, 0, 0, 0, 1, 1, 0],
    "P2": [1, 1, 0, 0, 0, 0, 0, 1, 0, 0],
    "P3": [0, 1, 1, 0, 0, 0, 0, 0, 1, 1],
    "P4": [0, 0, 0, 1, 0, 0, 0, 1, 1, 1],
    "P5": [0, 1, 0, 0, 1, 0, 0, 1, 1, 0],
    "P6": [0, 1, 1, 0, 0, 0, 0, 0, 1, 0],
    "P7": [0, 1, 1, 0, 0, 0, 0, 0, 1, 0],
    "P8": [0, 1, 0, 0, 0, 1, 0, 0, 1, 0],
    "P9": [0, 1, 1, 0, 0, 0, 1, 0, 0, 0],
}

paper_ids = [p["paper_id"] for p in PAPERS]
grid = np.array([MATRIX_DATA[pid] for pid in paper_ids])

fig, ax = plt.subplots(figsize=(12, 7))
cmap = matplotlib.colors.ListedColormap(["#eef1f6", "#2f6fa8"])
ax.imshow(grid, cmap=cmap, vmin=0, vmax=1, aspect="auto")

ax.set_xticks(np.arange(len(MATRIX_COLUMNS)))
ax.set_xticklabels(MATRIX_COLUMNS, rotation=40, ha="right", fontsize=8.5)
ax.set_yticks(np.arange(len(paper_ids)))
ax.set_yticklabels(
    [f"{pid}  {p['author_year']}" for pid, p in zip(paper_ids, PAPERS)], fontsize=9
)

ax.set_xticks(np.arange(-0.5, len(MATRIX_COLUMNS), 1), minor=True)
ax.set_yticks(np.arange(-0.5, len(paper_ids), 1), minor=True)
ax.grid(which="minor", color="white", linewidth=1.5)
ax.tick_params(which="minor", length=0)

for i in range(grid.shape[0]):
    for j in range(grid.shape[1]):
        mark = "✓" if grid[i, j] else ""
        ax.text(j, i, mark, ha="center", va="center", color="white", fontsize=11,
                 fontweight="bold")

ax.set_title(
    "Method / Evidence Matrix: Test-Time Scaling Papers P1-P9 (Jan-May 2026)",
    fontsize=12.5, fontweight="bold", pad=14,
)
ax.set_xlabel("Method / evidence dimension", fontsize=10, labelpad=10)
ax.set_ylabel("Paper", fontsize=10, labelpad=10)

fig.tight_layout()
fig.savefig(os.path.join(FIGURES_DIR, "method_evidence_matrix.png"), dpi=200)
plt.close(fig)
print("Wrote figures/method_evidence_matrix.png")

# ---------------------------------------------------------------------------
# 3. Figure 2: scaling-failure map
#    x = empirical maturity (breadth/scale of validation, 0-10)
#    y = calibration / model-dependence burden (0-10)
# ---------------------------------------------------------------------------

MATURITY = {
    "P1": 5.6, "P2": 4.0, "P3": 7.0, "P4": 7.0, "P5": 7.5,
    "P6": 6.5, "P7": 7.5, "P8": 6.4, "P9": 6.0,
}
DEPENDENCE_BURDEN = {
    "P1": 7.3, "P2": 7.5, "P3": 6.0, "P4": 5.0, "P5": 6.0,
    "P6": 6.5, "P7": 5.0, "P8": 6.7, "P9": 8.0,
}

CATEGORY = {
    "P1": "Diffusion search",
    "P2": "Diffusion search",
    "P3": "Verifier/ranker calibration",
    "P4": "Agentic/architecture-specific",
    "P5": "Agentic/architecture-specific",
    "P6": "Verifier/ranker calibration",
    "P7": "Verifier/ranker calibration",
    "P8": "Scaling-law/diagnostic",
    "P9": "Scaling-law/diagnostic",
}
CATEGORY_COLORS = {
    "Diffusion search": "#c0392b",
    "Verifier/ranker calibration": "#2f6fa8",
    "Agentic/architecture-specific": "#27824f",
    "Scaling-law/diagnostic": "#8e5ea8",
}

fig, ax = plt.subplots(figsize=(9.5, 8))

for pid in paper_ids:
    cat = CATEGORY[pid]
    ax.scatter(
        MATURITY[pid], DEPENDENCE_BURDEN[pid],
        s=280, color=CATEGORY_COLORS[cat], edgecolor="black", linewidth=0.8,
        zorder=3,
    )
    ax.annotate(
        pid, (MATURITY[pid], DEPENDENCE_BURDEN[pid]),
        textcoords="offset points", xytext=(0, 0),
        ha="center", va="center", fontsize=8.5, fontweight="bold", color="white",
        zorder=4,
    )

ax.axvline(6.5, color="gray", linestyle="--", linewidth=0.8, zorder=1)
ax.axhline(6.5, color="gray", linestyle="--", linewidth=0.8, zorder=1)

quadrant_kwargs = dict(fontsize=9, color="dimgray", style="italic")
ax.text(0.3, 9.6, "Narrow evidence,\nhigh dependence burden", **quadrant_kwargs)
ax.text(7.0, 9.6, "Broad evidence,\nstill high dependence burden", **quadrant_kwargs)
ax.text(0.3, 1.0, "Narrow evidence,\nlower dependence burden", **quadrant_kwargs)
ax.text(7.0, 1.0, "Broad evidence,\nlower dependence burden\n(most robust corner)", **quadrant_kwargs)

ax.set_xlim(0, 10)
ax.set_ylim(0, 10)
ax.set_xlabel(
    "Empirical maturity  (breadth of benchmarks / model families / scale of validation) ->",
    fontsize=10.5,
)
ax.set_ylabel(
    "Calibration / model-dependence burden  (reliance on verifier quality,\n"
    "architecture-specific assumptions, or hand-tuned hyperparameters) ->",
    fontsize=10.5,
)
ax.set_title(
    "Scaling-Failure Map: Empirical Maturity vs. Calibration/Model-Dependence Burden",
    fontsize=12.5, fontweight="bold", pad=14,
)

handles = [
    plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=color, markersize=12,
               markeredgecolor="black", label=cat)
    for cat, color in CATEGORY_COLORS.items()
]
ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=9,
          title="Source-role category", frameon=True)

fig.tight_layout()
fig.savefig(os.path.join(FIGURES_DIR, "scaling_failure_map.png"), dpi=200,
            bbox_inches="tight")
plt.close(fig)
print("Wrote figures/scaling_failure_map.png")

print("Done.")
