# Literature Synthesis: Test-Time Scaling for Language Models Under Search, Verification, and Scaling-Law Failures

> **Execution mode:** Run this task end-to-end autonomously. Do not stop to
> ask for confirmation, do not print a draft for the user to run manually,
> and do not propose plans without executing them. Write all final artifacts
> to `/home/agent/results/`. Your turn ends only when every deliverable in
> the Deliverables section is on disk.
>
> **File-writing convention:** Write files directly from Python or via a
> single-step file write. Do not build files with chained `bash echo`
> appends or shell heredocs; quoting and escaping in those patterns is
> fragile and frequently produces broken files.

Placeholder citations, missing `answer.json` rows, generic textbook surveys, or discussion that does not integrate the specified source corpus will fail the checks.

## Scope of Synthesis

Test-time scaling (TTS) has become a major post-training and deployment-time strategy for improving language-model reasoning, code generation, personalization, and agentic workflows. However, the 2026 literature is no longer about a single recipe such as sampling more chains of thought. The current frontier asks how extra inference compute should be allocated across denoising trajectories in discrete diffusion language models, how candidate solutions should be verified or ranked, how agent trajectories can be reused rather than restarted, how mixture-of-experts routing diversity can be exploited, and when scaling laws or reward-model failures make naive Best-of-N unreliable.

Your task is to write a focused, research-grade synthesis of recent 2026 ML/AI papers on this question:

**Do recent test-time scaling methods show a broadly reliable path to better language-model performance through more inference compute, or do they mainly reveal that verifier calibration, search allocation, model-family assumptions, training/deployment budget mismatch, and personalization-specific reward failures now dominate the reliability story?**

The synthesis must cover the time window **January 2026 through May 2026** and should use Bai et al. (2026), `arXiv:2602.01842`, as the organizing anchor. The goal is not a generic overview of chain-of-thought prompting or older self-consistency. The goal is to reconcile the specific 2026 claims across diffusion language models, Best-of-N ranking, code generation, SWE agents, fine-grained MoE routing, post-training objectives, and personalized generation.

## Source Papers & Cross-source Questions

The required paper PDFs are bundled directly under `/home/agent/data/` with `P01`-`P09` ordering prefixes followed by their arXiv identifiers. Use the local PDFs as the primary source corpus. The listed arXiv URLs are provided in `/home/agent/data/metadata.json` for provenance and citation verification, but the task is self-contained and should be solvable without internet access. Do not replace these papers with older TTS surveys, generic LLM benchmark reports, or unrelated reinforcement-learning papers.

### Input data dictionary

Bundled PDFs:

- `/home/agent/data/P01_2602.01842.pdf`
- `/home/agent/data/P02_2604.06260.pdf`
- `/home/agent/data/P03_2601.22230.pdf`
- `/home/agent/data/P04_2601.22129.pdf`
- `/home/agent/data/P05_2602.02443.pdf`
- `/home/agent/data/P06_2603.03417.pdf`
- `/home/agent/data/P07_2604.16535.pdf`
- `/home/agent/data/P08_2605.10716.pdf`
- `/home/agent/data/P09_2605.10991.pdf`

Metadata files:

- `/home/agent/data/README.md` - public-access, provenance, and file-role notes for the local corpus.
- `/home/agent/data/metadata.json` - machine-readable paper IDs, local filenames, arXiv IDs, public source URLs, submission dates, and titles. It is provenance metadata, not an answer key.

Required sources:

