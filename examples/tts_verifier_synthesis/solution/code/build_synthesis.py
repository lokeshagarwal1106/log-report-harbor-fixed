#!/usr/bin/env python3
"""Reproducible builder for the TTS literature-synthesis deliverables.

Constructs the structured extraction (answer.json), the synthesis report
(report.md), and both synthesis figures from the structured tables below.
Run with RESULTS_DIR set (default /home/agent/results).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ANSWER = {
    "paper_count": 9,
    "anchor_paper_id": "P1",
    "papers": [
        {
            "paper_id": "P1",
            "arxiv_id": "2602.01842",
            "author_year": "Bai et al. (2026)",
            "title": "Prism: Efficient Test-Time Scaling via Hierarchical Search and Self-Verification for Discrete Diffusion Language Models",
            "source_role": "Anchor paper for diffusion-language-model test-time scaling; frames the need to move beyond autoregressive tree search when generation is iterative denoising.",
            "model_family": "Discrete diffusion language models including LLaDA 8B Instruct, Dream 7B Instruct, and LLaDA 2.0-mini.",
            "method_family": "Prism combines hierarchical trajectory search, early-to-mid denoising-window pruning, local branching through partial remasking, and self-verified feedback prompts.",
            "compute_axis": "Denoising trajectory search with dynamic pruning and reallocation of function evaluations rather than only increasing final-output samples.",
            "evidence_scope": "Math reasoning and code-generation benchmarks across three dLLMs, with a public arXiv release and code reference.",
            "headline_result": "Prism reports matching best-of-N quality with substantially fewer function evaluations on dLLMs including LLaDA, Dream, and LLaDA 2.0-mini.",
            "main_claim": "Width-style TTS can be made native to dLLMs by searching partial denoising trajectories and using self-verification before the final decoded sequence is fixed.",
            "key_limitation": "The method still depends on intermediate self-evaluation quality, benchmark-specific denoising schedules, and dLLM families for which partial remasking is meaningful.",
            "method_code": 0,
            "compute_axis_code": 0,
            "bottleneck_code": 1,
            "readiness_position_code": 0,
        },
        {
            "paper_id": "P2",
            "arxiv_id": "2604.06260",
            "author_year": "Bilal et al. (2026)",
            "title": "S^3: Stratified Scaling Search for Test-Time in Diffusion Language Models",
            "source_role": "Required comparison paper for dLLM search; provides an alternative to Prism through verifier-guided stratified denoising search.",
            "model_family": "Discrete diffusion language models, with reported experiments centered on LLaDA-8B-Instruct.",
            "method_family": "Stratified Scaling Search expands multiple denoising trajectories, uses a lightweight reference-free verifier, resamples promising candidates, and preserves frontier diversity.",
            "compute_axis": "Denoising trajectory search guided by interim verifier scores and diversity-preserving resampling during the generation process.",
            "evidence_scope": "Reasoning and QA benchmarks such as MATH-500, GSM8K, ARC-Challenge, and TruthfulQA with the base model and decoding schedule fixed.",
            "headline_result": "S^3 frames dLLM TTS as reward-tilted sampling over denoising paths and reports consistent gains for LLaDA-8B-Instruct without model retraining.",
            "main_claim": "Classical search over denoising trajectories can improve dLLM outputs because high-probability diffusion samples need not align with high-quality task solutions.",
            "key_limitation": "The approach inherits the reliability limits of a lightweight verifier and still needs broader evidence on verifier robustness, non-math tasks, and calibration under distribution shift.",
            "method_code": 1,
            "compute_axis_code": 0,
            "bottleneck_code": 0,
            "readiness_position_code": 1,
        },
        {
            "paper_id": "P3",
            "arxiv_id": "2601.22230",
            "author_year": "Qin et al. (2026)",
            "title": "DAJ: Data-Reweighted LLM Judge for Test-Time Scaling in Code Generation",
            "source_role": "Required verifier-calibration source; turns Best-of-N code generation into a problem of judge training under distribution shift.",
            "model_family": "Autoregressive code-generation LLMs and LLM-as-a-judge selection pipelines for sampled candidate programs.",
            "method_family": "Data-Reweighted LLM Judge uses verifiable rewards and bi-level data reweighting at domain or instance level to emphasize hard, in-distribution, and trajectory-aligned samples.",
            "compute_axis": "Candidate-set selection for Best-of-N code generation, where extra samples are only useful if the judge identifies the correct candidate.",
            "evidence_scope": "Code benchmarks including LiveCodeBench and BigCodeBench, with a focus on generalization under task and trajectory mismatch.",
            "headline_result": "DAJ reports state-of-the-art performance on LiveCodeBench and BigCodeBench by using data reweighting to train a better LLM judge for Best-of-N code generation.",
            "main_claim": "The main bottleneck in code TTS is not merely sampling enough candidate solutions but training a judge that survives easy/hard imbalance, benchmark mismatch, and cheaper-model trajectory mismatch.",
            "key_limitation": "The framework is specialized to verifiable code-generation settings and does not by itself solve verifier reliability for open-ended reasoning or personalized generation.",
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
            "source_role": "Required agentic workflow source; shifts TTS from independent answer sampling to reuse of partial software-engineering trajectories.",
            "model_family": "Modern LLM software-engineering agents operating over repositories, shell tools, tests, and intermediate exploration states.",
            "method_family": "SWE-Replay archives previous agent attempts, then dynamically chooses whether to explore from scratch or branch from critical intermediate steps without using noisy value-agent estimates.",
            "compute_axis": "Agent trajectory reuse and branching at repository-exploration states, rather than repeatedly restarting full SWE attempts.",
            "evidence_scope": "SWE-Bench Verified plus additional SWE-Bench Pro and multilingual evaluations for generality across software-engineering settings.",
            "headline_result": "SWE-Replay reports reducing costs by up to 17.4% while maintaining or improving SWE-Bench Verified performance by up to 3.8% over naive scaling.",
            "main_claim": "For agentic tasks, the reusable unit of test-time compute is an intermediate trajectory state, not just a final text candidate.",
            "key_limitation": "The approach is tied to tasks where previous trajectories expose reusable repository exploration; it may not transfer to single-shot reasoning or tasks without meaningful intermediate state.",
            "method_code": 3,
            "compute_axis_code": 2,
            "bottleneck_code": 1,
            "readiness_position_code": 3,
        },
        {
            "paper_id": "P5",
            "arxiv_id": "2602.02443",
            "author_year": "Chen et al. (2026)",
            "title": "Certain Head, Uncertain Tail: Expert-Sample for Test-Time Scaling in Fine-Grained MoE",
            "source_role": "Required architecture-specific source; shows that MoE routing uncertainty can be a controlled diversity source for TTS.",
            "model_family": "Fine-grained Mixture-of-Experts LLMs with many experts per layer and multi-expert activation per token.",
            "method_family": "Expert-Sample preserves the high-confidence routing head while sampling from the uncertain expert tail to increase candidate diversity without destabilizing core reasoning.",
            "compute_axis": "MoE expert-routing space rather than only token-temperature sampling or external verifier search.",
            "evidence_scope": "Math, knowledge-reasoning, and code tasks across fine-grained MoE models, including reported Qwen3-30B-A3B-Instruct results.",
            "headline_result": "Expert-Sample reports Qwen3-30B-A3B-Instruct GPQA-Diamond pass@32 improving from 85.4% to 91.9% and Best-of-N verified accuracy from 59.1% to 62.6%.",
            "main_claim": "The uncertain tail of expert routing contains useful diversity for multi-sample TTS, while the certain head preserves stable reasoning capability.",
            "key_limitation": "The method depends on fine-grained MoE routing structure and may not apply to dense models or MoE routers whose score distributions do not separate into a reliable head and uncertain tail.",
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
            "source_role": "Required verifier-infrastructure source; links candidate-set verification, calibration, and early stopping for parallel TTS.",
            "model_family": "Parallel Best-of-N language-model decoding with learned verifiers over sets of candidate solutions.",
            "method_family": "Multi-Sequence Verifier jointly processes all candidate solutions, models their interactions, and supports a streaming early-stopping variant.",
            "compute_axis": "Candidate-set verification and latency-aware early stopping in parallel test-time scaling.",
            "evidence_scope": "Parallel decoding and verifier-calibration experiments that compare set-aware verification with isolated candidate scoring.",
            "headline_result": "Multi-Sequence Verifiers report improved calibration and can reach the same target accuracy with around half the latency of isolated candidate scoring.",
            "main_claim": "Verifier calibration is a joint-candidate problem: selection and latency can both improve when the verifier sees the whole candidate set instead of scoring completions independently.",
            "key_limitation": "The approach adds a learned verifier component and depends on candidate-set distribution, streaming assumptions, and the quality of calibration data.",
            "method_code": 5,
            "compute_axis_code": 1,
            "bottleneck_code": 0,
            "readiness_position_code": 5,
        },
        {
            "paper_id": "P7",
            "arxiv_id": "2604.16535",
            "author_year": "Shyamal et al. (2026)",
            "title": "SCATR: Simple Calibrated Test-Time Ranking",
            "source_role": "Required lightweight-ranking source; tests whether small calibration sets and hidden representations can approximate stronger scorers for Best-of-N selection.",
            "model_family": "Autoregressive LLMs on coding and mathematical reasoning benchmarks with Best-of-N candidate pools.",
            "method_family": "SCATR trains a lightweight scorer on hidden representations from a small calibration set, aiming to outperform token log-probability confidence heuristics without full PRM cost.",
            "compute_axis": "Cheap calibrated ranking of candidate outputs after parallel sampling.",
            "evidence_scope": "Coding and math benchmarks, with comparisons to confidence baselines, LoRA fine-tuning, and process reward model baselines.",
            "headline_result": "SCATR reports improving confidence-based baselines by up to 9%, using up to 8000x fewer trainable parameters than LoRA, and enabling up to 1000x faster inference than some stronger scorers.",
            "main_claim": "A small calibrated hidden-state ranker can capture enough selection signal to make Best-of-N more efficient than confidence heuristics while avoiding heavy PRM training and serving costs.",
            "key_limitation": "The method still relies on calibration data that matches the target distribution and may not replace task-specific verifiers where correctness is deeply procedural or personalized.",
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
            "source_role": "Required scaling-law source; changes the question from which candidate to choose to what post-training objective should optimize under Best-of-N deployment.",
            "model_family": "Reward-optimized language models evaluated under Best-of-N deployment with reward models and limited training rollouts.",
            "method_family": "Tail-Extrapolated Advantage and Prefix-TEA estimate gradients for Best-of-N objectives when training has only m << N rollouts per prompt.",
            "compute_axis": "Post-training objective aligned to deployment-time upper-tail selection under train/deploy budget mismatch.",
            "evidence_scope": "Theoretical non-asymptotic error and convergence analysis plus instruction-following experiments across models, reward models, and datasets.",
            "headline_result": "Li et al. propose Tail-Extrapolated Advantage and Prefix-TEA for the m << N regime and report improved Best-of-N performance over GRPO and recent test-time-aware baselines.",
            "main_claim": "If deployment returns the best of N samples, post-training should target the reward distribution's upper tail rather than only mean single-sample reward.",
            "key_limitation": "The theory assumes structural reward-tail conditions and remains sensitive to reward-model quality; it is not a stand-alone guarantee that verifiers select semantically correct outputs.",
            "method_code": 7,
            "compute_axis_code": 4,
            "bottleneck_code": 4,
            "readiness_position_code": 6,
        },
        {
            "paper_id": "P9",
            "arxiv_id": "2605.10991",
            "author_year": "Zhang and He (2026)",
            "title": "Test-Time Personalization: A Diagnostic Framework and Probabilistic Fix for Scaling Failures",
            "source_role": "Required diagnostic source; shows how test-time scaling can fail in personalization even when oracle Best-of-N would improve utility.",
            "model_family": "Personalized policy models and personalized reward models for user-conditioned text generation.",
            "method_family": "A scaling-law decomposition of Best-of-N personalization curves plus a probabilistic personalized reward model that learns uncertainty to mitigate failure modes.",
            "compute_axis": "Personalized candidate generation and reward-model selection across users and queries.",
            "evidence_scope": "Theoretical oracle scaling result and personalization experiments across policy models and reward-model variants.",
            "headline_result": "Test-Time Personalization proves oracle utility grows logarithmically with N but diagnoses standard reward-model failures through user-level collapse and query-level reward hacking.",
            "main_claim": "Personalized TTS requires reward models whose uncertainty and correlations vary by user and query; otherwise more candidates can expose collapse or reward hacking rather than better personalization.",
            "key_limitation": "The probabilistic fix targets personalization settings and depends on observable reward uncertainty; it does not directly solve general mathematical or code-verification TTS.",
            "method_code": 8,
            "compute_axis_code": 5,
            "bottleneck_code": 5,
            "readiness_position_code": 7,
        },
    ],
    "cross_source_summary": {
        "dominant_scaling_axis_code": 1,
        "dominant_bottleneck_code": 0,
        "dominant_resolution_status_code": 1,
        "n_method_families": 9,
        "n_disagreement_axes": 6,
        "n_required_future_tests": 6,
        "final_verdict_code": 1,
    },
}

METHOD_COLUMNS = [
    "dLLM\ndenoising", "Verifier /\nranker", "Code /\nSWE", "MoE\nrouting", "Post-train\nobjective", "Personalized\nreward", "Latency /\nNFE", "Distribution\nshift", "Theory /\nlaw"
]
# 0 absent, 1 secondary, 2 primary
METHOD_MATRIX = np.array([
    [2, 1, 1, 0, 0, 0, 2, 0, 0],
    [2, 2, 0, 0, 0, 0, 1, 0, 1],
    [0, 2, 2, 0, 0, 0, 0, 2, 0],
    [0, 0, 2, 0, 0, 0, 2, 1, 0],
    [0, 1, 1, 2, 0, 0, 0, 0, 0],
    [0, 2, 0, 0, 0, 0, 2, 1, 0],
    [0, 2, 2, 0, 0, 0, 2, 1, 0],
    [0, 1, 0, 0, 2, 0, 0, 1, 2],
    [0, 1, 0, 0, 0, 2, 0, 2, 2],
], dtype=float)

MAP_POINTS = {
    "P1": (4.0, 3.2, "dLLM HTS"),
    "P2": (3.1, 3.8, "dLLM S3"),
    "P3": (3.8, 4.4, "judge shift"),
    "P4": (3.9, 2.8, "SWE replay"),
    "P5": (3.6, 3.1, "MoE route"),
    "P6": (3.4, 4.1, "set verifier"),
    "P7": (3.5, 3.7, "cal rank"),
    "P8": (2.7, 4.5, "tail obj"),
    "P9": (2.9, 4.8, "pers fail"),
}

REPORT_MD = """# Scope

