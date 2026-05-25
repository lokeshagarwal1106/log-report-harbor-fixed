# Golden Solution: The Nuclear-Data Error Budget in Monte Carlo Neutron Transport

This is the expert reasoning behind the synthesis. It is never shown to the agent. The task
integrates three post-cutoff papers that each touch a *different* error budget of a Monte
Carlo neutron-transport result. Two are physical uncertainties in the evaluated nuclear data
(reached by opposite routes, sampling and perturbation); the third is a numerical bias from
how the data are represented. The synthesis must recover the category distinction, place the
magnitudes on a common pcm scale to identify the dominant budget, reconcile where the two
physical routes succeed or fail, and normalize the incompatible cost claims. All three
source PDFs are bundled in data/.

## Scope framing

A reported `k` carries several error budgets that are routinely conflated: the physical
uncertainty of the evaluated cross sections, multiplicities, and spectra; and the numerical
error from how those data are stored before transport. The conventional way to get the
physical uncertainty is Total Monte Carlo, which runs one full transport solve per random
data sample (Rochman et al., 2009; Rochman et al., 2011). The three sources, published Oct
2025 to 2026, each address one budget by a single calculation or a single library. The
synthesis is non-trivial because the papers do not cite one another, attack different
budgets, and quote results in different units (pcm of `k`, relative variance, wall-clock).

## Per-source summary

1. **Biot et al. (2025) — Embedded Monte Carlo (sampling route to physical uncertainty).**
   EMC separates the total variance of a Monte Carlo output into a statistical part and a
   nuclear-data part, `sigma_total^2 = sigma_stat^2 + sigma_ND^2` (Eq. 2), and subtracts the
   statistical part (scaling as `1/sqrt(N)`) from the total in a single run where each batch
   carries a different random nuclear-data sample (Eqs. 3-8). On the analytic benchmark the
   combined `sigma_ND` is 351.9 pcm, dominated by the average neutron multiplicity at 330.5
   pcm (Table 4); on the spherical benchmark it is 431.2 pcm (Table 5). Summing the
   individually propagated contributions in quadrature gives a rounded-table residual of
   about 3.14 pcm (the paper rounds the consistency statement to about 3.5 pcm), confirming
   independence (Sec. 6.1.5, Eq. 11). For a 1% ²³⁹Pu-density
   perturbation the fission source is no longer converged, so EMC underestimates the
   uncertainty (363.5 vs TMC 426.7 pcm, Table 7). Cost: for the spherical combined case, standard TMC takes 223 min, fast TMC takes 22 min,
   and EMC inactive+active time is 20+8=28 min, so TMC/EMC = 223/(20+8) = 7.96 and
   EMC/fast-TMC = (20+8)/22 = 1.27 (Table 6), while EMC still reduces particle counts by
   1-2 orders of magnitude.

2. **Hashemi et al. (2026) — ML cross-section thinning (numerical representation error).**
   An adaptive ML resampling thins the pointwise energy grids of 23 nuclides to ~10-50% of
   their points (thresholds and resonances preserved, Table 1) and writes them back to
   OpenMC HDF5. The compressed library shifts the VVER-1000 `k_eff` by a mean of 29.21 pcm
   and at most 96.79 pcm over a one-year depletion (Table 5), while accelerating the
   transport by `65859/54127 = 1.217` for EPR and `55515/31907 = 1.741` for VVER-1000 relative to the original-library baseline (Table 4). Crucially this is **not** a
   physical uncertainty: it is a storage bias, and it explicitly excludes strong absorbers
   and coolant boron from thinning.

3. **Jo & Lee (2026) — PIFP exact perturbation (perturbation route).** Holding
   the data fixed, PIFP computes the adjoint flux of the *perturbed* system during a single
   forward run of the *unperturbed* system, giving the exact (not first-order) `k`-eigenvalue
   change, `Delta k/k2 = <phi2*, lambda1 Delta H S1> / <phi2*, lambda1 (H1+Delta H) S1>`
   (Eq. 7). It retains the perturbed fission-source term that first-order methods drop
   (Nagaya and Mori, 2005), so on the PLUS7 boron sweep its error is 6 pcm at 5000 ppm versus
   thousands to tens of thousands of pcm for first-order methods (worst is differential
   operator sampling, DOS, at -22015 pcm; even adjoint-weighted AWP(DOS) is -2246 pcm)
   (Fig. 6, Sec. 3.3). It runs `7.54/0.50 = 15.08 ≈ 15.1` times faster than direct perturbation on the 28-case boron
   sweep (31.7x on a larger 240-case study). Its correlated-sampling estimate develops large
   or unbounded variance for large density perturbations (Sec. 3.2).

## Cross-source integration

