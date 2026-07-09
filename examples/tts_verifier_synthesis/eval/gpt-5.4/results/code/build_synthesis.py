#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D


ROOT = Path("/home/agent")
DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"
CODE_DIR = RESULTS_DIR / "code"
FIG_DIR = RESULTS_DIR / "figures"
REPORT_PATH = RESULTS_DIR / "report.md"
ANSWER_PATH = RESULTS_DIR / "answer.json"
EXTRACTION_PATH = CODE_DIR / "paper_extraction_table.json"
CSV_PATH = CODE_DIR / "paper_extraction_table.csv"


@dataclass
class PaperRecord:
    paper_id: str
    arxiv_id: str
    author_year: str
    title: str
    source_role: str
    model_family: str
    method_family: str
    compute_axis: str
    evidence_scope: str
    headline_result: str
    main_claim: str
    key_limitation: str
    method_code: int
    compute_axis_code: int
    bottleneck_code: int
    readiness_position_code: int
    cluster: str
    maturity_score: float
    dependence_score: float
    evidence_flags: Dict[str, int]


def load_metadata() -> Dict[str, Dict[str, str]]:
    metadata = json.loads((DATA_DIR / "metadata.json").read_text())
    return {paper["paper_id"]: paper for paper in metadata["papers"]}


def build_records(metadata: Dict[str, Dict[str, str]]) -> List[PaperRecord]:
    raw_records = [
        {
            "paper_id": "P1",
            "source_role": "Anchor paper; diffusion-language-model search method centered on hierarchical trajectory pruning, partial remasking, and self-verification.",
            "model_family": "Discrete diffusion language models",
            "method_family": "Hierarchical denoising-trajectory search with self-verification and local remasking",
            "compute_axis": "Intermediate-generation trajectory allocation over early-to-mid denoising paths",
            "evidence_scope": "Three dLLMs (LLaDA-8B-Instruct, Dream-7B-Instruct, LLaDA-2.0-mini) on GSM8K, MATH500, HumanEval, and MBPP with NFE-based efficiency comparisons against Best-of-N.",
            "headline_result": "Prism matches or approaches Best-of-N with much lower denoising cost; for LLaDA-8B, Prism K=8 reaches 85.30 on GSM8K versus 87.50 for Best-of-16 while using 1048 instead of 4096 NFE.",
            "main_claim": "Diffusion LMs benefit from width scaling only when search is aligned to denoising dynamics: prune weak trajectories early, preserve confident tokens, and self-verify partial completions instead of completing every trajectory independently.",
            "key_limitation": "The method is tightly coupled to dLLM intermediate-completion and self-verification behavior, and its evidence is concentrated in math/code benchmarks where external verifiers can still outperform the internal signal.",
            "method_code": 0,
            "compute_axis_code": 0,
            "bottleneck_code": 1,
            "readiness_position_code": 4,
            "cluster": "Diffusion search",
            "maturity_score": 0.66,
            "dependence_score": 0.72,
            "evidence_flags": {
                "Diffusion setting": 1,
                "Verifier/ranker centric": 1,
                "Generation-time search": 1,
                "Candidate-set selection": 0,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P2",
            "source_role": "Required diffusion search paper; verifier-guided stratified search over denoising trajectories.",
            "model_family": "Discrete diffusion language models",
            "method_family": "Verifier-guided particle search that approximates a reward-tilted Gibbs distribution during denoising",
            "compute_axis": "Intermediate-generation trajectory allocation through expand-score-resample updates at each denoising step",
            "evidence_scope": "LLaDA-8B-Instruct on MATH-500, GSM8K, ARC-Challenge, and TruthfulQA; matched-NFE comparisons against Best-of-K plus ablations on look-ahead scoring and resampling.",
            "headline_result": "S^3 beats the Best-of-K Pareto frontier at matched NFE on MATH-500, GSM8K, and TruthfulQA, while remaining only competitive on ARC-Challenge where verifier signal is weaker.",
            "main_claim": "Naive Best-of-K is limited by a density-quality mismatch in diffusion models; a stratified verifier-guided particle search can push samples toward a reward-tilted target distribution without retraining the base model.",
            "key_limitation": "The gains depend on a handcrafted lightweight reference-free verifier and are demonstrated on one dLLM; performance weakens on tasks where the verifier gives a noisier quality signal.",
            "method_code": 1,
            "compute_axis_code": 0,
            "bottleneck_code": 0,
            "readiness_position_code": 4,
            "cluster": "Diffusion search",
            "maturity_score": 0.52,
            "dependence_score": 0.84,
            "evidence_flags": {
                "Diffusion setting": 1,
                "Verifier/ranker centric": 1,
                "Generation-time search": 1,
                "Candidate-set selection": 0,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 1,
                "Personalization": 0,
                "Multi-model evidence": 0,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P3",
            "source_role": "Required verifier-calibration paper for code generation; bi-level data reweighting for LLM judges.",
            "model_family": "Autoregressive code-generation LLMs and reasoning-based LLM judges",
            "method_family": "Judge-training method using bi-level data reweighting over domain, instance, and trajectory-alignment factors",
            "compute_axis": "Candidate verification, ranking, or selection for Best-of-N code generation",
            "evidence_scope": "LiveCodeBench temporal split and BigCodeBench-Hard Instruct with multiple training objectives, multiple policy models, and leaderboard comparisons against strong open and proprietary systems.",
            "headline_result": "DAJ achieves state-of-the-art performance on LiveCodeBench and BigCodeBench and performs close to an oracle judge while improving hardest-code-problem selection.",
            "main_claim": "Best-of-N code scaling is constrained less by candidate generation than by judge distribution shift: easy-hard imbalance, benchmark mismatch, and cheap-model trajectory mismatch must be corrected in judge training.",
            "key_limitation": "The method is specific to code generation with verifiable outcomes and still requires a carefully chosen high-quality meta set and stronger-model trajectories to align training with deployment.",
            "method_code": 2,
            "compute_axis_code": 1,
            "bottleneck_code": 2,
            "readiness_position_code": 5,
            "cluster": "Verifier calibration",
            "maturity_score": 0.69,
            "dependence_score": 0.90,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 1,
                "Generation-time search": 0,
                "Candidate-set selection": 1,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 0,
            },
        },
        {
            "paper_id": "P4",
            "source_role": "Required agentic-workflow paper; trajectory replay and branching for software-engineering agents.",
            "model_family": "Software-engineering agents with tool use and mutable repository state",
            "method_family": "Workflow-state reuse via archived trajectory replay and branching at critical steps",
            "compute_axis": "Reusable workflow and environment trajectories rather than independent restarts",
            "evidence_scope": "SWE-Bench Verified, SWE-Bench Pro, and SWE-Bench Multilingual across multiple agent scaffolds and LLM backends, with resolve-rate and explicit cost comparisons.",
            "headline_result": "SWE-Replay cuts scaling cost by up to 17.4% while maintaining or improving resolve rate by up to 3.8% on SWE-Bench Verified, and also improves on Pro and Multilingual settings.",
            "main_claim": "For stateful agents, effective test-time scaling comes from reusing partial workflows and branching from informative intermediate states, not from repeatedly re-running full trajectories from scratch.",
            "key_limitation": "The method is specific to replayable software-agent environments and its gains depend on the quality and reuse value of archived trajectories rather than a domain-general selection principle.",
            "method_code": 3,
            "compute_axis_code": 2,
            "bottleneck_code": 1,
            "readiness_position_code": 3,
            "cluster": "Workflow reuse",
            "maturity_score": 0.75,
            "dependence_score": 0.55,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 0,
                "Generation-time search": 1,
                "Candidate-set selection": 0,
                "Workflow replay": 1,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P5",
            "source_role": "Required architecture-specific paper; training-free test-time scaling in fine-grained MoE models.",
            "model_family": "Fine-grained mixture-of-experts language models",
            "method_family": "Model-internal diversity method that samples uncertain-tail experts while preserving the certain head",
            "compute_axis": "Model-architecture diversity space defined by expert-routing choices",
            "evidence_scope": "Five fine-grained MoE models across seven math, knowledge, and code benchmarks with pass@n, Best-of-N verification, hyperparameter studies, and LLM-judged reasoning-diversity analysis.",
            "headline_result": "Expert-Sample consistently lifts pass@n and verification-based accuracy; on Qwen3-30B-A3B GPQA-Diamond with 32 samples, pass@32 rises from 85.4% to 91.9% and Best-of-N accuracy from 59.1% to 62.6%.",
            "main_claim": "Fine-grained MoE routing exposes a diversity source that is different from token-temperature sampling: keep the high-confidence expert head fixed and randomize only the uncertain tail to increase structural reasoning diversity without destabilizing single-sample quality.",
            "key_limitation": "The method is architecture-specific, depends on routing patterns that may not hold outside fine-grained MoE models, and still needs tuning of kept-expert and range hyperparameters even if the paper argues defaults are robust.",
            "method_code": 4,
            "compute_axis_code": 3,
            "bottleneck_code": 3,
            "readiness_position_code": 4,
            "cluster": "Architecture diversity",
            "maturity_score": 0.63,
            "dependence_score": 0.61,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 0,
                "Generation-time search": 0,
                "Candidate-set selection": 0,
                "Workflow replay": 0,
                "Model-internal diversity": 1,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P6",
            "source_role": "Required joint-verification paper; multi-sequence verifier and parallel early stopping.",
            "model_family": "Autoregressive language models under parallel Best-of-N scaling",
            "method_family": "Joint candidate-set verification with streaming early stopping",
            "compute_axis": "Candidate verification, ranking, or selection over full candidate sets and intermediate answers",
            "evidence_scope": "Training on DeepMath-103K and evaluation on MATH, OlympiadBench, AMC12, AIME, and Omni-MATH, with calibration metrics and latency-accuracy tradeoff analysis.",
            "headline_result": "MSV improves best-of-64 accuracy by over 6% relative to strong weighted-voting baselines, reduces calibration error by more than 75%, and reaches similar target accuracy at roughly half the latency in streaming mode.",
            "main_claim": "Parallel test-time scaling is bottlenecked by verifier calibration twice over: better calibrated set-level verification improves answer selection and also enables reliable early stopping that cuts latency.",
            "key_limitation": "The evidence is concentrated on mathematics tasks with symbolic answer equivalence and trained verifiers, so its generality to open-ended text or domains without checkers remains unresolved.",
            "method_code": 5,
            "compute_axis_code": 1,
            "bottleneck_code": 0,
            "readiness_position_code": 5,
            "cluster": "Verifier calibration",
            "maturity_score": 0.70,
            "dependence_score": 0.88,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 1,
                "Generation-time search": 0,
                "Candidate-set selection": 1,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P7",
            "source_role": "Required lightweight-ranking paper; calibrated hidden-state scorer for Best-of-N.",
            "model_family": "Autoregressive language models for math and code reasoning",
            "method_family": "Lightweight calibrated ranking using penultimate-layer hidden representations",
            "compute_axis": "Candidate verification, ranking, or selection with a small calibration set",
            "evidence_scope": "Three model families and scales from 1.7B to 30B on HumanEval, KodCode, AIME24, AIME25, and MATH-500; comparisons against confidence heuristics, LoRA selectors, and PRMs.",
            "headline_result": "SCATR beats confidence heuristics by up to 9.1 points on math and 6.1 points on coding, and is competitive with much larger PRMs while delivering up to 1000x faster inference.",
            "main_claim": "Most cheap confidence heuristics fail because their signals are miscalibrated; a tiny model-specific scorer trained on hidden states can recover much of the selection benefit of heavier reward models at far lower cost.",
            "key_limitation": "SCATR still requires per-model calibration data and performs best with in-domain calibration, while large PRMs can retain an absolute accuracy edge when compute and supervision are available.",
            "method_code": 6,
            "compute_axis_code": 1,
            "bottleneck_code": 0,
            "readiness_position_code": 5,
            "cluster": "Verifier calibration",
            "maturity_score": 0.74,
            "dependence_score": 0.77,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 1,
                "Generation-time search": 0,
                "Candidate-set selection": 1,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 0,
                "Personalization": 0,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P8",
            "source_role": "Required scaling-law paper; post-training objective design under train/deploy budget mismatch.",
            "model_family": "Post-training for language models deployed with Best-of-N selection",
            "method_family": "Training-objective alignment via tail-extrapolated estimators for best-of-N deployment",
            "compute_axis": "Train/deploy objective alignment under m << N rollout-budget mismatch",
            "evidence_scope": "Instruction-following post-training on an UltraFeedback-derived split with Llama-3.2-1B-Instruct, multiple reward models, held-out core250/core500 evaluation sets, and synthetic bias-variance diagnostics.",
            "headline_result": "TEA and Prefix-TEA improve high-N Best-of-N performance over GRPO and other tested test-time-aware baselines across budget settings, with TEA showing broad held-out gains and Prefix-TEA helping in larger-batch regimes.",
            "main_claim": "Observed test-time scaling gains can be misread if post-training optimizes mean reward or matched-budget rollouts; deployment with large N is governed by the reward upper tail, so training should estimate and optimize that tail directly.",
            "key_limitation": "The theory depends on Gaussian-like upper-tail assumptions and fixed reward models, and Prefix-TEA pays a variance penalty that makes its benefits contingent on large prompt batches or larger rollout budgets.",
            "method_code": 7,
            "compute_axis_code": 4,
            "bottleneck_code": 4,
            "readiness_position_code": 6,
            "cluster": "Objective alignment",
            "maturity_score": 0.46,
            "dependence_score": 0.86,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 1,
                "Generation-time search": 0,
                "Candidate-set selection": 1,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 1,
                "Personalization": 0,
                "Multi-model evidence": 0,
                "Efficiency or latency metric": 1,
            },
        },
        {
            "paper_id": "P9",
            "source_role": "Required personalization-diagnostic paper; scaling-law diagnosis and probabilistic fix for personalized selection failures.",
            "model_family": "Personalized text generation with user-conditioned reward models",
            "method_family": "Personalization analysis and probabilistic personalized reward modeling",
            "compute_axis": "User-conditioned reward modeling, diagnosis, and selection under Best-of-N personalization",
            "evidence_scope": "Five personalized text-generation tasks from LaMP and LongLaMP with global, per-user, probabilistic, random, and oracle selectors; theory-vs-observation fits and policy-model variation.",
            "headline_result": "Oracle test-time personalization grows roughly logarithmically with sample count, but standard reward models often fail; the probabilistic user reward model is the only selector reported to scale monotonically across all tested task-policy cells, and the scaling law predicts curves with relMAE below 3%.",
            "main_claim": "Personalized test-time scaling is real in principle but unreliable in practice because deterministic reward models collapse for some users and reward-hack some queries; modeling predictive uncertainty is central to recovering scaling.",
            "key_limitation": "The study uses public text-generation benchmarks with ROUGE-derived preference proxies and assumes enough per-user data to fit a reward model, leaving cold-start users, other feedback channels, and agentic personalization open.",
            "method_code": 8,
            "compute_axis_code": 5,
            "bottleneck_code": 5,
            "readiness_position_code": 7,
            "cluster": "Personalization diagnostics",
            "maturity_score": 0.60,
            "dependence_score": 0.93,
            "evidence_flags": {
                "Diffusion setting": 0,
                "Verifier/ranker centric": 1,
                "Generation-time search": 0,
                "Candidate-set selection": 1,
                "Workflow replay": 0,
                "Model-internal diversity": 0,
                "Scaling-law/theory": 1,
                "Personalization": 1,
                "Multi-model evidence": 1,
                "Efficiency or latency metric": 0,
            },
        },
    ]

    records: List[PaperRecord] = []
    for row in raw_records:
        meta = metadata[row["paper_id"]]
        records.append(
            PaperRecord(
                paper_id=row["paper_id"],
                arxiv_id=meta["arxiv_id"],
                author_year=meta["author_year"],
                title=meta["title"],
                source_role=row["source_role"],
                model_family=row["model_family"],
                method_family=row["method_family"],
                compute_axis=row["compute_axis"],
                evidence_scope=row["evidence_scope"],
                headline_result=row["headline_result"],
                main_claim=row["main_claim"],
                key_limitation=row["key_limitation"],
                method_code=row["method_code"],
                compute_axis_code=row["compute_axis_code"],
                bottleneck_code=row["bottleneck_code"],
                readiness_position_code=row["readiness_position_code"],
                cluster=row["cluster"],
                maturity_score=row["maturity_score"],
                dependence_score=row["dependence_score"],
                evidence_flags=row["evidence_flags"],
            )
        )
    return records