Test-time scaling has become a useful phrase precisely because it is now too broad to mean one mechanism. In the 2026 papers in this corpus, extra inference compute is allocated to denoising paths, candidate pools, repository-agent trajectories, expert-routing choices, post-training rollout groups, and personalized reward-model selection. Bai et al. (2026) is the organizing anchor because Prism asks what happens when the default mental model of test-time scaling - left-to-right autoregressive search - is applied to discrete diffusion language models. The answer is that the search object changes. In a dLLM, a partial generation is not simply a prefix: it is a masked or partially denoised sequence that can be revised globally. Prism therefore searches trajectories inside the denoising process through pruning, remasking, and self-verified feedback, not merely through final-output sampling. Bilal et al. (2026) makes the same broad move but pushes a different design: verifier-guided stratified denoising search that treats generation as a reward-tilted sampling problem.

The rest of the corpus shows why the word "scaling" alone is not enough. Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) all frame Best-of-N success as a verifier or ranker problem. Ding and Zhang (2026) argue that software-engineering agents waste compute when every attempt restarts from scratch, because useful repository exploration can be replayed and branched. Chen et al. (2026) shifts the diversity source inside fine-grained MoE routing rather than outside the model through temperature. Li et al. (2026) asks what post-training should optimize if deployment will select the best of N samples. Zhang and He (2026) shows that personalization can have an oracle scaling law and still fail in practice because reward models collapse at the user level or hack at the query level.

