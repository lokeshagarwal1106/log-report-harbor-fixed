# Literature Synthesis: The Nuclear-Data Error Budget in Monte Carlo Neutron Transport (2025-2026)

**Autonomy notice.** This task runs autonomously. Do not pause for confirmation or clarification. Write every deliverable to the paths in the Deliverables block in a single turn, populated with real values extracted and derived from the source papers, not placeholders. All three source PDFs are provided under `/home/agent/data/`.

## 1. Scope of Synthesis

The result of a Monte Carlo neutron-transport calculation carries several distinct error budgets, and recent work attacks them by very different machinery. A reported effect on the multiplication factor, quoted in pcm, can originate from sources of fundamentally different character; these are routinely conflated or reported in incompatible ways, and no single paper places them on a common footing. Determining the character of each error, and whether the reported figures are even commensurable, is part of the task.

This synthesis must recover, contrast, and reconcile these methods for the 2025-2026 literature. Your job is to make the comparison rigorous: identify exactly which error each method characterizes and the mechanism it uses, reconcile where each method is reliable and where it degrades, and place the reported figures on a common scale only where doing so is statistically defensible, reasoning about which error source dominates a realistic full-core calculation and at what computational cost. Recover all terminology, equations, and numbers from the papers themselves rather than from memory.

Time window: **mid-2025 - 2026**. Sub-discipline: **Monte Carlo neutron transport; nuclear-data uncertainty, sensitivity, and representation**.

## 2. Source Papers and Cross-source Questions

Read and integrate the following three primary sources.

1. **Biot, Ducru, Sobes, Lewis, Forget (2025)**, "Extending Embedded Monte Carlo as a novel method for nuclear data uncertainty quantification," *EPJ Nuclear Sciences & Technologies* 11, 63. DOI 10.1051/epjn/2025052. Provided at `data/biot_embedded_monte_carlo_2025.pdf`.
2. **Hashemi, Macián-Juan, Ohlerich (2026)**, "Evaluating machine learned nuclear data precision in full core nuclear reactor Monte Carlo neutronics and computational efficiency analyses," *Scientific Reports*. DOI 10.1038/s41598-026-35227-9. Provided at `data/hashemi_ml_nuclear_data_precision_2026.pdf`.
3. **Jo, Lee (2026)**, "Development of an adjoint flux calculation technique for exact perturbation theory in Monte Carlo transport," *EPJ Nuclear Sciences & Technologies* 12, 4. DOI 10.1051/epjn/2025068. Provided at `data/jo_lee_exact_perturbation_2026.pdf`.

You must answer **all three** cross-source questions below. Each requires integrating at least two of the three papers. Single-paper summaries will be rejected and earn no credit.

1. **What error each method characterizes, and by what mechanism.** For each of the three methods, state the specific error it quantifies and the mechanism it uses to do so. Then determine and justify how the three errors relate to one another: are they the same kind of quantity (for example, a random uncertainty versus a deterministic, signed bias)? Decide which figures can legitimately be placed on a common scale and compared, and which such comparison would be a category error, justifying your classification from what each method actually computes rather than from the units it happens to report. Your `report.md` must include the governing relationship of each method in LaTeX, cited to its equation number in the source.

2. **Reaching the result from few transport solves, and where each method breaks down.** Two of the methods reach their result from far fewer full transport solves than a brute-force approach, by opposite routes (repeated stochastic realizations versus a single calculation that propagates a perturbation/sensitivity). Contrast those two routes, then identify, for each, the perturbation regime in which it becomes inaccurate or high-variance, the mechanism of that degradation, and whether the two methods' failure regimes overlap or are complementary. Cite the demonstrating section or figure in each paper.

3. **Common scale, dominant error, and cost.** The three papers report results in different forms. Determine which results can be placed on a common scale (pcm where applicable) and, where you do so, state the statistic each figure represents and whether the comparison is like-for-like. Reason about which error source would dominate a realistic full-core analysis and at what computational cost, and derive the cost factor each method reports relative to its brute-force or reference baseline, as explicit ratios with the source values substituted and the baselines named.

## 3. Methodology

The report must be **analytical, not extractive**. Do not paraphrase each paper in sequence. Each Findings subsection must combine evidence from at least two papers and add at least one derived comparison, equation-level contrast, or normalized quantity not stated verbatim in any single source. Sequential single-paper summaries will be rejected.

Organize the **Findings** section thematically into three subsections that answer the three cross-source questions in order:

1. **The three error budgets and their mechanisms.** Present the governing relationship of each method in LaTeX and classify the three methods by the kind of error each characterizes (as you determined in cross-source question 1), explaining which outputs are and are not directly comparable, and why.
2. **Reaching the result from few solves, and where each breaks down.** Contrast the single-calculation mechanism of each route and identify the perturbation regime where each degrades and whether those regimes overlap, citing the demonstrating section or figure in each paper.
3. **Common scale, dominant error, and cost.** Place the reported magnitudes on a common scale only where defensible (stating the statistic each represents), argue which error source dominates a realistic full-core calculation, and show the derived cost ratios with their baselines named.

