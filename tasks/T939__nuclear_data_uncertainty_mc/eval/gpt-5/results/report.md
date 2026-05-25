# Scope

This synthesis examines how three 2025–2026 papers quantify and separate error budgets that appear in Monte Carlo neutron-transport calculations, with a focus on nuclear-data uncertainty, representation-induced shifts, and solver perturbation error. The time window is mid-2025 through 2026. The sources are: (i) Biot, Ducru, Sobes, Lewis, and Forget (2025), who extend Embedded Monte Carlo (EMC) for nuclear‑data uncertainty quantification in eigenvalue problems (Biot et al., 2025); (ii) Hashemi, Macián‑Juan, and Ohlerich (2026), who compress pointwise nuclear data via machine‑learned thinning and quantify the induced full‑core {\text{eff}}$ shifts and performance gains (Hashemi et al., 2026); and (iii) Jo and Lee (2026), who implement exact perturbation theory (EPT) in Monte Carlo via a perturbed‑adjoint calculation using a perturbation‑included iterated fission probability (PIFP) technique (Jo and Lee, 2026).

We also situate the three papers on the backdrop of: the Total Monte Carlo (TMC) paradigm for nuclear‑data uncertainty propagation (Koning and Rochman, 2008); adjoint‑weighted and differential‑operator perturbation methods (Kiedrowski and Brown, 2011; Kiedrowski et al., 2011; Shim and Kim, 2011; Terranova et al., 2018); and modern evaluated data libraries used in the studies (Brown et al., 2018; Plompen et al., 2020; Iwamoto et al., 2023). These references anchor terminology and expected limits for each class of error.

# Methods Across Sources

We synthesize along four axes that cut across the three papers and directly answer the cross‑source questions:

- Error budget characterized: epistemic nuclear‑data variance on output {\text{eff}}$ (random), representation‑induced shift/bias from compressed libraries (deterministic), and solver perturbation error in $\Delta k$ estimation (algorithmic/modeling error).
- Mechanism: embedded sampling with variance decomposition (EMC), controlled replacement of pointwise cross sections/energy grids for a 23‑nuclide set (ML‑thinned HDF5), and exact perturbation via perturbed adjoint flux computed in a single forward Monte Carlo (PIFP‑aided EPT).
- Single‑calculation efficiency path: (a) reducing solves by embedding many stochastic realizations into one run and analytically subtracting aleatoric variance (EMC); (b) reducing cost per transport history by compressing cross‑section representations (ML‑thinning); and (c) replacing $ direct perturbed solves by one base calculation that carries the perturbation through exact theory (EPT).
- Degradation regime: EMC under large non‑linear perturbations or when inner statistics are ill‑estimated; ML‑thinned libraries when applied beyond the selected nuclides/spectra (manifesting as a bounded bias envelope); first‑order perturbation (not EPT) breaks for large perturbations—EPT remains accurate if its perturbed adjoint is correctly obtained.

# Findings

## 1) The three error budgets and their mechanisms

- Embedded Monte Carlo (Biot et al., 2025) estimates the epistemic nuclear‑data (ND) variance on an output quantity of interest (X)=\mathbb{E}_Y[Y\mid X]$ (e.g., {\text{eff}}$), separating it from aleatoric Monte Carlo sampling variance. Using the paper’s notation, with $ outer samples of uncertain input $ ($\bar\nu,\,\chi,\,\rho_{\text{Pu-239}}$) and inner estimates per sample, the EMC estimators (their Eqs. (5)–(7)) define the outer mean and variance and the inner history‑variance average. The nuclear‑data variance estimator (their Eq. (8)) is

\[ \langle\Delta^2 Z\rangle = \langle \sigma^2_{\hat Z} \rangle - \frac{\langle \Sigma_Y \rangle}{N}, \qquad\text{(Biot et al., 2025, Eq. (8); lines 471–476)} \]

where angle brackets denote averaging over the $ samples; the second term removes the inner (aleatoric) contribution using the mean per‑history variance scaled by the number of histories $, not by batches (Biot et al., 2025, Sec. 3.2, lines 492–501). This quantity is a random uncertainty (a variance/standard‑deviation on {\text{eff}}$ attributable to uncertain ND inputs).