The resulting synthesis question is not whether more inference compute can ever help. The corpus gives many cases where it does. The more demanding question is whether 2026 methods support a general-purpose, reliable test-time scaling recipe. The answer from this corpus is narrower: the papers show useful but fragmented progress, with the strongest evidence concentrated in method-specific regimes. The main reliability story is dominated by verifier calibration, search allocation, model-family assumptions, training/deployment budget mismatch, and domain-specific reward failures.

# Methods Across Sources

The structured extraction separates each source by model family, method family, compute axis, evidence scope, headline result, limitation, and readiness. This is necessary because a paper that improves dLLM denoising search and a paper that improves Best-of-N ranking are not interchangeable evidence for the same claim. P1 and P2 are diffusion-language-model search papers. P3, P6, and P7 are verifier/ranker papers. P4 is an agentic workflow paper. P5 is an architecture-specific MoE routing paper. P8 and P9 are scaling-law and reward-model diagnostic papers. Their shared vocabulary is test-time scaling, but their causal mechanisms differ.

Comparison 1: Bai et al. (2026) and Bilal et al. (2026) both reject naive final-output Best-of-K sampling for dLLMs, but they place the intervention at different points in the denoising process. Prism emphasizes hierarchical trajectory search in an early-to-mid denoising window, partial remasking, and self-verified feedback. S^3 emphasizes verifier-guided stratified expansion and resampling at denoising steps. The common lesson is that diffusion generation creates editable intermediate states; the disagreement is how much trust to place in self-verification versus an external lightweight reference-free verifier.