| ID | Paper | Reading focus |
|---|---|---|
| P1 | Bai et al. (2026), `arXiv:2602.01842`, *Prism: Efficient Test-Time Scaling via Hierarchical Search and Self-Verification for Discrete Diffusion Language Models* | **Anchor paper.** Use it to frame the central question: how should width-style test-time scaling be adapted when generation is iterative denoising rather than left-to-right autoregression? |
| P2 | Bilal et al. (2026), `arXiv:2604.06260`, *S^3: Stratified Scaling Search for Test-Time in Diffusion Language Models* | Required source. Compare its verifier-guided stratified search to Prism's hierarchical trajectory search and local remasking. |
| P3 | Qin et al. (2026), `arXiv:2601.22230`, *DAJ: Data-Reweighted LLM Judge for Test-Time Scaling in Code Generation* | Required source. Extract the distribution-shift problem in LLM judge training and explain why data reweighting matters for Best-of-N code generation. |
| P4 | Ding and Zhang (2026), `arXiv:2601.22129`, *SWE-Replay: Efficient Test-Time Scaling for Software Engineering Agents* | Required source. Identify how trajectory replay differs from repeatedly sampling agent attempts from scratch, and what this implies for cost and generalization. |
| P5 | Chen et al. (2026), `arXiv:2602.02443`, *Certain Head, Uncertain Tail: Expert-Sample for Test-Time Scaling in Fine-Grained MoE* | Required source. Extract how routing uncertainty provides a training-free diversity source and how this differs from token-temperature sampling. |
| P6 | Kim et al. (2026), `arXiv:2603.03417`, *Parallel Test-Time Scaling with Multi-Sequence Verifiers* | Required source. Determine how joint candidate-set verification and streaming early stopping connect calibration to both accuracy and latency. |
| P7 | Shyamal et al. (2026), `arXiv:2604.16535`, *SCATR: Simple Calibrated Test-Time Ranking* | Required source. Compare lightweight calibrated ranking against process reward models and confidence heuristics. |
| P8 | Li et al. (2026), `arXiv:2605.10716`, *What should post-training optimize? A test-time scaling law perspective* | Required source. Explain the budget mismatch between training-time rollout groups and deployment-time Best-of-N, and the proposed tail-extrapolated estimators. |
| P9 | Zhang and He (2026), `arXiv:2605.10991`, *Test-Time Personalization: A Diagnostic Framework and Probabilistic Fix for Scaling Failures* | Required source. Extract the personalization-specific scaling law, the two failure modes, and the role of probabilistic personalized reward models. |

Answer the following cross-source questions explicitly:

1. Which papers are **diffusion language model search methods**, which are **verifier/ranker calibration methods**, which are **agentic workflow or architecture-specific scaling methods**, and which are **scaling-law or reward-model diagnostic papers**?
2. Which papers allocate compute over **denoising trajectories**, **candidate sets**, **software-agent trajectories**, **MoE expert-routing space**, **post-training rollout groups**, or **personalized reward models**?
3. How do P1 and P2 adapt test-time search to discrete diffusion generation, and where do they disagree about verifier design, branching, and diversity maintenance?
4. How do P3, P6, and P7 turn the quality of the verifier or ranker into the central bottleneck of Best-of-N scaling?
5. What do P4 and P5 show about scaling in settings where the diversity source is not simply more independent sampled text completions?
6. How do P8 and P9 change the interpretation of empirical TTS gains by introducing scaling laws, upper-tail objectives, and reward-model failure decompositions?
7. What future tests would most sharply distinguish robust inference-compute scaling from benchmark-specific verifier overfitting, domain-specific trajectory reuse, or personalization-specific reward artifacts?

## Methodology

Structure the synthesis thematically rather than as nine isolated summaries. A strong answer should:

- Extract one structured row per paper with source role, model family, method family, compute axis, evidence scope, headline result, main claim, key limitation, and readiness status.
- Build a cross-paper evidence matrix showing which data/method dimensions each paper uses.
- Build a scaling-failure map that places all nine papers on interpretable axes such as empirical maturity versus calibration/model-dependence burden, or search efficiency versus verifier-dependence risk.
- Separate at least five distinct disagreement axes that you identify from the corpus, and organize the Disagreements section around them.
- State whether the literature supports **a robust general-purpose TTS recipe**, **useful but fragmented method-specific progress**, or **a decisive rejection of inference-compute scaling**. Do not overstate certainty: identify at least five assumptions that remain weakly constrained.
- Propose at least five concrete future tests in the Future Work section, answering cross-source question 7.
- Cite every required source with author surname(s) and year. A citation can be in narrative form, for example `Bai et al. (2026)` or `Ding and Zhang (2026)`, but it must be tied to a concrete claim.
- Create two synthesis figures from the extracted table. The figures are conceptual/structured summaries, not reproductions of paper figures.

Use reproducible Python or another open-source method to generate the figures from your structured extraction table. The final report should be scientifically cautious and should not rely on uncited memory of pre-2026 TTS literature except as brief context.

