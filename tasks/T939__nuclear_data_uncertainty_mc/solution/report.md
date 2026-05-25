# The Nuclear-Data Error Budget in Monte Carlo Neutron Transport: A Synthesis

## Scope

A Monte Carlo neutron-transport result carries several distinct error budgets, and the
2025-2026 literature attacks them by very different machinery. Two are *physical*
uncertainties in the evaluated nuclear data (cross sections, neutron multiplicity, fission
spectra), propagated either by stochastic sampling of perturbed data libraries
(Rochman et al., 2009) or by perturbation and sensitivity theory. A third is a *numerical*
error: the bias introduced by how the pointwise data are represented or compressed before
transport. These budgets are routinely conflated or reported in incompatible ways, and no
single paper places them on a common footing. This synthesis covers mid-2025 to 2026 for
Monte Carlo neutron transport and integrates three sources: a sampling method, Embedded
Monte Carlo (Biot et al., 2025); a data-representation study using machine-learned thinned
cross sections (Hashemi et al., 2026); and an exact-perturbation method (Jo and Lee, 2026).

All three start from the same evaluated libraries (Brown et al., 2018) processed into
pointwise form (MacFarlane and Kahler, 2010), so they share a common input and differ only
in what they do downstream: perturb the data values, compress the data representation, or
propagate a sensitivity. That shared starting point is what makes a unified error-budget
view possible at all, and is why their incompatible reporting conventions, some in pcm of
$k$, some in relative variance, some in wall-clock factors, are worth reconciling rather
than merely listing. The benchmarks differ too: an analytic transport benchmark with known
flux and eigenvalue solutions (Sobes et al., 2021), a bare fast-metal sphere, and full-core
depletion models, which is itself a confound the synthesis must hold fixed when comparing
magnitudes across the three.

## Methods Across Sources

The three methods are read along four axes: (i) which error budget each one characterizes,
(ii) the mechanism it uses, (iii) the regime in which it degrades, and (iv) its cost
relative to a brute-force or reference baseline. Two of the methods quantify the *physical*
uncertainty of the data: Embedded Monte Carlo by stochastic sampling, descended from Total
Monte Carlo (Rochman et al., 2009), and the exact-perturbation method by adjoint-weighted
sensitivity, descended from the iterated-fission-probability technique (Nagaya and Mori,
2005). The third quantifies
a *numerical* error from compressing the pointwise library, building on adaptive cross-
section resampling and the OpenMC transport code (Romano et al., 2015). Holding these three
against one another exposes a structure none of them states on its own: two of the budgets
are physical and directly comparable, the third is numerical and must not be compared
like-for-like, and on a common pcm scale the physical budget dwarfs the numerical one.

## Findings

### Three error budgets and their mechanisms

Embedded Monte Carlo (EMC) folds nuclear-data uncertainty into a single transport
calculation by separating the statistical from the total variance,

$$\sigma_{\mathrm{total}}^2 = \sigma_{\mathrm{stat}}^2 + \sigma_{\mathrm{ND}}^2 ,$$

and subtracting the statistical part (which scales as $1/\sqrt{N}$) from the total
(Biot et al., 2025, Eq. 2). Each batch carries a different random nuclear-data sample, so
the spread of batch means estimates $\sigma_{\mathrm{ND}}$ directly, in contrast to Total
Monte Carlo which runs one full transport solve per random sample. The estimator that makes
the single-run subtraction unbiased separates an inner-loop (aleatoric) history variance
from the outer-loop (epistemic) spread across data samples, and crucially normalizes the
statistical term by the number of neutron *histories*, not by the number of batches as in
Total Monte Carlo (Biot et al., 2025, Sec. 3.2). That history-count normalization is the
specific feature that lets one run with one to two orders of magnitude fewer particles
recover the same nuclear-data uncertainty TMC obtains from many full solves. The exact-perturbation
method holds the data fixed in a single forward run and instead propagates a sensitivity:
it computes the adjoint flux of the *perturbed* system and forms the exact $k$-eigenvalue
change

$$\frac{\Delta k}{k_2} = \frac{\langle \phi_2^{*},\, \lambda_1 \Delta H\, S_1\rangle}{\langle \phi_2^{*},\, \lambda_1 (H_1 + \Delta H)\, S_1\rangle}$$