Comparison 2: Bai et al. (2026) and Qin et al. (2026) both need selection signals, but their selection targets differ. Prism scores intermediate or partial dLLM completions to allocate function evaluations. DAJ trains a judge to select among completed code candidates. The former is a search-control signal inside generation; the latter is a final-selection signal after sampling. Treating them as the same verifier problem would miss the temporal structure of dLLM generation.

Comparison 3: Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) form the verifier-calibration core of the corpus. DAJ says judge training suffers from easy/hard imbalance, task mismatch, and trajectory mismatch. MSV says verifiers should process candidates jointly because isolated scoring loses set-level calibration information. SCATR says a small calibrated hidden-state ranker can outperform cheap confidence heuristics without the cost of full process reward models. Together they imply that Best-of-N performance is often limited by ranking quality, not by the raw ability to sample more outputs.

Comparison 4: Ding and Zhang (2026) and Kim et al. (2026) both target efficiency, but in different compute geometries. MSV reduces latency by stopping parallel candidate generation once a set-aware verifier has enough confidence. SWE-Replay reduces cost by branching from useful prior agent states instead of restarting a repository workflow. Both are test-time scaling efficiency methods; only one is a candidate-set verifier, while the other is a trajectory-memory mechanism for agentic software engineering.

Comparison 5: Chen et al. (2026) differs from standard sampling papers because its diversity source is the MoE router. Expert-Sample preserves a high-confidence expert head and injects stochasticity in the uncertain expert tail. This is not just higher temperature at the token level. It is a structural claim about where reasoning stability and candidate diversity live in fine-grained MoE models. That makes P5 strong evidence for architecture-specific scaling, but weak evidence for dense-model scaling.