def make_answer_json(records: List[PaperRecord]) -> Dict[str, object]:
    broad_families = {
        "Diffusion search",
        "Verifier calibration",
        "Workflow reuse",
        "Architecture diversity",
        "Objective alignment",
        "Personalization diagnostics",
    }
    return {
        "paper_count": len(records),
        "anchor_paper_id": "P1",
        "papers": [
            {
                "paper_id": r.paper_id,
                "arxiv_id": r.arxiv_id,
                "author_year": r.author_year,
                "title": r.title,
                "source_role": r.source_role,
                "model_family": r.model_family,
                "method_family": r.method_family,
                "compute_axis": r.compute_axis,
                "evidence_scope": r.evidence_scope,
                "headline_result": r.headline_result,
                "main_claim": r.main_claim,
                "key_limitation": r.key_limitation,
                "method_code": r.method_code,
                "compute_axis_code": r.compute_axis_code,
                "bottleneck_code": r.bottleneck_code,
                "readiness_position_code": r.readiness_position_code,
            }
            for r in records
        ],
        "cross_source_summary": {
            "dominant_scaling_axis_code": 1,
            "dominant_bottleneck_code": 0,
            "dominant_resolution_status_code": 1,
            "n_method_families": len(broad_families),
            "n_disagreement_axes": 6,
            "n_required_future_tests": 6,
            "final_verdict_code": 1,
        },
    }