(Jo and Lee, 2026, Eq. 7). Both of these characterize the *physical* uncertainty or
sensitivity of the evaluated data. The third method characterizes a different budget
entirely: Hashemi et al. (2026) measure the *numerical* error introduced when the pointwise
energy grid of 23 nuclides is thinned to 10-50% of its points and written back to OpenMC,
defining the representation error in per-cent-mille as

$$|\Delta k|_{\mathrm{pcm}}(t) = 10^5\,\bigl|k_{\mathrm{reduced}}(t) - k_{\mathrm{original}}(t)\bigr| .$$

This is not an uncertainty on the data values; it is a bias from how the data are stored.
Comparing it like-for-like against $\sigma_{\mathrm{ND}}$ would be a category error.

### Sampling versus perturbation for the physical uncertainty

The two physical-uncertainty methods both reach their result from far fewer full transport
solves than the brute force, but by opposite routes, and they break down in different
regimes. EMC needs a single run (with the particle count reduced by one to two orders of
magnitude relative to Total Monte Carlo), but it relies on the fission source being
converged for the unperturbed data; for a 1% perturbation of the $^{239}$Pu density the
source is no longer converged and EMC underestimates the uncertainty, showing significant
discrepancies against Total Monte Carlo even in the total variance (Biot et al., 2025,
Table 7). The exact-perturbation method needs a single forward run and is precise exactly
where first-order methods fail: on the PLUS7 soluble-boron sweep its error is 6 pcm at
5000 ppm, against thousands to tens of thousands of pcm for the first-order methods
(Jo and Lee, 2026, Fig. 6). The reason is specific: the first-order methods assume the
perturbed fission-source change $\Delta S$ is negligible and drop it (Jo and Lee, 2026,
Sec. 2.1, Eq. 4), whereas the exact method retains $\Delta S$ through the perturbed-system
adjoint flux (Eq. 7, the Nagaya and Mori (2005) perturbed-source effect); for a global
absorber like soluble boron $\Delta S$ is large, so the dropped term dominates. The
first-order family itself fails by two *different* mechanisms, not two accuracy tiers:
differential operator sampling (DOS) expands the perturbed kernels in a truncated Taylor
series (Sec. 2.2), so it carries a truncation *bias*, while correlated sampling (CS) scores
the exact perturbed-to-unperturbed kernel ratio with no truncation but develops a large or
unbounded *variance* as the perturbation grows (Sec. 2.2). The errors at 5000 ppm are
method-dependent accordingly: the worst is DOS at $-22015$ pcm, while even adjoint-weighted
perturbation AWP(DOS) is off by $-2246$ pcm and AWP(CS) by $9481$ pcm. The exact
method uses the perturbed adjoint and the exact kernel ratio, so it removes the source-term
bias - but inherits CS's vulnerability: its correlated-sampling estimate develops large or
unbounded variance for large density perturbations (Jo and Lee, 2026, Sec. 3.2), the same
regime that defeats EMC. The
first-order-versus-exact gap is stark: the worst first-order error (DOS) of $22015$ pcm
against the exact $6$ pcm is a factor of $22015/6 = 3669$, which is the
quantitative case for the exact treatment.

### Common scale, dominant error, and cost

Placed on a common pcm scale, the three budgets are not comparable in size. The physical
nuclear-data uncertainty is *hundreds* of pcm: EMC reports a combined
$\sigma_{\mathrm{ND}}$ of $351.9$ pcm on the analytic benchmark, dominated by the average
neutron multiplicity at $330.5$ pcm, and $431.2$ pcm on the spherical benchmark
(Biot et al., 2025, Tables 4-5); the exact-perturbation work confirms that physical
perturbations move $k$ by hundreds to thousands of pcm (Jo and Lee, 2026). The numerical
representation error is only *tens* of pcm: the ML-thinned library shifts the VVER-1000
$k_{\mathrm{eff}}$ by a mean of $29.21$ pcm and at most $96.79$ pcm over a full year
(Hashemi et al., 2026, Table 5). Before comparing the two budgets it is worth checking the
internal consistency of the physical one: the combined $\sigma_{\mathrm{ND}}$ should be
the quadrature sum of its independent contributions (multiplicity, fission spectrum, and
$^{239}$Pu density), and indeed

$$\sqrt{330.5^2 + 90.89^2 + 92.54^2} = \sqrt{126055} = 355.0\ \mathrm{pcm} ,$$