- ML‑thinned nuclear data (Hashemi et al., 2026) do not attempt to estimate ND covariance‑driven randomness. Instead, they quantify the deterministic shift introduced by replacing the baseline continuous‑energy HDF5 (ENDF/B‑VII.1) with a reduced HDF5 in which the energy grids and tabulated cross sections of a targeted 23‑nuclide set are thinned (Hashemi et al., 2026, lines 173–176, 206–207). The measured quantity is the absolute difference $|\Delta k_{\text{eff}}(t)|$ over depletion against the baseline—i.e., a library‑representation bias envelope, not a random ND uncertainty (Hashemi et al., 2026, lines 1366–1371, 1449–1451).

- Exact perturbation theory in MC (Jo and Lee, 2026) produces a signed $\Delta k$ that is—by construction—exact for the specified perturbation, provided the adjoint of the perturbed system is used. Their governing equation (their Eq. (7)) is

\[ \frac{\Delta k}{k_2^2} = \frac{\big\langle \phi_2^*, \, \lambda_1\,\Delta H\, S_1 \big\rangle}{\big\langle \phi_2^*, \, \lambda_1\,(H_1+\Delta H)\, S_1 \big\rangle}, \qquad\text{(Jo and Lee, 2026, Eq. (7); lines 152–170)} \]

where the bracket is a phase‑space inner product. This characterizes “solver perturbation error” only through the difference to a direct perturbation (DP) calculation; EPT itself is an exact propagation of the deterministic perturbation if the perturbed adjoint is computed.

Classification and commensurability: the EMC output is a random uncertainty (standard deviation) on {\text{eff}}$; the ML‑thinned output is a deterministic signed/absolute shift $|\Delta k_{\text{eff}}|$ due to data representation; the EPT output is a deterministic $\Delta k$ for a specified $\Delta H$; the “error” reported for EPT in the paper is its deviation from DP under finite statistics and implementation. Consequently, only quantities that are the same statistic on the same observable can be put on a common scale. It is legitimate to compare: (a) EMC $\sigma_{\text{ND}}$ (pcm) to other $\sigma$/SD‑like ND uncertainty estimates; (b) absolute library‑induced $|\Delta k_{\text{eff}}|$ (pcm) to other representation biases. It is a category error to compare a standard deviation (random spread) directly to a signed bias without making clear that one is a dispersion and the other a mean shift; we therefore compare them only as separate statistics on a common pcm scale, not as like‑for‑like uncertainties.

For completeness, the combination rule stated and used in Biot et al. to merge independent ND contributions (their Eq. (11), referenced at lines 960–964) is the familiar quadrature law:

\[ \sigma^2_{\text{ND,combined}} = \sigma^2_{\nu} + \sigma^2_{\chi} + \sigma^2_{\rho}, \qquad\text{(Biot et al., 2025, Eq. (11); lines 960–964)} \]

and it is invoked only where independence is defensible (Biot et al., 2025, lines 962–964).

## 2) Reaching the result from few solves, and where each breaks down

Two opposite “single‑calculation” routes emerge across papers:

- Embedded realizations with variance subtraction (EMC). EMC embeds $ outer samples of the uncertain inputs inside one transport calculation; it estimates the total output variance across the $ samples and subtracts the inner variance average scaled by histories (Biot et al., 2025, Eq. (8), lines 471–476). This avoids hundreds of separate TMC runs. Empirically, EMC matches TMC and deterministic sensitivities on an analytic infinite‑medium benchmark and a spherical mixture, delivering $\sigma_{\text{ND}}$ that agrees within statistical uncertainty (Biot et al., 2025, Table 4, lines 982–1063; Table 5, lines 1095–1195). Degradation arises when perturbations are large enough to change the fission‑source shape between samples (e.g., 1% density perturbation): without re‑converging the source each time, the variance partitioning is biased and discrepancies with TMC appear (Biot et al., 2025, lines 1357–1375). EMC is also sensitive to how inner statistics are computed (batches vs histories) and to implementation details in tally accumulation and parallelism (Biot et al., 2025, Sec. 4.1–4.3, lines 522–570).