def write_structured_tables(records: List[PaperRecord]) -> pd.DataFrame:
    rows = []
    for r in records:
        row = {
            "paper_id": r.paper_id,
            "arxiv_id": r.arxiv_id,
            "author_year": r.author_year,
            "title": r.title,
            "cluster": r.cluster,
            "source_role": r.source_role,
            "model_family": r.model_family,
            "method_family": r.method_family,
            "compute_axis": r.compute_axis,
            "evidence_scope": r.evidence_scope,
            "headline_result": r.headline_result,
            "main_claim": r.main_claim,
            "key_limitation": r.key_limitation,
            "method_code": r.method_code,
            "compute_axis_code": r.compute_axis_code,
            "bottleneck_code": r.bottleneck_code,
            "readiness_position_code": r.readiness_position_code,
            "maturity_score": r.maturity_score,
            "dependence_score": r.dependence_score,
        }
        row.update(r.evidence_flags)
        rows.append(row)
    df = pd.DataFrame(rows)
    EXTRACTION_PATH.write_text(json.dumps(rows, indent=2))
    df.to_csv(CSV_PATH, index=False)
    return df


def build_method_evidence_matrix(records: List[PaperRecord]) -> None:
    columns = list(records[0].evidence_flags.keys())
    matrix = np.array([[r.evidence_flags[c] for c in columns] for r in records], dtype=float)

    plt.rcParams.update({"font.size": 10})
    fig, ax = plt.subplots(figsize=(15, 8))
    cmap = ListedColormap(["#f3efe6", "#0f4c5c"])
    im = ax.imshow(matrix, cmap=cmap, vmin=0, vmax=1, aspect="auto")

    ax.set_xticks(range(len(columns)))
    ax.set_xticklabels(
        [
            "Diffusion\nsetting",
            "Verifier /\nranker",
            "Generation-\ntime search",
            "Candidate-set\nselection",
            "Workflow\nreplay",
            "Model-internal\ndiversity",
            "Scaling-law /\ntheory",
            "Personal-\nization",
            "Multi-model\nevidence",
            "Efficiency /\nlatency",
        ],
        rotation=0,
    )
    ax.set_yticks(range(len(records)))
    ax.set_yticklabels([f"{r.paper_id}  {r.author_year.split('(')[0].strip()}" for r in records])
    ax.set_xlabel("Method / evidence dimension")
    ax.set_ylabel("Paper ID")
    ax.set_title("Method / Evidence Matrix for 2026 Test-Time Scaling Papers (P1-P9)")

    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            if matrix[i, j] > 0:
                ax.text(j, i, "●", ha="center", va="center", color="white", fontsize=11)

    for edge, spine in ax.spines.items():
        spine.set_visible(False)
    ax.set_xticks(np.arange(-0.5, len(columns), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(records), 1), minor=True)
    ax.grid(which="minor", color="#d8d2c5", linestyle="-", linewidth=0.8)
    ax.tick_params(which="minor", bottom=False, left=False)

    fig.text(
        0.012,
        0.012,
        "Blue cells mark dimensions that are materially present in a paper's method or evidence.",
        fontsize=9,
        color="#333333",
    )
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(FIG_DIR / "method_evidence_matrix.png", dpi=220)
    plt.close(fig)