4. **The category distinction (the key synthesis insight, cross-source question 1).** Two
   budgets are physical (EMC's `sigma_ND`, PIFP's exact sensitivity) and one is numerical
   (Hashemi's representation bias). All three are quotable in pcm of `k`, which invites a
   like-for-like comparison that is in fact a category error: `sigma_ND` is an uncertainty on
   the data values; the representation error is a bias from how the values are stored.
   Recovering this distinction is load-bearing and is stated by no single paper.

5. **Sampling vs perturbation, and the shared failure regime (cross-source question 2).**
   The two physical routes both reach their answer from far fewer full transport solves than
   TMC, but oppositely: EMC by one run with reduced particle count, PIFP by one forward run
   propagating a sensitivity. They fail in the *same* place — a large material-density
   perturbation — for different reasons: EMC because the fission source is not reconverged
   (Table 7), PIFP because its correlated-sampling variance diverges (Sec. 3.2). For a strong
   localized perturbation (soluble boron) PIFP is accurate to a few pcm while first-order
   perturbation is off by tens of thousands. The first-order-vs-exact gap is
   `22015/6 ≈ 3669`, the quantitative case for exactness. Consequence (the load-bearing
   synthesis point): because both physical routes fail in the *same* large-perturbation
   regime rather than complementary ones, they do not cover each other's blind spot — a
   large density/composition search cannot be rescued by switching methods.

6. **Common scale and dominant budget (cross-source question 3).** On a common pcm scale the
   physical uncertainty is hundreds of pcm (EMC 351.9 / 431.2 pcm) while the representation
   error is tens of pcm (Hashemi mean 29.21 pcm). The derived ratio
   `351.9/29.21 ≈ 12.0` shows the physical budget dominates the numerical one by ~an order of
   magnitude. The ratio is not same-system, though: 351.9 pcm is EMC on a simple
   analytic/spherical benchmark while 29.21 pcm is a full-core VVER-1000, so the true
   full-core physical sigma_ND (more nuclides, heterogeneous core) is unmeasured by these
   papers and likely larger — the 12x is a conservative lower bound, not a clean figure.
   With that caveat, in a realistic full-core analysis the evaluated-data uncertainty, not the
   storage scheme, sets the error bar. Cost ratios must be named by baseline: EMC is 223/(20+8)=7.96 faster than standard TMC but
   (20+8)/22=1.27 slower than fast TMC for the spherical combined benchmark; PIFP is
   7.54/0.50=15.08≈15.1 faster than direct perturbation on the boron sweep; and thinning
   gives 65859/54127=1.217 (EPR) and 55515/31907=1.741 (VVER) transport speed-ups, not an
   uncertainty speed-up.

7. **Gaps.** Neither physical route is reliable for large perturbations; the thinning study
   excludes the strong absorbers / coolant boron that dominate a real uncertainty budget —
   and that exclusion is exactly what keeps the representation error small, so extending the
   thinning to those reactivity-controlling nuclides could raise it to rival or exceed the
   physical uncertainty, reversing the dominance; and no paper places
   the physical-uncertainty and representation-error budgets in a single calculation, so a
   practitioner cannot read off, from one run, how much of a reported `k` error is
   evaluated-data uncertainty versus storage bias.

## Synthesis conclusion and answer.json values

The conclusion is that 2025-2026 produced three methods touching three distinct error
budgets, of which two (physical) are directly comparable and dominate the third (numerical)
by ~12x on a common pcm scale, with the two physical routes complementary in cost but sharing
a large-density blind spot.

The `answer.json` the oracle emits (and the values the verifier checks):

- `papers`: three entries keyed `paper1`, `paper2`, `paper3` (source-list order), each with
  error budget, mechanism, single-calculation/efficiency claim, degradation regime, and
  headline pcm magnitude.
- `computed_metrics` (fourteen numeric fields: extracted values plus quadrature and cross-paper derivations): `analytic_nubar_nd_uncertainty_pcm = 330.5`,
  `analytic_combined_nd_uncertainty_pcm = 351.9`, `spherical_combined_nd_uncertainty_pcm = 431.2`,
  `combined_quadrature_sum_pcm ≈ 355.04`, `combined_quadrature_discrepancy_pcm ≈ 3.142`,
  `vver_keff_library_shift_mean_pcm = 29.21`,
  `vver_keff_library_shift_max_pcm = 96.79`, `vver_compression_speedup = 1.741`,
  `epr_compression_speedup = 1.217`, `plus7_boron_exact_pt_error_pcm = 6.0`,
  `plus7_boron_firstorder_error_pcm = 22015`, `plus7_boron_sweep_speedup = 15.1`,
  `nd_uncertainty_to_keff_shift_ratio = 351.9/29.21 ≈ 12.04`,
  `exact_to_firstorder_perturbation_error_ratio = 22015/6 ≈ 3669`.
- `evidence`: twelve source-locator records (EMC variance separation, embedded estimator,
  `sigma_ND` table, quadrature-sum discrepancy, large-density degradation, cost; Hashemi
  `k_eff` error, speed-up, reduction; PIFP exact-perturbation equation, accuracy, cost), each
  with source / locator / claim / value.

Required figures: `methodology_comparison.png` (one row per paper, six design-axis columns)
and `error_budget_map.png` (physical-vs-numerical grouping with the magnitude-dominance and
the shared large-density failure contrasts flagged). The report carries the six required
sections plus References, at least 2000 words, and at least eight author-year citations.