which differs from the directly computed combined value of $351.9$ pcm by $3.14$ pcm from the rounded table inputs; the paper rounds this consistency check to about $3.5$ pcm (Biot et al., 2025, Eq. 11), confirming the sources are independent. Placing the physical
budget against the numerical one, the derived ratio

$$\frac{\sigma_{\mathrm{ND}}^{\mathrm{combined}}}{\overline{|\Delta k|}_{\mathrm{repr}}} = \frac{351.9}{29.21} = 12.0$$

shows the physical budget dominates the representation budget by about an order of
magnitude. This ratio must be read with care, for three independent reasons. First, it is
not a same-system comparison: the $351.9$ pcm is EMC's uncertainty on a simple
analytic/spherical $^{239}$Pu benchmark (a single homogeneous medium or bare sphere),
whereas the $29.21$ pcm is a full-core VVER-1000 depletion result; the true full-core
physical $\sigma_{\mathrm{ND}}$, aggregating many more uncertain nuclides over a
heterogeneous core, is not measured by any of the three papers and would plausibly be
larger still. Second, the numerator and denominator are different *statistics*: $351.9$ pcm
is an RMS standard deviation (a zero-mean random spread), whereas Hashemi's $29.21$ pcm is a
mean of $|\Delta k|$ (a positive, deterministic library-to-library difference), so the
quotient is pcm/pcm only nominally and is not a like-for-like ratio of comparable
quantities. Third, the numerator is itself incomplete: the analytic-benchmark
$\sigma_{\mathrm{ND}}$ omits resonance-parameter (MF32) covariance and uses a
non-physical fission spectrum because the real PFNS contribution was too small to propagate
(Biot et al., 2025, Sec. 4.5, Sec. 5), so it is a floor, not a complete physical
uncertainty. Taken together, the order-of-magnitude dominance is a defensible qualitative
ordering, not a precise quantitative figure.

A subtler point governs how these budgets should be *combined* rather than ranked, and the
two combinations in this section are not the same operation. The three EMC contributions
($\bar\nu$, $\chi$, $^{239}$Pu density) are independent random uncertainties, which is
exactly why they add in quadrature to recover $355$ pcm above. The representation error is
a different kind of quantity: it is a deterministic, signed library-to-library shift under
identical conditions (Hashemi et al. report the mean of $|\Delta k|$ between the full and
thinned libraries), i.e. a systematic *bias*, not a random standard deviation. A bias and a
random uncertainty do not combine in quadrature; quadrature is only valid for independent
random errors. Combining the representation error with $\sigma_{\mathrm{ND}}$ as
$\sqrt{351.9^2 + 29.21^2} = 353.1$ pcm would therefore be a category error. The
metrologically correct statement corrects the central value for the bias and carries only
the genuine random uncertainty as the error bar,

$$k_{\mathrm{best}} = k_{\mathrm{reduced}} - 29.21\ \mathrm{pcm} \;\pm\; \sqrt{\sigma_{\mathrm{stat}}^2 + \sigma_{\mathrm{ND}}^2} ,$$

with $\sigma_{\mathrm{ND}} \approx 352$ pcm dominating the band. So the same arithmetic
operation (root-sum-square) is correct for the EMC internal contributions and wrong for the
bias-plus-uncertainty combination; which one applies is set by whether the terms are
independent randoms or a systematic shift. With that caveat, in a realistic full-core
analysis the evaluated-data uncertainty, not the storage scheme, sets the error bar. The
cost structures differ accordingly and must be stated against named baselines. For the
spherical combined case in EMC, the standard TMC baseline takes $223$ min, fast TMC takes
$22$ min, and EMC takes $20+8=28$ min if inactive and active cycles are both counted
(Biot et al., 2025, Table 6), so

$$\mathrm{TMC/EMC}=\frac{223}{20+8}=7.96,\qquad \mathrm{EMC/fast\ TMC}=\frac{20+8}{22}=1.27.$$

Thus EMC is far cheaper than standard TMC but still slower than the fast-TMC reference for
this benchmark. For the ML-compressed library, the wall-time speed-ups are explicitly the
original-library time divided by the reduced-library time:

$$\mathrm{EPR}=\frac{65859}{54127}=1.217,\qquad \mathrm{VVER}=\frac{55515}{31907}=1.741$$

(Hashemi et al., 2026, Table 4). For the PLUS7 boron sweep, direct perturbation uses a
base case plus $28$ perturbed cases and takes $7.54$ h, whereas EPP/PIFP needs one
unperturbed run of $0.50$ h, so