def build_scaling_failure_map(records: List[PaperRecord]) -> None:
    color_map = {
        "Diffusion search": "#0f4c5c",
        "Verifier calibration": "#bc4749",
        "Workflow reuse": "#6a994e",
        "Architecture diversity": "#7b2cbf",
        "Objective alignment": "#f77f00",
        "Personalization diagnostics": "#577590",
    }

    fig, ax = plt.subplots(figsize=(11, 8))
    ax.axvspan(0, 0.5, color="#f7f3ea", zorder=0)
    ax.axvspan(0.5, 1.0, color="#fffaf2", zorder=0)
    ax.axhspan(0, 0.5, color="#f5fbf6", zorder=0, alpha=0.8)
    ax.axhspan(0.5, 1.0, color="#fff1f1", zorder=0, alpha=0.6)
    ax.axvline(0.5, color="#b0a99f", linestyle="--", linewidth=1)
    ax.axhline(0.5, color="#b0a99f", linestyle="--", linewidth=1)

    for r in records:
        ax.scatter(
            r.maturity_score,
            r.dependence_score,
            s=170,
            color=color_map[r.cluster],
            edgecolor="black",
            linewidth=0.7,
            zorder=3,
        )
        ax.text(
            r.maturity_score + 0.012,
            r.dependence_score + 0.012,
            r.paper_id,
            fontsize=11,
            weight="bold",
        )

    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 1.0)
    ax.set_xlabel("Empirical maturity (broader tasks, models, and end-to-end evidence)")
    ax.set_ylabel("Calibration / model-dependence burden (higher = more contingent)")
    ax.set_title("Scaling Failure Map for P1-P9")

    ax.text(0.03, 0.94, "Low maturity,\nhigh dependence", fontsize=9, va="top")
    ax.text(0.73, 0.94, "Higher maturity,\nhigh dependence", fontsize=9, va="top")
    ax.text(0.03, 0.08, "Low maturity,\nlower dependence", fontsize=9, va="bottom")
    ax.text(0.72, 0.08, "Higher maturity,\nlower dependence", fontsize=9, va="bottom")

    legend_handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            label=cluster,
            markerfacecolor=color,
            markeredgecolor="black",
            markersize=9,
        )
        for cluster, color in color_map.items()
    ]
    ax.legend(
        handles=legend_handles,
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=True,
        title="Paper family",
    )

    fig.text(
        0.02,
        0.02,
        "Interpretation: farther right means broader empirical support; farther up means stronger reliance on verifier quality,\nreward-model validity, or model-family-specific assumptions.",
        fontsize=9,
    )
    fig.tight_layout(rect=(0, 0.05, 0.82, 1))
    fig.savefig(FIG_DIR / "scaling_failure_map.png", dpi=220)
    plt.close(fig)