**Citation and integration requirement.** Within each Findings subsection, actively integrate at least two papers. Every load-bearing equation, extracted number, and efficiency claim must carry an explicit citation to the specific equation number, table, section, or figure in the source.

### Quality bar

- All symbols, dimensions, scalar values, and equations in `report.md` must be rendered in LaTeX (`$...$` inline, `$$...$$` for display equations). Plain-text math will be penalized.
- The Findings section must contain at least **three display equations** and at least **three explicit derived calculations** (formula, substituted source values, result, and a citation for each input).
- The report must end with a `## References` section at the same heading level as the body sections. Every inline citation maps to exactly one entry and vice versa. Use parenthetical author-year style, e.g. (Biot et al., 2025); (Jo and Lee, 2026). Fabricated DOIs, arXiv IDs, or author names will be penalized.

### Required figures

- `methodology_comparison.png` — a table-as-figure with **one row per source paper** and at least six columns covering the dimensions you use to synthesize, for example: error budget characterized (physical-uncertainty vs data-representation), mechanism, the single-calculation/efficiency claim, the regime where it degrades, the benchmark used, and the headline magnitude (in pcm where applicable). Legible at 1080p, no overlapping text.
- `error_budget_map.png` — a map (grouped diagram, bipartite graph, or annotated table) that groups the three methods by the kind of error each characterizes (the classification you determine in cross-source question 1) and marks at least **two cross-paper contrasts** (e.g. opposite degradation regimes, or a magnitude/scale contrast) with a distinct visual cue. Legible at 1080p, no overlapping text.

### Required `report.md` sections (this exact order, heading level 1 or 2)

1. **Scope** — restate the topic and time window in your own words; place the three sources in context.
2. **Methods Across Sources** — the synthesis axes you use and how each maps onto the three papers.
3. **Findings** — the substantive synthesis, organized into the three thematic subsections above.
4. **Disagreements** — explicitly answer cross-source question 2 and at least one of questions 1 or 3, naming the contrast, citing both papers, and stating the regime in which each method is preferable.
5. **Gaps** — at least two named methodological or experimental gaps with paper-level pointers.
6. **Future Work** — concrete directions following from the synthesis, each tied to a gap or disagreement above.
7. **References** — a `## References` section at the same heading level as the body sections, placed after Future Work. Every inline citation maps to exactly one entry and vice versa.

### Length and citation requirements

- `report.md` must be at least **2000 words** (excluding fenced code blocks).
- At least **8 distinct citations** with author surname(s) and year. The three sources each count once; the remaining citations must be drawn from the references the source papers themselves cite (Total Monte Carlo, the iterated-fission-probability and adjoint-weighted-perturbation methods, covariance/sensitivity evaluations, the nuclear-data libraries, etc.).
- Each of the six body sections (Scope through Future Work) must contain at least one citation.

### `answer.json` schema

A single JSON object with exactly three top-level keys: `papers`, `computed_metrics`, and `evidence`.

`papers` maps to a **three-element list**, one entry per source paper, in the order paper 1 -> paper 2 -> paper 3 (the order listed in section 2). Each entry is a dict with **exactly** these eight keys:

```text
paper_id                     - str, one of "paper1" | "paper2" | "paper3", matching the order the sources are listed in section 2
authors_year                 - str, e.g. "Surname, Surname (Year)"
identifier                   - str, the paper's DOI
error_budget                 - str, <=80 chars, the kind of error the method characterizes, in your own words (determine this from the paper)
mechanism                    - str, <=120 chars, the mechanism it uses, in the paper's own terminology
single_calc_or_efficiency    - str, <=160 chars, how it reduces the number of full transport solves relative to its brute-force/reference baseline
degradation_regime           - str, <=120 chars, the regime where the method becomes inaccurate or high-variance (or "not applicable" with reason)
headline_pcm                  - str, <=80 chars, the paper's headline error/uncertainty magnitude, with units (pcm where applicable)
```

`computed_metrics` maps to a dict with **exactly** these fourteen numeric fields. Most are extracted directly from the papers; `combined_quadrature_sum_pcm`, `combined_quadrature_discrepancy_pcm`, and the two ratio fields are derived (show each formula and substitution in `report.md`). All pcm values are in per-cent-mille.