Comparison 6: Li et al. (2026) and Zhang and He (2026) both convert empirical scaling curves into diagnostic objects. Li et al. asks how to train when deployment optimizes the upper tail of the reward distribution but training can only afford m much less than N rollouts. Zhang and He asks why personalized reward models fail to realize the logarithmic oracle utility gain from more candidates. The shared insight is that scaling curves expose reward-model structure; the difference is that P8 uses that structure to design post-training estimators, while P9 uses it to diagnose user-level and query-level failures.

# Findings

The first finding is that dLLM test-time scaling is best treated as search over editable denoising trajectories. Bai et al. (2026) argues that autoregressive TTS assumptions are ill-suited to dLLMs because diffusion generation uses global bidirectional context and iterative denoising. Prism searches a hierarchy of trajectories, prunes and reallocates compute, and uses local branching with partial remasking to preserve high-confidence tokens while exploring alternatives. Bilal et al. (2026) reaches a compatible conclusion: naive Best-of-K repeatedly draws from the same base diffusion distribution, while stratified search can approximate a reward-tilted distribution that favors higher-quality outputs. The dLLM papers therefore do not simply add more samples. They create search procedures that exploit the ability to revise masked or uncertain parts of a sequence.

The second finding is that verifier quality is a first-class scientific object in 2026 TTS. Qin et al. (2026) shows that a judge trained on poorly matched data can fail even if the base model samples useful programs. Their data reweighting method tries to emphasize hard, in-distribution, and trajectory-aligned examples. Kim et al. (2026) shows that selection and latency are linked: a calibrated multi-sequence verifier can score a set of candidates jointly and support streaming early stopping. Shyamal et al. (2026) takes a cheaper path, learning a lightweight calibrated scorer from hidden representations. These three papers do not agree on the best verifier architecture, but they agree that the ranker is not an implementation detail. It is the mechanism through which extra inference compute becomes actual performance.

The third finding is that the unit of reusable test-time compute depends on the task. Ding and Zhang (2026) treats software-engineering attempts as trajectories through repository exploration, diagnosis, patching, and test execution. In that setting, restarting every attempt throws away useful intermediate state. SWE-Replay instead archives prior trajectories and branches at critical steps. Chen et al. (2026) moves even further from independent text samples: the reusable structure is inside a fine-grained MoE router. The certain head supplies stable reasoning; the uncertain tail supplies diversity. These papers make a general claim: TTS can be more efficient when the method identifies the real diversity-bearing structure of the task or model.

The fourth finding is that deployment-time Best-of-N changes what training should optimize. Li et al. (2026) argues that standard post-training objectives optimize single-sample mean reward, while deployment Best-of-N depends on upper-tail behavior. Their Tail-Extrapolated Advantage and Prefix-TEA estimators attempt to learn from small training rollout groups while targeting much larger deployment-time candidate pools. This matters for interpreting empirical scaling gains. If a policy is trained for mean reward but deployed with upper-tail selection, a good-looking Best-of-N curve may reflect accidental tail behavior rather than a principled objective.