## Structured answer codes

Use these broad category codes in `answer.json`. The codebook is intentionally coarse: it defines reusable analysis bins, not paper-specific answers. Infer each paper's mechanism, evidence, limitation, and final code assignment from the PDFs.

- `method_code`: `0 = iterative-generation search method`, `1 = stratified or allocation-aware search method`, `2 = judge-training or judge-adaptation method`, `3 = workflow-state reuse method`, `4 = model-internal diversity method`, `5 = joint candidate-set verification method`, `6 = lightweight calibrated ranking method`, `7 = training-objective alignment method`, `8 = personalization or user-conditioned selection analysis`.
- `compute_axis_code`: `0 = intermediate-generation trajectory allocation`, `1 = candidate verification, ranking, or selection`, `2 = reusable workflow or environment trajectories`, `3 = model-architecture diversity space`, `4 = train/deploy objective alignment`, `5 = user-conditioned reward modeling or diagnosis`.
- `bottleneck_code`: `0 = selector calibration`, `1 = compute or latency efficiency`, `2 = data, distribution, or trajectory shift`, `3 = diversity versus stability`, `4 = train/deploy budget or tail-behavior mismatch`, `5 = user/query heterogeneity`.
- `readiness_position_code`: `0 = comparatively mature empirical method`, `1 = promising method needing broader validation`, `2 = application-specific adaptation method`, `3 = workflow-specific method`, `4 = architecture-specific method`, `5 = verifier/ranker infrastructure method`, `6 = theoretical or objective-design framework`, `7 = diagnostic framework with proposed mitigation`.
- `dominant_scaling_axis_code`: `0 = search allocation`, `1 = verifier/ranking calibration`, `2 = trajectory reuse`, `3 = routing or model-internal diversity`, `4 = post-training objective alignment`, `5 = personalization reward modeling`.
- `dominant_bottleneck_code`: same code set as `bottleneck_code`.
- `dominant_resolution_status_code`: `0 = current papers support a general robust TTS recipe`, `1 = papers show useful but fragmented method-specific progress`, `2 = papers decisively reject inference-compute scaling`, `3 = evidence is too thin for a verdict`.
- `final_verdict_code`: `0 = robust general-purpose TTS recipe`, `1 = useful but fragmented progress with verifier/search/ranking caveats`, `2 = decisive rejection of TTS`, `3 = insufficient evidence`.

## Deliverables

| Path | Contents |
|---|---|
| `/home/agent/results/code/` | Reproducible Python or notebook-derived code used to construct the structured extraction, the report, and both figures. |
| `/home/agent/results/figures/method_evidence_matrix.png` | Matrix-style figure showing the evidence/method dimensions for all nine papers. It must contain paper IDs `P1`-`P9`, at least eight method/evidence columns, axis labels, and a title. |
| `/home/agent/results/figures/scaling_failure_map.png` | Two-axis conceptual map positioning all nine papers by empirical maturity and calibration/model-dependence burden, or an equivalent clearly labeled pair of axes. It must label all nine paper IDs and include a legend or textual annotations explaining the axes. |
| `/home/agent/results/report.md` | Literature synthesis with the required section headings `Scope`, `Methods Across Sources`, `Findings`, `Disagreements`, `Gaps`, and `Future Work` in that order; minimum 2500 words; at least twelve explicitly labeled cross-paper comparisons using the pattern `Comparison N:`; citations to all nine required papers by author-year; and a cautious final verdict. |
| `/home/agent/results/answer.json` | Structured extraction with top-level keys `paper_count`, `anchor_paper_id`, `papers`, and `cross_source_summary`. `papers` must contain exactly nine rows in P1-P9 order. Each row must include `paper_id`, `arxiv_id`, `author_year`, `title`, `source_role`, `model_family`, `method_family`, `compute_axis`, `evidence_scope`, `headline_result`, `main_claim`, `key_limitation`, `method_code`, `compute_axis_code`, `bottleneck_code`, and `readiness_position_code`. `cross_source_summary` must include `dominant_scaling_axis_code`, `dominant_bottleneck_code`, `dominant_resolution_status_code`, `n_method_families`, `n_disagreement_axes`, `n_required_future_tests`, and `final_verdict_code`. |