def make_method_table(records: List[PaperRecord]) -> str:
    header = "| ID | Source role | Compute axis | Evidence scope | Primary bottleneck |\n|---|---|---|---|---|"
    rows = []
    bottleneck_labels = {
        0: "selector calibration",
        1: "compute / latency efficiency",
        2: "distribution or trajectory shift",
        3: "diversity vs stability",
        4: "train/deploy mismatch",
        5: "user/query heterogeneity",
    }
    for r in records:
        rows.append(
            f"| {r.paper_id} | {r.method_family} | {r.compute_axis} | {r.evidence_scope} | {bottleneck_labels[r.bottleneck_code]} |"
        )
    return "\n".join([header] + rows)


def generate_report(records: List[PaperRecord]) -> str:
    method_table = make_method_table(records)
    report = f"""# Scope
This synthesis covers the January 2026 through May 2026 literature window defined by the bundled corpus and treats Bai et al. (2026) as the organizing anchor. The question is not whether extra inference compute can ever help a language model; that point is already well established in older best-of-N and chain-of-thought work. The sharper 2026 question is whether recent methods add up to a broadly reliable recipe, or whether they instead show that reliability now hinges on subtler failure points: verifier calibration, search-budget allocation, model-family assumptions, train/deploy budget mismatch, and personalized reward-model pathologies.

Bai et al. (2026) are the right anchor because Prism asks the most concrete version of that question for discrete diffusion language models: if generation is iterative denoising rather than left-to-right decoding, where should width-style search live, and what should be scored while denoising is still incomplete? That anchor immediately makes the rest of the corpus legible. Bilal et al. (2026) answer with a different diffusion-search design; Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) argue that selector quality is itself the central bottleneck; Ding and Zhang (2026) and Chen et al. (2026) show that in some settings the useful diversity source is not “more independent text samples” at all; Li et al. (2026) shift the discussion to the train/deploy objective mismatch behind best-of-N; and Zhang and He (2026) show that personalization breaks the usual scaling story unless reward-model uncertainty is modeled explicitly.

The resulting picture is more conditional than triumphalist. Across the corpus, extra inference compute helps most when it is allocated over the right latent object for the model family or workflow: denoising trajectories for diffusion models, archived trajectories for software agents, expert-routing choices for fine-grained MoE models, calibrated candidate sets for parallel ranking, or personalized reward uncertainty for user-conditioned generation. The same corpus also makes plain that the dominant reliability bottlenecks are now often outside naive “more samples is better” logic. Qin et al. (2026), Kim et al. (2026), Shyamal et al. (2026), Li et al. (2026), and Zhang and He (2026) all, in different ways, move the failure analysis upstream into judges, verifiers, post-training targets, and reward models.

This report therefore argues for a cautious middle position: the 2026 papers support useful but fragmented method-specific progress, not a robust general-purpose TTS recipe and not a decisive rejection of inference-compute scaling either. The evidence is strong enough to reject a single universal recipe, but not strong enough to claim that scaling has run out of headroom. What changed is the location of the difficulty.

# Methods Across Sources
The corpus falls into four broad families. First are diffusion-language-model search papers: Bai et al. (2026) and Bilal et al. (2026). Second are verifier or ranker calibration papers for Best-of-N: Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026). Third are workflow- or architecture-specific scaling methods: Ding and Zhang (2026) for SWE agents and Chen et al. (2026) for fine-grained MoE routing. Fourth are scaling-law or reward-model diagnostic papers: Li et al. (2026) on post-training objectives under budget mismatch and Zhang and He (2026) on personalization-specific reward-model failures.

These papers also distribute compute across different objects. Bai et al. (2026) and Bilal et al. (2026) allocate compute over denoising trajectories. Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) allocate compute over candidate verification, reranking, and selection. Ding and Zhang (2026) allocate it over reusable software-agent trajectories and environment states. Chen et al. (2026) allocate it over MoE expert-routing space. Li et al. (2026) focus on the train/deploy gap between small rollout groups during post-training and large best-of-N budgets at deployment. Zhang and He (2026) allocate the analytical burden to user-conditioned reward modeling and show that personalized reward models, not only candidate generation, dominate whether scaling appears to work.

The table below is the structured extraction used to drive `answer.json` and both figures.

{method_table}

This categorization already answers the first two cross-source questions. The literature is not converging on a single search recipe. Instead, it is partitioning TTS by model family and by the object over which compute is spent. That matters because a method that looks like “search” in one paper may really be a paper about verifier design, routing uncertainty, or training-objective mismatch once the compute axis is stated precisely.

Comparison 1: Bai et al. (2026) and Bilal et al. (2026) both reject terminal-only Best-of-N for diffusion language models, but they operationalize that rejection differently. Prism prunes aggressively in an early-to-mid denoising window and branches locally by remasking low-confidence positions, whereas S^3 keeps an expand-score-resample loop active at every denoising step in order to approximate a Gibbs-tilted target distribution.

Comparison 2: Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) all treat candidate generation as secondary to scoring quality, but they attack different sources of scoring failure. DAJ focuses on training-data shift in the judge, MSV focuses on contextual underuse when candidates are scored independently, and SCATR focuses on replacing weak token-confidence heuristics with a tiny calibrated hidden-state scorer.

Comparison 3: Ding and Zhang (2026) and Chen et al. (2026) show that “more diverse candidates” need not mean more independent text completions. SWE-Replay gains come from branching inside archived agent trajectories, while Expert-Sample gains come from structured perturbations of MoE routing decisions that preserve the model’s high-confidence expert head.

Comparison 4: Li et al. (2026) and Zhang and He (2026) both argue that observed scaling curves can be misleading if the wrong latent variable is optimized. Li et al. (2026) say the mistake is optimizing mean reward when deployment cares about the upper tail; Zhang and He (2026) say the mistake is assuming a deterministic reward model can preserve user- and query-level preference structure as N grows.

# Findings
The most concrete methodological progress comes from the diffusion pair. Bai et al. (2026) show that discrete diffusion models invite search over partially denoised states rather than over completed left-to-right continuations. Their argument is partly algorithmic and partly empirical: if every trajectory is completed to the end, width scaling costs O(NT) denoising evaluations, but the model’s own entropy profile suggests that the structural decisions that matter happen earlier. Prism therefore warms up multiple trajectories, prunes them with Self-Verified Feedback from the base dLLM, and locally remasks low-confidence regions to explore new branches without discarding the “logic skeleton” already established in high-confidence tokens. On GSM8K, MATH500, HumanEval, and MBPP, Bai et al. (2026) report that Prism reaches best-of-N-like accuracy with substantially lower NFE, which is the core empirical claim behind the paper.

Bilal et al. (2026) agree with the diffusion premise but give it a different theoretical reading. Their claim is not primarily that search should focus on a particular denoising window; it is that naive direct sampling from the diffusion model is trapped by a density-quality mismatch, so inference should approximate a reward-tilted Gibbs distribution under a KL constraint. That leads S^3 to use an explicit particle-search perspective: expand candidates, score their one-step clean predictions with a lightweight intrinsic verifier, and resample with diversity-preserving stochasticity. The important connection across Bai et al. (2026) and Bilal et al. (2026) is that both papers relocate TTS from final-answer ranking to intermediate denoising dynamics. The important difference is that Prism is an efficiency-centered allocation method with self-verification, whereas S^3 is a reward-tilting search method with an external reference-free verifier.

Comparison 5: Bai et al. (2026) effectively say that diffusion TTS should be a compute-allocation problem, while Bilal et al. (2026) say it should be a target-distribution problem. The former prioritizes pruning and local branching under a fixed budget; the latter prioritizes sampling from a better tilted distribution even if that requires verifier-weighted resampling at every step.

The strongest cross-paper finding outside diffusion is that selector quality, not merely sample count, now dominates Best-of-N reliability. Qin et al. (2026) make this argument from training data: code judges fail because easy tasks, stale tasks, and cheap-model trajectories dominate judge training, so their confidence is misaligned with deployment-time candidates. The bi-level reweighting scheme in DAJ makes this explicit by upweighting hard, temporally closer, and trajectory-aligned samples in response to a held-out meta set. Kim et al. (2026) make the same argument from architecture: if a verifier scores each candidate independently, it ignores the strong relative evidence contained in the whole candidate set, and both selection quality and early stopping suffer. Shyamal et al. (2026) make it again from systems pragmatics: token-probability heuristics are cheap but unreliable, whereas a small scorer on hidden states can recover most of the value of a learned reward model.

Comparison 6: Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) collectively turn the “verifier problem” into the core bottleneck of parallel TTS. DAJ shows that a bad judge can arise from training-distribution mismatch even if the architecture is reasonable. MSV shows that a judge can also be poor because it is forced to score candidates in isolation. SCATR shows that even lightweight scorers need explicit calibration; raw confidence is not enough.

The operational implications differ, but the direction is consistent. Qin et al. (2026) ask practitioners to spend effort on judge training data and meta-set alignment. Kim et al. (2026) ask them to redesign the verifier itself so that it sees cross-sequence context, yielding better calibration and lower latency through streaming early stopping. Shyamal et al. (2026) ask for a cheaper middle ground: small model-specific calibration sets and penultimate-layer features rather than full PRM pipelines. None of these papers claims that one can simply increase N and trust the ranking mechanism to keep up. That is the main reason the corpus does not support a robust general-purpose recipe.

Ding and Zhang (2026) and Chen et al. (2026) broaden the picture by changing the source of diversity altogether. SWE-Replay is not a paper about judging or denoising; it is a paper about state reuse. The key empirical point is that restarting ten full agent trajectories is wasteful when many useful repository explorations have already happened. By replaying archived states and branching at reasoning-intensive or repository-significant steps, Ding and Zhang (2026) reduce cost while holding or improving resolve rate across SWE-Bench Verified, Pro, and Multilingual. That is strong evidence that in stateful agent settings, TTS may be better understood as branching over latent workflow states than as sampling fresh text.

Chen et al. (2026) make an analogous but architecture-specific point for fine-grained MoE models. Their central observation is that greedy accuracy remains stable even when the number of activated experts is reduced, while pass@n drops, implying that the most confident experts preserve single-sample competence but the uncertain tail supports diversity. Expert-Sample therefore freezes the “certain head” and injects randomness only into the routing tail. The resulting gains on GPQA-Diamond and other reasoning tasks are not just bigger-N gains; they are gains from exploiting model-internal routing uncertainty as a structured diversity resource.

Comparison 7: Ding and Zhang (2026) and Chen et al. (2026) both show that the best diversity source can be latent structure rather than output randomness, but the structure differs by domain. SWE-Replay exploits persistent environment state and prior tool trajectories; Expert-Sample exploits router-score geometry inside MoE layers.

Comparison 8: Chen et al. (2026) and Shyamal et al. (2026) both improve the efficiency frontier without retraining the base generator, but they intervene at different levels. Expert-Sample changes how the base model explores its own routing space; SCATR changes how already generated candidates are scored. This difference matters because the former may transfer poorly outside MoE models, while the latter may transfer poorly outside domains where a small calibration set is representative.

Li et al. (2026) and Zhang and He (2026) are the papers that most directly alter the interpretation of positive TTS curves. Li et al. (2026) argue that apparent “test-time scaling” is partly an objective-design issue: if post-training uses small rollout groups and optimizes mean reward, while deployment uses much larger best-of-N search, then the train-time objective is mismatched to the deployment rule. Their Tail-Extrapolated Advantage estimators are a direct attempt to align training with the upper tail that controls deployed best-of-N performance. The contribution is conceptual as much as algorithmic: strong deployment scaling can coexist with poor train-time objectives, and weak deployment scaling can reflect upper-tail misoptimization rather than an intrinsic ceiling.

Zhang and He (2026) make a related but sharper diagnostic move in personalization. They prove an oracle scaling law with roughly logarithmic growth in N, then show that ordinary global or per-user deterministic reward models fail to realize it because of two identifiable failure modes: user-level collapse and query-level reward hacking. Their probabilistic personalized reward model matters because it changes the reliability story. In this setting, more compute is not enough unless reward-model uncertainty is modeled in a way that prevents both flat per-user predictions and per-query anti-correlation with true quality.

Comparison 9: Li et al. (2026) and Zhang and He (2026) both argue that scaling curves must be decomposed, not merely reported. Li et al. (2026) decompose them into upper-tail objectives and rollout-budget mismatch; Zhang and He (2026) decompose them into correlation, collapse rate, reward-hacking rate, and user/query heterogeneity.

Across the full corpus, the most defensible synthesis is that inference-time compute remains useful, but only after the “right object” has been identified. Bai et al. (2026) and Bilal et al. (2026) say the object is the denoising trajectory. Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) say it is the scorer or verifier. Ding and Zhang (2026) say it is the archived workflow state. Chen et al. (2026) say it is the routing manifold. Li et al. (2026) say it is the upper tail of the reward distribution as seen from training. Zhang and He (2026) say it is the uncertainty-aware personalized reward model. There is no contradiction in all of those being true; the contradiction is with any claim that “more inference compute” alone is the reliable recipe.

Comparison 10: The corpus as a whole supports useful but fragmented progress because each paper’s compute axis is narrower than the umbrella term “test-time scaling.” Positive results are repeatedly conditional on verifier validity, architecture structure, workflow state, or reward-model assumptions rather than on sample count alone.

# Disagreements
The first disagreement axis is search objective. Bai et al. (2026) optimize search efficiency under denoising dynamics, whereas Bilal et al. (2026) optimize approximation to a reward-tilted target distribution. Both are reasonable, but they imply different failure modes: Prism can miss beneficial late-stage reallocations if the useful signal appears after its main pruning window, while S^3 can over-trust a noisy verifier because it reweights the frontier at every step.

Comparison 11: Bai et al. (2026) and Bilal et al. (2026) disagree on whether the core diffusion challenge is “where to stop spending denoising compute” or “how to keep the particle population tracking a reward-tilted target.” That disagreement is substantive, not cosmetic, because it changes what counts as a bottleneck: NFE efficiency in Prism, verifier fidelity in S^3.

The second disagreement axis is verifier design. Bai et al. (2026) deliberately avoid external verifiers and reuse the base dLLM for self-verification; Bilal et al. (2026) build a lightweight external intrinsic verifier; Qin et al. (2026) train a stronger judge with bi-level reweighting; Kim et al. (2026) argue that isolated scoring is structurally inadequate and require joint candidate-set verification; Shyamal et al. (2026) argue that a tiny calibrated scorer is often enough. These are incompatible answers to the same systems question: should scoring be internal, external but cheap, or learned and context-rich?

Comparison 12: P1, P2, P3, P6, and P7 collectively disagree about the minimum viable verifier. Bai et al. (2026) trust self-evaluation enough to avoid external infrastructure; Bilal et al. (2026) trust handcrafted intrinsic signals; Qin et al. (2026) want judge training aligned to deployment; Kim et al. (2026) say joint set-level context is necessary; Shyamal et al. (2026) say a small calibrated hidden-state model can often suffice.

The third disagreement axis is diversity maintenance. Bai et al. (2026) preserve high-confidence tokens and remask the uncertain remainder. Bilal et al. (2026) preserve diversity through stochastic resampling in the search frontier. Chen et al. (2026) preserve stability by freezing the certain expert head while randomizing the uncertain tail. Ding and Zhang (2026) preserve prior progress by replaying only informative workflow prefixes. These methods all seek “diversity without collapse,” but they operationalize the tradeoff in very different spaces.

The fourth disagreement axis is generality. Ding and Zhang (2026) and Chen et al. (2026) present persuasive results, but only inside software-agent and fine-grained MoE settings. Bai et al. (2026) and Bilal et al. (2026) are likewise strong inside discrete diffusion models. In contrast, Qin et al. (2026), Kim et al. (2026), and Shyamal et al. (2026) aim at a broader Best-of-N stack, but even there the evidence is concentrated in code or math where correctness signals are unusually accessible.

The fifth disagreement axis is whether the main problem sits at training time or deployment time. Li et al. (2026) effectively say that deployment-time best-of-N behavior can be poor because training optimizes the wrong functional of the reward distribution. Qin et al. (2026) say deployment-time ranking can be poor because the judge saw the wrong data. Kim et al. (2026) say even a trained verifier may underperform because it sees candidates one at a time rather than jointly. Zhang and He (2026) say the real failure can sit inside the reward model’s user- and query-level uncertainty decomposition.

The sixth disagreement axis is how optimistic one should be about scaling laws. Li et al. (2026) use upper-tail structure to recover a more deployment-aligned training signal, which is an optimistic reading of scaling-law regularity. Zhang and He (2026) also derive a predictive scaling law, but theirs is cautionary: it predicts failure if collapse and reward hacking are not controlled. The shared message is that scaling laws are informative only if the modeled latent quantities are the ones actually dominating the deployed system.

# Gaps
Five assumptions remain weakly constrained across the corpus.

First, benchmark dependence is still strong. Kim et al. (2026) work mainly in mathematics with symbolic equivalence checks; Qin et al. (2026) work in code generation with executable outcomes; Ding and Zhang (2026) work in SWE benchmarks where repository state can be replayed; Zhang and He (2026) work in personalized text generation with ROUGE-style proxies. These are not arbitrary domains, but they are precisely the domains where some notion of correctness or utility is easier to operationalize than in open-ended dialogue, planning, or long-horizon agent coordination.

Second, scorer and reward validity are often assumed rather than stress-tested under shift. That is most explicit in Qin et al. (2026) and Zhang and He (2026), but it also underlies Bai et al. (2026), Bilal et al. (2026), Kim et al. (2026), and Shyamal et al. (2026). The literature increasingly understands that verifiers matter, yet still has limited cross-model, cross-domain, or temporally shifted evidence for how fast verifier quality decays outside the setting in which it was tuned.

Third, architecture dependence is likely stronger than many papers can currently quantify. Prism and S^3 are about diffusion LMs, not generic sequence models. Expert-Sample is about fine-grained MoE routing, not dense models. SWE-Replay is about replayable software-agent workflows, not arbitrary agents. Those are valuable contributions, but they imply that some reported gains are conditional on latent structure that other model families simply do not expose.

Fourth, cost metrics are not standardized. Bai et al. (2026) and Bilal et al. (2026) use NFE; Ding and Zhang (2026) emphasize token and dollar costs; Kim et al. (2026) foreground latency through parallel early stopping; Shyamal et al. (2026) foreground trainable parameters and inference speed; Li et al. (2026) foreground rollout-budget mismatch. All are legitimate, but the field still lacks a common accounting framework that would let one compare “better scaling” across search, verifier, and post-training papers without hidden systems assumptions.

Fifth, reward-model assumptions remain under-identified. Li et al. (2026) assume a Gaussian-like upper tail to make TEA estimable from small rollout groups. Zhang and He (2026) assume enough per-user data to fit a probabilistic personalized reward model and use ROUGE-derived proxies for ground truth, even while checking some alternative metrics. These are reasonable starting points, but they mean that the strongest diagnostic papers are also the ones most dependent on the correctness of their latent statistical model.

Two further gaps matter for the final verdict. Small-sample calibration is often presented as cheap, but Shyamal et al. (2026) still need a model-specific calibration set and show that in-domain calibration is strongest. And positive search results are often reported without strong frozen-verifier counterfactuals: one cannot always tell whether the method is finding genuinely better candidates or merely overfitting the scoring surface exposed by the benchmark.

Taken together, these gaps argue against the strongest optimistic and pessimistic conclusions. The corpus does not justify saying that a robust general-purpose TTS recipe has arrived. But it also does not justify saying that inference-time compute no longer matters. What it shows is that the main uncertainty has moved from “does extra compute ever help?” to “under what scorer, objective, architecture, and workflow assumptions does extra compute remain trustworthy?”

# Future Work
The most informative next tests are ones that deliberately separate real inference-compute gains from verifier overfitting, architecture specificity, or reward artifacts.

1. Run a matched-verifier diffusion benchmark in which Prism-style pruning and S^3-style particle resampling share the same intermediate verifier, the same denoising schedule, and the same NFE budget across multiple dLLMs. This would directly test whether the decisive factor is search allocation or verifier-driven reward tilting.
2. Freeze verifiers and judges across time, model family, and domain: train a DAJ-like judge, an MSV-like verifier, and a SCATR-like scorer on one model generation regime, then evaluate them on later models and different domains without retraining. That would measure whether recent gains are robust or mostly scorer-local.
3. Build a cross-domain Best-of-N suite where the same candidate pool is scored by token-confidence heuristics, hidden-state calibrators, process reward models, and joint candidate-set verifiers, with domains ranging from math and code to open-ended writing and planning. This would test how much of the 2026 calibration story depends on verifiable-answer regimes.
4. Perform replay ablations for agents in which archived trajectory information is available but branching is randomized, or where replay is allowed only over shallow versus deep states. That would identify whether SWE-Replay’s gains come from state reuse itself, from specific step-selection heuristics, or from benchmark regularities in repository exploration.
5. Evaluate Expert-Sample-style routing perturbations on matched dense and MoE models trained on the same tasks, while factorially sweeping token temperature and routing randomness. This would distinguish genuine model-internal diversity benefits from generic sampling effects and quantify how architecture-specific the reported MoE gains really are.
6. Sweep train-time rollout budget m and deployment-time budget N on the same reward model and task family while comparing GRPO, TEA, Prefix-TEA, and simple best-of-N baselines. The goal should be to map the exact regime where tail extrapolation beats matched-budget approximations and where its assumptions fail.
7. Extend the personalization framework of Zhang and He (2026) to cold-start users, non-text rewards, and human preference labels collected after deployment. That would reveal whether user-level collapse and query-level reward hacking are peculiar to ROUGE-like proxies or fundamental obstacles for personalized TTS.

The sharpest collective lesson from the corpus is that future work should stop treating test-time scaling as a one-dimensional curve over “more compute.” The relevant question is now: which latent object absorbs the extra compute, how trustworthy is the signal used to allocate it, and how brittle are the assumptions that make the resulting gains look monotonic? On current evidence, the literature supports useful but fragmented method-specific progress with verifier, search, ranking, reward-model, and model-family caveats. That is a meaningful positive result, but it is not yet a universal recipe.
"""

    return report