- Exact‑theory propagation from a single forward run (EPT). EPT evaluates $\Delta k$ for many perturbations using a single unperturbed transport solve by computing the perturbed adjoint flux with a perturbation‑included IFP (PIFP) method and correlated sampling (Jo and Lee, 2026, lines 174–186). In a PLUS7 fuel assembly, 28 boron‑concentration cases are handled in 0.50 h, replacing 29 direct MC runs that take 7.54 h—a 5.1\times$ speed‑up (Jo and Lee, 2026, lines 1104–1109). Degradation regimes are primarily those of first‑order methods (DOS, AWP), which exhibit very large errors for strong perturbations (hBc22{,}015$ to $+9{,}481$ pcm, Jo and Lee, 2026, lines 1081–1087). EPT itself remains highly accurate even at the largest boron change (0→5000 ppm) with 6 pcm error relative to DP (Jo and Lee, 2026, lines 1084–1087). Thus, the failure regimes of EMC and first‑order perturbation are largely complementary: EMC’s variance split suffers when the source shape changes across embedded samples, whereas first‑order perturbation collapses when higher‑order terms dominate. EPT avoids the latter by using the perturbed adjoint.

Overlap vs complementarity: the two routes can both degrade when a perturbation makes the fission source of the perturbed state diverge significantly from the base (Jo and Lee, 2026, lines 1620–1625; Biot et al., 2025, lines 1363–1369). But in practice, EMC’s issue is the statistical decomposition during source evolution, while first‑order perturbation’s issue is the truncation error; exact perturbation sidesteps first‑order truncation entirely.

## 3) Common scale, dominant error, and cost

Which outputs can go onto a common scale?

- Random ND uncertainty (EMC) on {\text{eff}}$ is reported directly as $\sigma_{\text{ND}}$ in pcm (Biot et al., 2025, Table 4–5). Representation‑induced shifts (ML‑thinning) are reported as absolute $|\Delta k_{\text{eff}}(t)|$ in pcm (Hashemi et al., 2026, lines 1366–1371). Both are in pcm on {\text{eff}}$ and thus can share a numerical scale, but they represent different statistics (dispersion vs bias). EPT’s “error” is a method‑vs‑DP difference on $\Delta k$; we cite it to compare perturbation solvers, not ND uncertainty.

Putting figures on a common pcm scale with statistics named:

- EMC, analytic benchmark (EMC column): $\bar\nu$ 330.5 pcm, $\chi$ 90.89 pcm, $\rho_{\text{Pu-239}}$ 92.54 pcm, Combined 351.9 pcm ($\sigma_{\text{ND}}$, Biot et al., 2025, Table 4, lines 1047–1054).
- EMC, spherical benchmark (EMC column): Combined 431.2 pcm ($\sigma_{\text{ND}}$, Biot et al., 2025, Table 5, lines 1188–1195).
- ML‑thinned library (VVER‑1000): mean $|\Delta k_{\text{eff}}(t)|$ 29.21 pcm, maximum 96.79 pcm (Hashemi et al., 2026, lines 1366–1371, 1449–1451).
- EPT vs first‑order, PLUS7 boron: at 5000 ppm, EPT error 6 pcm; worst first‑order at the same sweep reaches tens of thousands of pcm in magnitude (Jo and Lee, 2026, lines 1081–1087).

Derived calculations (three or more, with substitutions):

1) Quadrature sum of EMC analytic components (Biot et al., 2025, Eq. (11); Table 4):

\[ \begin{aligned}
\sigma_{\text{quad}} &= \sqrt{\sigma_\nu^2+\sigma_\chi^2+\sigma_\rho^2} \
&= \sqrt{(330.5)^2 + (90.89)^2 + (92.54)^2}\;\text{pcm} \
&= 355.04\;\text{pcm}.
\end{aligned} \]

Discrepancy to the reported EMC combined (351.9 pcm) is

\[ \Delta_{\text{quad}} = 355.04 - 351.9 = 3.14\;\text{pcm}. \]

2) Cost ratios for EMC vs reference on the spherical benchmark (Biot et al., 2025, Table 6, lines 1215–1255):

\[ \text{speedup}_{\nu}=\frac{196\,\text{min}}{16\,\text{min}}=12.25,\quad \text{speedup}_{\chi}=\frac{174}{18}=9.67,\quad \text{speedup}_{\rho}=\frac{88}{19}=4.63,\quad \text{speedup}_{\text{comb}}=\frac{223}{20}=11.15. \]