The fifth finding is that personalization is a special stress test for TTS. Zhang and He (2026) proves an oracle ceiling: if selection were perfect, expected personalized utility would grow logarithmically with the number of candidates. Yet standard reward models can fail to realize that ceiling because they collapse for some users or become negatively correlated with true quality for some queries. This is important for the rest of the corpus because it shows a failure mode that cannot be fixed by sampling more candidates alone. When the selector is wrong in a user- or query-specific way, width scaling can expose the selector's failure rather than improve the output.

Comparison 7: P1 and P2 make the most positive case for search allocation. P3, P6, and P7 make the case that allocation is only as good as the verifier. P8 and P9 then explain why even a seemingly good verifier or reward model may need tail-aware or heterogeneity-aware diagnostics. The synthesis therefore moves from "search more" to "search where the generator is editable, rank with calibrated selection, and train or diagnose against the deployment objective."

Comparison 8: P3 and P7 offer two different cost-quality points for ranking. DAJ invests in a reasoning-based LLM judge trained with verifiable rewards and bi-level data reweighting. SCATR uses hidden representations and a small calibration set to build a lightweight ranker. DAJ is better aligned with verifiable code correctness; SCATR is attractive when serving cost and latency rule out heavy PRMs. The tradeoff is not universal: tasks with executable correctness feedback may justify a heavier judge, while broad math or coding benchmarks may benefit from cheap calibrated rankers.

Comparison 9: P6 and P7 disagree implicitly about whether candidate interactions must be modeled. MSV's design says yes: a verifier should jointly process all candidates because relative evidence among candidates improves calibration. SCATR's design says a simpler per-candidate scorer calibrated from hidden representations can still be effective and cheap. A robust future benchmark should compare these approaches on the same candidate pools and report not just accuracy but calibration curves and early-stopping behavior.

# Disagreements

The first disagreement axis is intermediate-search control versus final-output selection. Prism and S^3 act during diffusion denoising; DAJ, MSV, and SCATR mostly act on candidate outputs or candidate sets. Intermediate control can save function evaluations by abandoning weak denoising paths, but it risks pruning away paths that would later recover. Final selection preserves broad sampling but spends compute on complete candidates and can be limited by ranker calibration. The corpus does not settle which is generally better; it shows that the answer depends on whether the generator exposes editable intermediate states.

The second disagreement axis is self-verification versus external or trained verification. Bai et al. (2026) uses self-verified feedback prompts as part of Prism. Bilal et al. (2026) uses a lightweight reference-free verifier. Qin et al. (2026) trains a judge with data reweighting. Kim et al. (2026) trains a verifier to score candidate sets jointly. Shyamal et al. (2026) uses a small calibrated hidden-state scorer. These are materially different assumptions about where reliability comes from. Self-verification is cheap and model-native but may share the model's blind spots. Heavy judges may be more reliable on verifiable tasks but can overfit distributional quirks. Lightweight rankers may be efficient but require careful calibration.

The third disagreement axis is independent sampling versus structured diversity. Chen et al. (2026) argues that diversity in fine-grained MoE models can be injected into the uncertain tail of expert routing while preserving the certain head. Ding and Zhang (2026) argues that diversity in SWE agents can be produced by branching from archived intermediate states. These mechanisms differ from naive independent sampling. They suggest that TTS should identify the correct latent branching space: denoising masks for dLLMs, expert tails for MoEs, repository-exploration states for SWE agents, and candidate pools for standard autoregressive models.

The fourth disagreement axis is empirical benchmark improvement versus explanatory scaling law. P1-P7 mostly report method performance in particular settings. P8 and P9 ask why a scaling curve should have the shape it has. Li et al. (2026) focuses on upper-tail objectives under train/deploy budget mismatch. Zhang and He (2026) decomposes personalization scaling failures into user-level collapse and query-level reward hacking. These diagnostic papers do not invalidate the empirical methods. Instead, they warn that benchmark gains should be interpreted through the reward or verifier distribution, not just through final accuracy.

The fifth disagreement axis is generality versus specificity. SWE-Replay is compelling for repository-agent workflows but is not a general text-generation algorithm. Expert-Sample is compelling for fine-grained MoE models but not necessarily dense LLMs. Prism and S^3 are compelling for dLLMs but not necessarily autoregressive models. DAJ is compelling for verifiable code. The corpus therefore resists a single general-purpose TTS recipe. It supports a family of methods whose validity depends on the model architecture, task structure, and verifier availability.