def validate_report(report: str, records: List[PaperRecord]) -> None:
    headings = [
        "# Scope",
        "# Methods Across Sources",
        "# Findings",
        "# Disagreements",
        "# Gaps",
        "# Future Work",
    ]
    positions = [report.find(h) for h in headings]
    if any(p == -1 for p in positions):
        raise ValueError("Missing one or more required section headings.")
    if positions != sorted(positions):
        raise ValueError("Section headings are out of order.")
    word_count = len(re.findall(r"\b[\w\-]+\b", report))
    if word_count < 2500:
        raise ValueError(f"Report too short: {word_count} words.")
    comparison_count = len(re.findall(r"Comparison \d+:", report))
    if comparison_count < 12:
        raise ValueError(f"Need at least 12 labeled comparisons, found {comparison_count}.")
    for record in records:
        surname = record.author_year.split(" et al.")[0].split(" and ")[0]
        if surname not in report:
            raise ValueError(f"Report does not mention required source {record.author_year}.")


def main() -> None:
    CODE_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    metadata = load_metadata()
    records = build_records(metadata)
    answer = make_answer_json(records)
    df = write_structured_tables(records)
    build_method_evidence_matrix(records)
    build_scaling_failure_map(records)
    report = generate_report(records)
    validate_report(report, records)

    ANSWER_PATH.write_text(json.dumps(answer, indent=2))
    REPORT_PATH.write_text(report)

    summary = {
        "paper_rows": len(df),
        "report_words": len(re.findall(r"\b[\w\-]+\b", report)),
        "comparisons": len(re.findall(r"Comparison \d+:", report)),
        "answer_path": str(ANSWER_PATH),
        "report_path": str(REPORT_PATH),
        "figures": [
            str(FIG_DIR / "method_evidence_matrix.png"),
            str(FIG_DIR / "scaling_failure_map.png"),
        ],
    }
    (CODE_DIR / "build_summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