On the analytic benchmark, the text also reports TMC $\approx$ 226 min vs EMC $\approx$ 34 min ($\nu,\rho$) and $\approx$ 16 min ($\chi$, combined), implying $\approx 6.6\times$ and $\approx 14\times$ speed‑ups, respectively (Biot et al., 2025, lines 866–871, 965–968).

3) Library‑compression speed‑ups from wall‑time reductions (Hashemi et al., 2026, lines 1447–1449): with fractional reductions {\text{EPR}}=0.1781$ and {\text{VVER}}=0.425$, the multiplicative speed‑up is

\[ S = \frac{1}{1-r} \quad\Rightarrow\quad S_{\text{EPR}}=\frac{1}{0.8219}=1.2167,\; S_{\text{VVER}}=\frac{1}{0.575}=1.7391. \]

4) Cross‑scale ratio for context only (dispersion vs bias, not like‑for‑like):

\[ \text{ratio} = \frac{\sigma_{\text{ND,combined}}}{\text{mean}|\Delta k_{\text{VVER}}|} = \frac{351.9}{29.21} = 12.05. \]

5) Perturbation‑solver contrast at the same PLUS7 point (Jo and Lee, 2026, lines 1081–1087):

\[ \frac{\text{worst first‑order error}}{\text{EPT error at 5000 ppm}} = \frac{22015\,\text{pcm}}{6\,\text{pcm}} = 3.67\times 10^3. \]

Dominant error in a realistic full‑core calculation and cost: In steady‑state thermal PWR problems akin to those in the sources, the library‑representation bias envelope (≈ 30–100 pcm in VVER‑1000; Hashemi et al., 2026) is small compared to the ND‑driven random spread that EMC reports even on simple analytic/spherical eigenvalue cases (≈ 350–430 pcm; Biot et al., 2025). EPT addresses a different error—the algorithmic error of the perturbation solver—showing that exact theory keeps errors at ≲10 pcm even at 5000 ppm boron, while first‑order approaches can be off by thousands of pcm (Jo and Lee, 2026). For large “many‑perturbation” studies (boron sweeps, temperature coefficients), EPT offers the dominant cost reduction (≈15× over direct perturbations for PLUS7); for ND uncertainty propagation, EMC yields ≈5–12× vs TMC depending on the case; for routine full‑core depletions, ML‑thinned libraries yield 1.22–1.74× throughput improvements with a bounded $|\Delta k|$ envelope.

# Disagreements

- Opposite failure regimes (addresses cross‑source Q2 and Q1). First‑order perturbation (DOS/AWP) degrades catastrophically for strong perturbations—e.g., in PLUS7 boron from 0 to 5000 ppm, errors of −22,015 to +9,481 pcm appear (Jo and Lee, 2026, lines 1081–1087). EPT, by contrast, remains accurate there (6–14 pcm error). EMC’s degradation is unrelated: it appears when the perturbation changes the fission source shape enough that a single embedded run cannot maintain correct variance decomposition without re‑converging the source (Biot et al., 2025, lines 1357–1370). Thus, the perturbation‑magnitude limit that breaks first‑order methods does not invalidate EPT; and EMC’s main risk is source‑convergence/inner‑variance estimation rather than truncation of higher‑order terms.

- What can be compared on a common scale (addresses cross‑source Q3 and Q1). Although EMC $\sigma_{\text{ND}}$ (random spread) and ML‑thinned $|\Delta k|$ (bias envelope) are both reported in pcm, they are different statistics. Directly ranking “351.9 pcm” vs “29.21 pcm” as uncertainties would be a category error. Our combined‑scale presentation retains the statistic labels and uses the cross‑scale ratio only for context, not as a like‑for‑like uncertainty comparison (Biot et al., 2025, Table 4; Hashemi et al., 2026, lines 1366–1371).

- Efficiency baselines. On the spherical benchmark, EMC total times imply ≈5–12× over TMC depending on the perturbed input (Biot et al., 2025, Table 6). On PLUS7, EPT is ≈15× over DP for 28 boron cases (Jo and Lee, 2026, lines 1104–1109). On full‑core depletions, ML‑thinned libraries deliver 1.22× (EPR) to 1.74× (VVER‑1000) acceleration (Hashemi et al., 2026, lines 1447–1449). The “single‑calculation” idea thus manifests in three distinct ways whose speed‑ups are not directly comparable outside their baselines.