The sixth disagreement axis is more compute versus safer compute. More samples can improve pass@N, but Zhang and He (2026) shows that personalization reward failures can make selection unreliable. Kim et al. (2026) shows that more candidates need not be worth the latency if a calibrated verifier can stop early. Li et al. (2026) shows that post-training should optimize upper-tail deployment behavior instead of assuming mean reward transfers. The corpus's strongest message is not "spend more compute" but "spend compute where the selection signal is calibrated and the target objective matches deployment."

Comparison 10: P8 and P3 expose different kinds of mismatch. DAJ addresses data and trajectory mismatch in judge training for code. TEA addresses the mismatch between small training rollout groups and large deployment-time Best-of-N. Both are about distribution shift, but one is a supervised/meta-learning problem for judges and the other is an objective-estimation problem for policy gradients.

Comparison 11: P9 is the sharpest cautionary source because it supplies an oracle-positive and reward-negative story at the same time. Oracle selection improves logarithmically with N, so TTS is not theoretically doomed. Yet standard reward models fail through user-level collapse and query-level reward hacking, so practical selection can fail. This dual result is the right lens for the whole corpus: positive oracle scaling is not enough; selector reliability determines realized scaling.

Comparison 12: P4 and P5 both show that TTS can be training-free or low-training in specialized structures. SWE-Replay reuses archived agent experience without relying on value agents. Expert-Sample uses router uncertainty without retraining. These are efficient, but their limitations are also structural: if the environment lacks reusable trajectories or the model lacks fine-grained expert routing, the methods lose their central lever.

# Gaps

At least five assumptions remain weakly constrained. First, verifier calibration remains under-tested outside benchmark distributions. DAJ targets distribution shift in code judges, MSV targets set-level calibration, and SCATR targets efficient ranking, but the field lacks common candidate pools where all three are compared under matched budgets, domains, and adversarial candidate mixtures. Second, dLLM search methods need broader validation across model families and tasks. Prism and S^3 are strong evidence that denoising trajectories are a useful search space, but the risk of pruning recoverable trajectories or over-trusting self-verification remains open.

Third, architecture-specific methods need transfer tests. Expert-Sample depends on fine-grained MoE routing score structure. The paper's certain-head and uncertain-tail analysis is plausible and useful, but a future synthesis should not treat it as evidence for dense models, sparse MoEs with different router behavior, or non-reasoning domains without additional experiments. Fourth, agentic trajectory reuse needs more failure-mode accounting. SWE-Replay is attractive because it reduces repeated repository exploration, but replaying experience can also amplify early mistaken assumptions if the branch point is chosen poorly or if archived trajectories encode stale repository understanding.

Fifth, post-training and deployment objectives remain misaligned. Li et al. (2026) provides a principled route to upper-tail optimization with m much smaller than N, but this relies on reward-tail assumptions and reward-model validity. Sixth, personalization remains a high-risk setting. Zhang and He (2026) shows that reward models can collapse for some users or hack some queries. A generic TTS benchmark that averages across users could hide precisely these failures.

A seventh gap is reporting. Several papers report accuracy, pass@N, cost, or latency, but a robust synthesis needs calibration curves, selection error analysis, diversity diagnostics, and negative examples. Without those, a method that improves a headline score may still be brittle. An eighth gap is reproducibility under shared compute accounting. NFE, number of candidates, verifier cost, judge training cost, replay storage, and calibration-set size should all be reported under one compute budget. Otherwise the phrase "efficient" is not comparable across methods.

# Future Work

The first future test should be a shared candidate-pool benchmark for verifiers. Generate fixed candidate sets for math, code, and reasoning tasks using the same base models, then evaluate DAJ-style judges, MSV-style set verifiers, SCATR-style hidden-state rankers, and self-verification under identical candidate pools. Report accuracy, calibration, latency, and failure cases rather than only final Best-of-N performance.

The second future test should compare Prism and S^3 on matched dLLM models, denoising schedules, NFE budgets, and verifier ablations. The key question is whether hierarchical trajectory pruning, local remasking, and stratified resampling produce different failure modes when early tokens are misleading but later denoising could recover.

The third future test should audit structured diversity sources. Compare token-temperature sampling, partial remasking, MoE expert-tail sampling, and agent-trajectory replay under a common diversity-quality metric. This would clarify when diversity should come from output sampling, model-internal routing, editable masks, or environment-state branching.

The fourth future test should evaluate train/deploy budget mismatch directly. Following Li et al. (2026), train policies or rankers with small rollout groups and deploy them with larger Best-of-N budgets. Report whether upper-tail estimators improve actual task success and whether reward-model errors distort the predicted scaling law.

