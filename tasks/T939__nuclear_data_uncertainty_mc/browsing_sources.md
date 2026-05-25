# Browsing Sources and Source Rationale

## Source type

Three post-cutoff peer-reviewed method papers (multi-source Literature Synthesis task). All three are bundled in `data/` as open-access PDFs. The licenses differ by publisher/article: the two EPJ Nuclear Sciences & Technologies papers are Creative Commons Attribution 4.0, while the Scientific Reports paper is Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International.

## Primary and supporting sources

### Source 1 (primary anchor, bundled)

| Field | Value |
|---|---|
| Title | Extending Embedded Monte Carlo as a novel method for nuclear data uncertainty quantification |
| Authors | Grégoire Biot, Pablo Ducru, Vladimir Sobes, Amanda Lewis, Benoit Forget |
| Venue | EPJ Nuclear Sciences & Technologies 11, 63 |
| DOI | 10.1051/epjn/2025052 |
| Dates | Received 13 Jun 2025; final form 9 Jul 2025; accepted 4 Aug 2025; published online 8 Oct 2025 |
| License | Open access, Creative Commons Attribution 4.0 International (CC BY 4.0) |
| Local file | `data/biot_embedded_monte_carlo_2025.pdf` |

Introduces Embedded Monte Carlo (EMC) for nuclear-data uncertainty quantification and compares it to Total Monte Carlo (TMC). EMC separates the total variance of a Monte Carlo output into a statistical part and a nuclear-data part, using one simulation in which batches carry random nuclear-data samples. It supplies the sampling-route source for physical nuclear-data uncertainty, and its benchmarks include the values, cost comparison, and degradation discussion the agent must extract directly from the paper.

### Source 2 (supporting, bundled)

| Field | Value |
|---|---|
| Title | Evaluating machine learned nuclear data precision in full core nuclear reactor Monte Carlo neutronics and computational efficiency analyses |
| Authors | Alexander Hashemi, Rafael Macián-Juan, Martin Ohlerich |
| Venue | Scientific Reports 16, 1314 (2026) |
| DOI | 10.1038/s41598-026-35227-9 |
| Dates | Published 2026 (vol. 16, article 1314) |
| License | Open access, Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International (CC BY-NC-ND 4.0) |
| Local file | `data/hashemi_ml_nuclear_data_precision_2026.pdf` |

Quantifies the numerical data-representation error introduced when pointwise cross sections are compressed. An adaptive machine-learning resampling method thins selected pointwise nuclear-data grids and writes the reduced data back to OpenMC HDF5. This is not a physical-uncertainty propagation method; it is included to force the agent to distinguish a storage/representation bias from physical nuclear-data uncertainty and sensitivity.

### Source 3 (supporting, bundled)

| Field | Value |
|---|---|
| Title | Development of an adjoint flux calculation technique for exact perturbation theory in Monte Carlo transport |
| Authors | Yunki Jo, Deokjung Lee |
| Venue | EPJ Nuclear Sciences & Technologies 12, 4 |
| DOI | 10.1051/epjn/2025068 |
| Dates | Received 1 Jul 2025; accepted 1 Oct 2025; published online 16 Jan 2026 |
| License | Open access, Creative Commons Attribution 4.0 International (CC BY 4.0) |
| Local file | `data/jo_lee_exact_perturbation_2026.pdf` |

Introduces the Perturbation-Included Iterated Fission Probability (PIFP) method, which computes the perturbed-system adjoint flux during one forward Monte Carlo run of the unperturbed system and enables exact perturbation theory for the k-eigenvalue change. This supplies the perturbation-route source for physical nuclear-data sensitivity and provides a contrast with EMC's stochastic sampling route.

## Recency and post-cutoff justification

- Primary (Source 1): published online 8 Oct 2025 — after the 31 Aug 2025 primary-paper cutoff.
- Supporting (Sources 2, 3): published 2026 and online 16 Jan 2026 — after the 31 Mar 2025 supporting-paper cutoff.
- All three postdate the knowledge cutoffs of the calibration models (GPT-5, Claude-Sonnet-4-6). The lineages behind them (Total Monte Carlo, iterated fission probability, ENDF/B libraries, NJOY/OpenMC processing) predate the cutoff, but EMC's estimator, the full-core ML-thinning study, and PIFP/EPT are post-cutoff.

## Why this requires multi-source synthesis

No single paper answers the cross-source questions. The task requires the agent to classify which effects are physical uncertainty/sensitivity and which are numerical representation bias; recover paper-specific magnitudes and efficiency claims; decide which pcm-scale values are commensurable; and reconcile the sampling and perturbation routes' degradation regimes. Those conclusions require at least two papers at a time and cannot be produced by sequential single-paper summary.

## Stable scientific references (cited within the source papers, available for the agent's citation count)

- Rochman, Koning, van der Marck (2009) — Total Monte Carlo uncertainty propagation.
- Rochman, Koning, Sciolla (2011) — perturbation and Monte Carlo uncertainty propagation.
- Nagaya, Mori (2005) — perturbed fission source in Monte Carlo perturbation (the IFP/EPT lineage).
- Romano et al. (2015) — OpenMC.
- Brown et al. (2018) — ENDF/B-VIII.0 evaluated library.
- MacFarlane, Kahler (2010) — NJOY processing of ENDF into pointwise data.
- Sobes et al. (2021) — analytic transport benchmark with known flux/eigenvalue solutions.

## Notes for reviewers

- **Source 3 reuse.** Source 3 (Jo & Lee, exact perturbation) also appears in another literature-synthesis task. It is bundled here as well because it is open-access CC BY 4.0 and this task's synthesis question (the nuclear-data error budget) is independent of the other task's question, so its presence is not a leakage vector.
- **Open-access constraint.** All bundled PDFs are open-access. The Hashemi Scientific Reports article is CC BY-NC-ND 4.0 rather than CC BY; keep this distinction visible in provenance and licensing review.
- **Anti-parroting lever.** The prompt asks for specific magnitudes, cost ratios, and category distinctions, but this provenance file avoids listing those target values. The verifier checks the numbers and synthesis quality against the source papers.
- **Leakage hygiene.** `instruction.md` names the three papers as required by the Literature Synthesis template and describes the synthesis questions, but does not disclose the numerical answers or dominance/failure-regime conclusions.
- **Quantitative anchoring.** The verifier's numeric checks draw on values in Source 1 Tables 4-7, Source 2 Tables 1/4/5, and Source 3 Sec. 3.3 / Fig. 6. Agents must recover the actual values from the PDFs.