# Gaps

- EMC under spatially realistic, source‑evolving full‑core problems. The EMC paper notes discrepancies for large density perturbations that change the fission source (Biot et al., 2025, lines 1359–1369). A gap remains on quantifying how often realistic full‑core perturbations (e.g., burnup‑induced spectral shifts) compromise the inner/outer variance separation; a systematic suite on industry‑standard full‑core inputs would close this.

- Representation‑thinning beyond the selected 23 nuclides and outside thermal PWR spectra. The study explicitly limits the thinning to a curated 23‑nuclide set (Hashemi et al., 2026, lines 173–176, 206–207). A gap remains on whether similar $|\Delta k|$ envelopes hold for fast‑spectrum systems, for non‑dominant nuclides, or under more aggressive thinning.

- Exact perturbation variance and robustness for multi‑parameter sweeps at full‑core scale. EPT’s accuracy against DP is excellent in assembly‑scale tests (Jo and Lee, 2026), but future work should quantify statistical variance and wall‑time at full‑core granularity (e.g., coupled temperature/boron/Xe/Sm with realistic depletion chains) and confirm that correlated‑sampling variance remains bounded when features (e.g., resonance shielding) change.

- ND covariance realism and dominance claim in full‑core context. EMC benchmark magnitudes (≈350–430 pcm) are from analytic/spherical set‑ups with specific parameterizations of $\bar\nu$, $\chi$, and $\rho_{\text{Pu-239}}$. A gap remains in translating those to library‑wide covariance‑driven $\sigma_{\text{ND}}$ on realistic full‑core inputs; TMC/GRS campaigns (Koning and Rochman, 2008) or adjoint‑sensitivity + covariance folding could provide corroboration.

# Future Work

- Source‑aware EMC: add per‑perturbation inactive cycles or super‑history strategies that ensure fission‑source convergence for each embedded sample (Biot et al., 2025, lines 1371–1376). Evaluate the trade‑off in runtime vs bias removal on spatially heterogeneous cores.

- Broaden ML‑thinning: extend thinning to a larger nuclide set and to fast/epithermal spectra; track $|\Delta k|$, reaction‑rate errors, and inventory impacts. Cross‑validate with other libraries (ENDF/B‑VIII.0, JEFF‑3.3, JENDL‑5) to test generality (Brown et al., 2018; Plompen et al., 2020; Iwamoto et al., 2023).

- Full‑core EPT campaigns: apply PIFP‑EPT to coupled reactivity‑coefficient maps (moderator density, fuel temperature) and to boron/xenon/poison sweeps at core scale; report both error envelopes (vs DP) and wall‑time, and compare to first‑order AWP/DOS (Jo and Lee, 2026; Kiedrowski and Brown, 2011).

- Unified error ledger: in a single VVER/EPR core, report three ledgers side‑by‑side—ND $\sigma_{\text{ND}}$ (EMC/TMC/adjoint‑sensitivity), representation $|\Delta k|$ (ML‑thinning variants), and solver perturbation error (EPT vs AWP/DOS)—with costs normalized to common baselines.

## Evidence audit (locators and extracted values)