$$\mathrm{DP/EPP}=\frac{7.54}{0.50}=15.08\approx 15.1$$

(Jo and Lee, 2026, Sec. 3.3). The data-thinning approach is not an uncertainty method at
all, but its speed-up is a genuine transport-throughput gain.

### Evidence audit

| key | source | locator | value |
|---|---|---|---|
| `paper1_governing_relation` | Biot | Section 3.1, Equation (2) | sigma_total^2 = sigma_stat^2 + sigma_ND^2 (Eq. 2); sigma_stat scales as 1/sqrt(N) |
| `paper1_estimator` | Biot | Section 3.2, Equations (3) to (8) | <sigma_Z^2> defines the nuclear-data variance (Eq. 6); <Sigma_Y>/N the statistical part (Eq. 7-8) |
| `paper1_headline_uncertainty` | Biot | Section 6.1, Table 4 | EMC sigma_ND: nubar 330.5 pcm, chi 90.89 pcm, 239Pu density 92.54 pcm, combined 351.9 pcm |
| `paper1_consistency_check` | Biot | Section 6.1.5, Equation (11) | 3.14 pcm residual from rounded Table 4 inputs; paper rounds the quadrature check to about 3.5 pcm |
| `paper1_degradation_regime` | Biot | Section 6.2.5 with Table 7 | EMC combined sigma_ND 363.5 pcm vs TMC 426.7 pcm at sigma=0.01 (source not reconverged) |
| `paper1_cost` | Biot | Section 6.2.4 with Table 6 | spherical combined times: TMC 223 min, fast TMC 22 min, EMC 20 inactive + 8 active min |
| `paper2_headline_error` | Hashemi | Section Results, Table 5 | VVER-1000 |dk| mean 29.21 pcm, 95th 55.36 pcm, max 96.79 pcm at day 12, EOC 11.12 pcm |
| `paper2_efficiency` | Hashemi | Section Results, Table 4 | speed-up 1.217x (EPR, 17.81% wall-time reduction) and 1.741x (VVER-1000, 42.5%) |
| `paper2_method_scope` | Hashemi | Section Amount of reduction with Table 1 | 23 nuclides, ~6000 retained energies per nuclide; e.g. 237Np 120834 -> 6000 (5.0% retained) |
| `paper3_governing_equation` | Jo | Section 2.1 to 2.2, Equation (7) and Equation (18) | Delta k / k2 = <phi2*, lambda1 Delta H S1> / <phi2*, lambda1 (H1 + Delta H) S1> |
| `paper3_accuracy_result` | Jo | Section 3.3 with Figure 6 | EP error 6 pcm at 5000 ppm (max 14); DOS -22015 pcm, AWP(DOS) -2246 pcm, AWP(CS) 9481 pcm |
| `paper3_cost` | Jo | Section 3.3 | 15.1x speed-up over direct perturbation on the 28-case boron sweep (0.50 vs 7.54 h); 31.7x on the larger 240-case multi-parameter study |

## Disagreements

The central disagreement is regime-dependent reliability of the two physical-uncertainty
routes (cross-source question 2). EMC and the exact-perturbation method both promise a
single-calculation answer, yet they fail in the same place - a large material-density
perturbation - for different reasons: EMC because the fission source is not reconverged for
the perturbed data (Biot et al., 2025, Table 7), the perturbation method because its
correlated-sampling variance becomes unbounded (Jo and Lee, 2026, Sec. 3.2). The
consequence is the load-bearing synthesis point: because the two physical-uncertainty
routes fail in the *same* regime rather than complementary ones, they do not cover each
other's blind spot. A practitioner facing a large density or composition change cannot
rescue the calculation by switching from EMC to exact perturbation (or back); both routes
are unreliable there, and neither is a fallback for the other. For a strong
localized perturbation such as soluble boron they diverge sharply in the opposite direction:
the exact-perturbation method is accurate to a few pcm while first-order methods are off by
thousands to tens of thousands of pcm (worst for differential operator sampling). A second,
framing-level disagreement is that the data-thinning
study reports its $k$ shift in the same pcm currency as the uncertainty studies, inviting a
direct comparison that is in fact a category error - one is a physical uncertainty, the
other a numerical bias - which the common-scale analysis above resolves by showing the
physical budget is roughly $12\times$ larger.

## Gaps