The fifth future test should create personalization stress tests inspired by Zhang and He (2026). Average utility is not enough. The benchmark should report per-user and per-query scaling curves, user-level collapse rates, query-level reward-hacking rates, and whether probabilistic reward uncertainty prevents harmful selection.

The sixth future test should standardize compute accounting. For each method, count base-model samples, denoising NFEs, verifier calls, verifier training, calibration data, replay storage, and wall-clock latency. Only then can the community compare Prism-style search, S^3-style stratification, DAJ-style judge training, MSV early stopping, SCATR lightweight ranking, SWE-Replay branching, Expert-Sample routing, and TEA-style post-training on a common efficiency scale.

The final verdict is therefore cautious. The 2026 corpus supports useful but fragmented method-specific progress, not a robust general-purpose test-time scaling recipe. Extra inference compute is powerful when it is allocated to the right search space and paired with a calibrated selector. It is unreliable when the verifier is miscalibrated, the training objective optimizes the wrong part of the reward distribution, the model-family assumptions do not hold, or personalization-specific reward failures are hidden by aggregate metrics. The next step is not simply larger N; it is calibrated, architecture-aware, objective-aware, and user-aware scaling.
"""


def output_dir() -> Path:
    return Path(os.environ.get("RESULTS_DIR", "/home/agent/results"))


def make_method_evidence_matrix(out: Path) -> None:
    labels = [f"{p['paper_id']}\n{p['author_year'].split()[0]}" for p in ANSWER["papers"]]
    fig, ax = plt.subplots(figsize=(13, 7.5))
    im = ax.imshow(METHOD_MATRIX, aspect="auto", vmin=0, vmax=2)
    ax.set_xticks(range(len(METHOD_COLUMNS)))
    ax.set_xticklabels(METHOD_COLUMNS, rotation=35, ha="right")
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.set_title("2026 Test-Time Scaling Evidence Matrix")
    ax.set_xlabel("Evidence / method dimension (0 absent, 1 secondary, 2 primary)")
    ax.set_ylabel("Required source paper")
    for i in range(METHOD_MATRIX.shape[0]):
        for j in range(METHOD_MATRIX.shape[1]):
            val = int(METHOD_MATRIX[i, j])
            ax.text(j, i, str(val), ha="center", va="center", fontsize=9)
    cbar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cbar.set_ticks([0, 1, 2])
    cbar.set_ticklabels(["absent", "secondary", "primary"])
    fig.tight_layout()
    fig.savefig(out / "figures" / "method_evidence_matrix.png", dpi=180)
    plt.close(fig)


def make_scaling_failure_map(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(11, 7.5))
    groups = {
        "dLLM search": ["P1", "P2"],
        "Verifier/ranker": ["P3", "P6", "P7"],
        "Structured diversity": ["P4", "P5"],
        "Scaling-law diagnostics": ["P8", "P9"],
    }
    marker_cycle = ["o", "s", "^", "D"]
    for (label, ids), marker in zip(groups.items(), marker_cycle):
        xs = [MAP_POINTS[pid][0] for pid in ids]
        ys = [MAP_POINTS[pid][1] for pid in ids]
        ax.scatter(xs, ys, marker=marker, s=90, label=label)
        for pid in ids:
            x, y, note = MAP_POINTS[pid]
            ax.annotate(f"{pid}: {note}", (x, y), xytext=(6, 4), textcoords="offset points", fontsize=9)
    ax.set_xlim(2.3, 4.3)
    ax.set_ylim(2.4, 5.05)
    ax.set_xlabel("Empirical maturity / task grounding (higher = more directly benchmarked)")
    ax.set_ylabel("Calibration, model-dependence, or reward-failure burden (higher = more caution needed)")
    ax.set_title("Scaling-Failure Map for 2026 Language-Model TTS Papers")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="lower right", frameon=True)
    ax.text(2.35, 4.9, "High caution: selector or reward model can dominate scaling", fontsize=9)
    ax.text(2.35, 2.55, "Lower burden: more mature but still method-specific", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "figures" / "scaling_failure_map.png", dpi=180)
    plt.close(fig)


def write_outputs(out: Path) -> None:
    (out / "figures").mkdir(parents=True, exist_ok=True)
    (out / "answer.json").write_text(json.dumps(ANSWER, indent=2))
    (out / "report.md").write_text(REPORT_MD)
    make_method_evidence_matrix(out)
    make_scaling_failure_map(out)


def main() -> None:
    write_outputs(output_dir())


if __name__ == "__main__":
    main()