- Biot et al. (2025): governing relation (Sec. 3.2, Eq. (8), lines 471–476): $\langle\Delta^2 Z\rangle = \langle\sigma^2_{\hat Z}\rangle - \langle\Sigma_Y\rangle/N$.
- Biot et al. (2025): estimators (Sec. 3.2, Eqs. (5)–(7), lines 430–456): $\langle\hat Z\rangle = M^{-1}\sum_m \hat Z(X_m)$; definitions of $\langle\sigma^2_{\hat Z}\rangle$, $\langle\Sigma_Y\rangle$.
- Biot et al. (2025): headline $\sigma_{\text{ND}}$ (Table 4, lines 1047–1054): $\bar\nu$ 330.5 pcm; $\chi$ 90.89 pcm; $\rho_{\text{Pu-239}}$ 92.54 pcm; Combined 351.9 pcm.
- Biot et al. (2025): consistency (Sec. 6.1.3, lines 958–964): quadrature vs combined differ by ~3.5 pcm.
- Biot et al. (2025): degradation (Sec. 6.2, lines 1357–1370): 1% density perturbation changes source; EMC disagreement.
- Biot et al. (2025): cost (Sec. 6.1.2–6.1.3, lines 866–871, 965–968; Table 6, lines 1215–1255): TMC vs EMC minutes and speed‑ups.
- Hashemi et al. (2026): headline $|\Delta k|$ (Results, lines 1366–1371, 1449–1451): mean 29.21 pcm; 95th 55.36 pcm; max 96.79 pcm; EOC 11.12 pcm.
- Hashemi et al. (2026): efficiency (Abstract/Conclusions, lines 17–21, 1447–1449): −17.81% (EPR), −42.5% (VVER) wall‑time.
- Hashemi et al. (2026): method scope (Table 1 & text, lines 173–176, 206–207): thinning a 23‑nuclide set.
- Jo and Lee (2026): governing equation (Sec. 2.1, Eq. (7), lines 152–170): $\Delta k/k_2^2 = \langle \phi_2^*, \lambda_1\Delta H S_1\rangle / \langle \phi_2^*, \lambda_1(H_1+\Delta H) S_1\rangle$.
- Jo and Lee (2026): accuracy (Sec. 3, Fig. 6 text, lines 1081–1087): DOS −22,015 pcm; AWP(DOS) −2,246 pcm; AWP(CS) 9,481 pcm; EPT 6 pcm at 5000 ppm; EPT max 14 pcm.
- Jo and Lee (2026): cost (Sec. 3, Fig. 6 text, lines 1104–1109): DP 7.54 h vs AWP/EPT 0.50 h → 15.1×.

# References

- Biot, G., Ducru, P., Sobes, V., Lewis, A., Forget, B. (2025). Extending Embedded Monte Carlo as a novel method for nuclear data uncertainty quantification. EPJ Nuclear Sciences & Technologies 11, 63. (Biot et al., 2025).
- Hashemi, S. A., Macián‑Juan, R., Ohlerich, M. (2026). Evaluating machine learned nuclear data precision in full core nuclear reactor Monte Carlo neutronics and computational efficiency analyses. Scientific Reports. (Hashemi et al., 2026).
- Jo, Y., Lee, D. (2026). Development of an adjoint flux calculation technique for exact perturbation theory in Monte Carlo transport. EPJ Nuclear Sciences & Technologies 12, 4. (Jo and Lee, 2026).
- Koning, A. J., Rochman, D. (2008). Towards sustainable nuclear energy: Putting nuclear data to work. Annals of Nuclear Energy 35, 2024. (Koning and Rochman, 2008).
- Kiedrowski, B. C., Brown, F. B. (2011). Comparison of the Monte Carlo adjoint‑weighted and differential operator perturbation methods. Progress in Nuclear Science and Technology 2, 836. (Kiedrowski and Brown, 2011).
- Kiedrowski, B. C., Brown, F. B., Wilson, P. P. H. (2011). Adjoint‑weighted tallies for continuous‑energy Monte Carlo $‑eigenvalue calculations. Nuclear Science and Engineering 168, 226. (Kiedrowski et al., 2011).
- Shim, H. J., Kim, C. H. (2011). Adjoint sensitivity and uncertainty analyses in Monte Carlo forward calculations. Journal of Nuclear Science and Technology 48, 1453. (Shim and Kim, 2011).
- Terranova, N., Mancusi, D., Zoia, A. (2018). New perturbation and sensitivity capabilities in TRIPOLI‑4. Annals of Nuclear Energy 121, 335. (Terranova et al., 2018).
- Brown, D. et al. (2018). ENDF/B‑VIII.0: The 8th major release of the nuclear reaction data library. Nuclear Data Sheets 148, 1–142. (Brown et al., 2018).
- Plompen, A. J. et al. (2020). The JEFF‑3.3 evaluated nuclear data library. European Physical Journal A 56, 1–108. (Plompen et al., 2020).
- Iwamoto, O. et al. (2023). Japanese Evaluated Nuclear Data Library version 5 (JENDL‑5). Journal of Nuclear Science and Technology 60, 1–60. (Iwamoto et al., 2023).