First, neither physical-uncertainty method is reliable for large perturbations: EMC needs a
source-reconvergence step it does not yet implement, and the perturbation method needs a
variance-control scheme for its correlated-sampling estimate (Biot et al., 2025;
Jo and Lee, 2026). Second, the data-representation study (Hashemi et al., 2026) thins only
23 nuclides and explicitly excludes strong absorbers and coolant boron - precisely the
reactivity-controlling nuclides. This exclusion is what keeps the representation error in
the tens of pcm and underwrites the physical-dominates conclusion above; extending the
thinning to those strong absorbers could raise the representation error to rival or exceed
the physical nuclear-data uncertainty, reversing the dominance for the very nuclides that
matter most. Third, no
paper places the physical-uncertainty and representation-error budgets in a single
calculation, so a practitioner cannot yet read off, from one run, how much of a reported
$k$ error is evaluated-data uncertainty versus numerical storage bias.

## Future Work

A unified workflow would propagate the physical nuclear-data uncertainty (by EMC or exact
perturbation, chosen by perturbation magnitude) on top of a compressed library
(Hashemi et al., 2026), reporting the representation bias and the physical uncertainty
separately so the dominant term is visible. Because both budgets ultimately trace to the
same evaluated covariances (Brown et al., 2018), a single run that tags each contribution
to its originating nuclide and reaction would let an analyst see at a glance whether a
reported $k$ error is dominated by evaluated-data uncertainty or by storage bias, rather
than inferring it from separate studies. Closing the large-perturbation gap - source
reconvergence for EMC, variance control for the correlated-sampling perturbation estimate
(Rochman et al., 2011) - would let either method serve a density or boron search where it
currently fails, and would remove the one regime in which the two physical routes share a
blind spot. Extending the ML thinning to the strong absorbers it currently excludes, with
the representation error re-checked against the physical uncertainty established here, would
test whether the order-of-magnitude separation survives for the reactivity-controlling
nuclides; if it does not, the thinning tolerance would have to be tightened for exactly
those nuclides, trading some of the $1.22$-$1.74\times$ speed-up (Hashemi et al., 2026) for
fidelity where it matters most. Finally, cross-validating the exact-perturbation $k$
sensitivities against an independent EMC sampling run on the same benchmark would test
whether the perturbation and sampling routes agree in the regime where both are valid, a
check no current paper performs.

## References

- Biot, G., Ducru, P., Sobes, V., Lewis, A., Forget, B. (2025). *Extending Embedded Monte Carlo as a novel method for nuclear data uncertainty quantification.* EPJ Nuclear Sciences and Technologies 11, 63. doi:10.1051/epjn/2025052.
- Hashemi, A., Macian-Juan, R., Ohlerich, M. (2026). *Evaluating machine learned nuclear data precision in full core nuclear reactor Monte Carlo neutronics and computational efficiency analyses.* Scientific Reports 16, 1314. doi:10.1038/s41598-026-35227-9.
- Jo, Y., Lee, D. (2026). *Development of an adjoint flux calculation technique for exact perturbation theory in Monte Carlo transport.* EPJ Nuclear Sciences and Technologies 12, 4. doi:10.1051/epjn/2025068.
- Rochman, D., Koning, A. J., van der Marck, S. C. (2009). *Uncertainty propagation for criticality safety benchmarks using random nuclear data libraries.* Annals of Nuclear Energy 36, 810.
- Rochman, D., Koning, A. J., Sciolla, C. M. (2011). *Perturbation and Monte Carlo methods for uncertainty propagation in reactor physics calculations.* Annals of Nuclear Energy 38, 942.
- Sobes, V., et al. (2021). *An analytic benchmark for Neutron Boltzmann transport with downscattering - Part I: Flux and eigenvalue solutions.* Nuclear Science and Engineering 195, 795.
- Brown, D., et al. (2018). *ENDF/B-VIII.0: The 8th major release of the nuclear reaction data library.* Nuclear Data Sheets 148, 1.
- Romano, P. K., et al. (2015). *OpenMC: A state-of-the-art Monte Carlo code for research and development.* Annals of Nuclear Energy 82, 90.
- Nagaya, Y., Mori, T. (2005). *Impact of Perturbed Fission Source on the Effective Multiplication Factor in Monte Carlo Perturbation Calculations.* Journal of Nuclear Science and Technology 42(5), 428-441.
- MacFarlane, R., Kahler, A. (2010). *Methods for processing ENDF/B-VII with NJOY.* Nuclear Data Sheets 111, 2739.