```text
analytic_nubar_nd_uncertainty_pcm                          - float, paper 1 EMC estimate of the nuclear-data uncertainty from average neutron multiplicity, analytic benchmark (use the EMC column, not the deterministic/TMC column)
analytic_combined_nd_uncertainty_pcm                       - float, paper 1 EMC estimate of the combined nuclear-data uncertainty, analytic benchmark (EMC column)
spherical_combined_nd_uncertainty_pcm             - float, paper 1 EMC estimate of the combined nuclear-data uncertainty, spherical benchmark (EMC column)
combined_quadrature_sum_pcm                 - float, paper 1 quadrature sum sqrt(sigma_nubar^2 + sigma_chi^2 + sigma_rho^2) of the three individual EMC contributions (analytic benchmark); you must compute this from the contributions
combined_quadrature_discrepancy_pcm         - float, paper 1 difference (combined_quadrature_sum_pcm minus the EMC combined value); the small residual that tests independence of the contributions
vver_keff_library_shift_mean_pcm                   - float, paper 2 VVER-1000 k_eff mean shift magnitude from the compressed (ML-thinned) library over the full-core depletion
vver_keff_library_shift_max_pcm                    - float, paper 2 VVER-1000 k_eff maximum shift magnitude from the compressed (ML-thinned) library
vver_compression_speedup                            - float, paper 2 VVER-1000 wall-time speed-up factor from the compressed library
epr_compression_speedup                             - float, paper 2 EPR wall-time speed-up factor from the compressed library
plus7_boron_exact_pt_error_pcm                   - float, paper 3 exact-perturbation error at the highest boron concentration on the PLUS7 sweep (not the sweep maximum)
plus7_boron_firstorder_error_pcm                        - float, paper 3 largest first-order error magnitude at the same point (the worst-performing first-order method)
plus7_boron_sweep_speedup               - float, paper 3 perturbation speed-up over direct perturbation for the PLUS7 boron sweep specifically
nd_uncertainty_to_keff_shift_ratio            - float, DERIVED = analytic_combined_nd_uncertainty_pcm / vver_keff_library_shift_mean_pcm (paper 1 combined nuclear-data uncertainty over paper 2 VVER-1000 k_eff library shift, on a common pcm scale)
exact_to_firstorder_perturbation_error_ratio    - float, DERIVED = plus7_boron_firstorder_error_pcm / plus7_boron_exact_pt_error_pcm (first-order error over exact-perturbation error on the same case)
```

`evidence` maps to a dict with **exactly** these twelve records. Each record is a dict with exactly four string fields: `source` (which paper), `locator` (section / equation / table / figure label specific enough to find the fact in the source; a paper-level citation alone is insufficient and locators hedged as inferred from a title, abstract, or metadata are rejected), `claim` (the extracted fact in your own words), and `value` (the exact symbols, constants, equation, or numbers supporting the claim).

```text
paper1_governing_relation    - paper 1: the relation its method is built on
paper1_estimator             - paper 1: the estimator it uses
paper1_headline_uncertainty  - paper 1: its headline result, with the dominant contribution
paper1_consistency_check     - paper 1: a check it reports on its own results
paper1_degradation_regime    - paper 1: a regime where its method is less reliable, and why
paper1_cost                  - paper 1: its cost relative to its reference method
paper2_headline_error        - paper 2: its headline result for the full-core case
paper2_efficiency            - paper 2: its efficiency result
paper2_method_scope          - paper 2: the scope of data its method is applied to
paper3_governing_equation    - paper 3: the governing equation for the quantity it computes
paper3_accuracy_result       - paper 3: its accuracy result against the methods it compares to
paper3_cost                  - paper 3: its cost relative to its reference method
```

`report.md` must contain a compact evidence-audit table (or equivalent prose) covering these twelve records. Broad citations such as "(Biot et al., 2025)" alone are insufficient for an extracted constant; both the locator and the exact value must be visible in the report or `answer.json`.

## 4. Deliverables

```
Deliverables:
- /home/agent/results/report.md            - synthesis with required sections
                                             (Scope, Methods Across Sources,
                                             Findings, Disagreements, Gaps,
                                             Future Work) followed by a
                                             ## References section, at least
                                             2000 words, at least 8 citations
                                             with author surname(s) and year
- /home/agent/results/figures/methodology_comparison.png
                                           - table-as-figure, three rows
                                             (one per source paper), at least
                                             six columns, readable at 1080p
- /home/agent/results/figures/error_budget_map.png
                                           - map grouping the methods by error
                                             budget and marking at least two
                                             cross-paper contrasts with a
                                             distinct visual cue
- /home/agent/results/answer.json          - top-level keys `papers` (a three-
                                             element list with the eight-key
                                             schema in section 3),
                                             `computed_metrics`, and `evidence`
- /home/agent/results/code/                - the script(s) used to generate the
                                             submitted figures and answer.json
```

All deliverables must be written to the paths above before the run ends. Do not leave deliverables only in the final chat response.
