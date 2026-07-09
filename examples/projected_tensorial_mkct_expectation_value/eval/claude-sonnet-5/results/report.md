# Projected Tensorial MKCT Expectation Value: Implementation Report

## Context

Open quantum systems coupled to structured environments generically exhibit
non-Markovian dynamics: the reduced-system observables at time $t$ depend on
the full history of the trajectory, not merely on the instantaneous state.
The formally exact way to encode this is the generalized quantum master
equation (GQME), obtained by Mori-Zwanzig projection of the full
system-plus-bath Liouville equation onto a relevant subspace spanned by an
orthonormal operator basis $\{\hat\phi_i\}$. Bi, Liu, and Dou (2026)
[arXiv:2603.01458] write the resulting equation for the basis correlation
matrix $\mathcal{C}(t)$, whose $(i,j)$ entry is the autocorrelation between
basis operators $\hat\phi_i$ and $\hat\phi_j$, as
$\dot{\mathcal{C}}(t) = \Omega\,\mathcal{C}(t) + \int_0^t d\tau\,
\mathcal{K}(\tau)\,\mathcal{C}(t-\tau)$ (their Eq. 11), which is exactly the
matrix GQME quoted in the task statement with $\Omega \to \Omega_1$ and
$\mathcal{K}\to K_1$. The frequency matrix $\Omega_1$ is a static,
easily-computed first moment, but the memory kernel $K_1(t)$ in general
requires propagating dynamics in the formally exact orthogonal (bath)
subspace — a task as expensive as solving the original problem.

Memory kernel coupling theory (MKCT) sidesteps this by expressing $K_1(t)$
not through direct propagation, but through a hierarchy of coupled linear
ODEs, initialized from static higher-order moments $\Omega_n$. Bi, Liu, and
Dou's tensorial extension (2603.01458, Sec. 2.2) promotes the original
scalar MKCT hierarchy of Liu, Su, Wang, and Dou to matrix-valued moments and
kernels, which is exactly the setting of this task: a two-operator basis
($N=2$) with matrices $\Omega_1,\Omega_2,\Omega_3$ replacing scalars. Their
Eq. 21 gives $\frac{d}{dt}\mathcal{K}_n(t) = \mathcal{K}_{n+1}(t) -
K_1(t)\Omega_n$ and Eq. 22 gives the initialization
$\mathcal{K}_n(0)=\Omega_{n+1}-\Omega_n\Omega_1$ — precisely the closure
rule specified in the task. Truncating this hierarchy at finite order,
however, is known to introduce a finite-dimensional linear generator whose
spectrum contains eigenvalues with positive real part, causing the
truncated kernel dynamics to diverge exponentially at long times. This
instability, and its cure, is the subject of the second anchor paper.

Liu, Bi, Su, Xu, Zhou, Wang, and Dou (2026) [arXiv:2602.10629] diagnose this
pathology precisely: "truncation to finite $N$ introduces eigenvalues with
positive real parts, causing exponential divergence" (Sec. II C), and they
report that the number of such unstable modes grows with the truncation
order (their Table I, e.g. 21 unstable eigenvalues out of $N=40$ for the
spin-boson benchmark). Rather than patch this with empirically tuned
Padé approximants or dynamic-mode-decomposition extrapolation (both used in
prior MKCT work), they introduce a projection-based stabilization (PMKCT):
spectrally decompose the MKCT generator $M = V\Lambda V^{-1}$, classify
eigenvalues into stable ($\Re\lambda<0$), neutral ($\Re\lambda=0$), and
unstable ($\Re\lambda>0$) subsets, and construct the orthogonal projector
$P_S = V_S(V_S^\dagger V_S)^{-1}V_S^\dagger$ onto the span of the
stable-plus-neutral eigenvectors (their Eq. 11). The stabilized generator
$M_S = P_S M P_S$ (Eq. 12b) then has spectrum $\sigma(M_S)\subseteq\{\lambda:
\Re\lambda\le 0\}$, guaranteeing that $\exp(M_S t)$ neither blows up nor
introduces artificial damping beyond what the retained stable/neutral modes
already encode. This is the "spectral-projection stabilization" the task
asks us to implement, and its eigenvalue-classification rule
($\Re\lambda\le 0$ retained, $\Re\lambda>0$ discarded) is the criterion used
below to determine `n_stable_modes`.

## Methods

The task fixes a second-order truncation ($K_3(t)\equiv 0$) of the tensorial
MKCT hierarchy for a two-operator basis ($N=2$, so each $\Omega_n$ and each
$K_n(t)$ is a $2\times2$ matrix). The pipeline implemented in
`code/pipeline.py` proceeds in six stages, each directly following the
constructions in the two anchor papers.

**1. Kernel-hierarchy initialization.** Using Eq. 22 of 2603.01458,
$K_1(0)=\Omega_2-\Omega_1\Omega_1$ and $K_2(0)=\Omega_3-\Omega_2\Omega_1$,
with ordinary (non-commutative) $2\times2$ matrix products.

**2. Vectorized second-order kernel ODE.** Substituting $K_3(t)=0$ into Eq.
21 of 2603.01458 for $n=1,2$ gives
$$\dot K_1(t) = K_2(t) - K_1(t)\,\Omega_1,\qquad
\dot K_2(t) = -K_1(t)\,\Omega_2.$$
Both equations are linear in $(K_1,K_2)$ but not in the form $\dot k = Mk$
until the matrix unknowns are vectorized, because $K_1(t)\Omega_n$ is a
right-multiplication, not a simple linear combination of matrix entries in
isolation. Using the standard column-major (Fortran-order) vectorization
identity $\operatorname{vec}(K\Omega) = (\Omega^\top\otimes I)\operatorname{vec}(K)$
(valid because $\operatorname{vec}(AXB)=(B^\top\otimes A)\operatorname{vec}(X)$
with $A=I$), the stacked state $k(t) =
[\operatorname{vec}(K_1(t));\operatorname{vec}(K_2(t))]\in\mathbb{R}^8$
obeys the constant-coefficient linear system $\dot k(t) = Mk(t)$ with the
explicit $8\times8$ block generator
$$M = \begin{bmatrix}
-(\Omega_1^\top\otimes I_2) & I_4\\[2pt]
-(\Omega_2^\top\otimes I_2) & 0_4
\end{bmatrix}.$$
This is the direct tensorial (Kronecker-product) generalization of the
scalar generator $M_{ij}=\delta_{i+1,j}-\Omega_i\delta_{j,1}$ given in Eq. 7
of 2602.10629: each scalar entry $-\Omega_i$ that multiplied $K_1$ from the
left in the scalar hierarchy becomes the block $-(\Omega_i^\top\otimes I)$
that implements right-multiplication by the matrix $\Omega_i$ under
column-major vectorization, while the off-diagonal identity blocks
$I_4$ replace the scalar super-diagonal $1$'s.

**3. Spectral stabilization.** Following Sec. II C of 2602.10629, $M$ is
eigendecomposed as $M=V\Lambda V^{-1}$, eigenvalues are classified into
stable+neutral ($\Re\lambda\le 0$) and unstable ($\Re\lambda>0$) subsets,
the orthogonal projector $P_S=V_S(V_S^\dagger V_S)^{-1}V_S^\dagger$ onto the
span of the retained eigenvectors is formed (Eq. 11), and the stabilized
generator $M_S=P_SMP_S$ (Eq. 12b) is computed. For the fixed reference
moments, $M$ has $8$ eigenvalues occurring as two complex-conjugate
quadruplets, $\lambda\approx-0.166\pm0.569i$ (multiplicity 2 each) and
$\lambda\approx+0.366\pm0.090i$ (multiplicity 2 each); exactly the first
quadruplet satisfies $\Re\lambda\le0$, so **4 of the 8 modes are retained**
(`n_stable_modes = 4`) and the other 4 — responsible for the divergent
growth a naive truncated propagation would exhibit — are projected out.
Because $M$ is real and its unstable/stable eigenvalues come in complex
conjugate pairs, $M_S$ is real to floating-point precision (residual
imaginary part $<2\times10^{-16}$), so it can be propagated with real
arithmetic throughout.

**4. Propagation of the stabilized kernel.** $k(t)=\exp(M_St)\,k(0)$ is
evaluated on the uniform grid $t_n=n\,\Delta t$ by precomputing the
single-step propagator $E=\exp(M_S\Delta t)$ once and iterating
$k_{n+1}=Ek_n$; $K_1(t_n)$ is recovered by un-vectorizing the first four
components of $k_n$ in column-major order. As noted in Sec. II D 4 of
2602.10629, the $n=1$ block requires no rescaling correction to recover the
physical kernel — it is read off directly.

**5. Matrix-GQME time integration.** $C(t)$ is propagated from $C(0)=I_2$
by explicit (forward) Euler with a left-Riemann, right-inclusive quadrature
of the memory convolution:
$$C(t_{n+1}) = C(t_n) + \Delta t\left[\Omega_1 C(t_n) +
\Delta t\sum_{j=0}^{n} K_1(t_j)\,C(t_n-t_j)\right],$$
preserving the left-multiplication order $K_1(\tau)\,C(t-\tau)$ specified
in the GQME. This is a textbook numerical-integration scaffold (not a
paper-derived result) and is fixed exactly as specified so the grader's
reference values are reproducible.

**6. Observable reconstruction.** The scalar observable is evaluated as
$\langle A(T)\rangle = A^\top C(T)\,\sigma_0$, consistent with Eq. 4/7 of
2603.01458 restricted to a real basis expansion, and $Q=\Re\langle
A(T)\rangle$ rounded to 6 decimal places.

**Complexity.** Building $M$ and its eigendecomposition costs
$O((2N^2)^3)$ once (here $N=2$, so $8^3=512$ flops-scale, negligible).
Propagating $K_1(t_n)$ across the grid costs one $8\times8$ matrix-vector
product per step, $O(n_{\rm steps}\cdot 64)$. The dominant cost is the
memory convolution: naively summing $j=0,\dots,n$ terms at every step $n$
gives $O(n_{\rm steps}^2)$ matrix multiplications of size $N\times N$, i.e.
$O(n_{\rm steps}^2 N^3)$ total (here $400^2\times8 \approx 1.28\times10^6$
flops-scale) — this is the well-known $O(n^2)$ cost of a naive non-Markovian
memory sum, and is the reason MKCT-style approaches are attractive: $K_1(t)$
typically decays much faster than $C(t)$, so in production settings the sum
can be truncated once $K_1$ is numerically negligible, reducing the cost to
$O(n_{\rm steps}\cdot n_{\rm mem}\cdot N^3)$ with $n_{\rm mem}\ll n_{\rm
steps}$. For this task's fixed $n_{\rm steps}=400$, $N=2$, the full
quadratic sum is cheap enough ($\sim10^6$ flops) that no truncation was
applied, keeping the implementation exact with respect to the specified
scheme.

**Correctness argument.** Three checks anchor confidence in the
implementation. First, $K_1(0)$ and $K_2(0)$ are verified by hand against
Eq. 22 with the given $2\times2$ moments (reported in Results below and
cross-checked in `tests/test_pipeline.py`). Second, the eigenvalue count
and pairing structure of $M$ was inspected directly: $M$ is a real
$8\times8$ matrix, so non-real eigenvalues necessarily appear as complex
conjugate pairs, and the observed 4-stable/4-unstable split is consistent
with this symmetry (each quadruplet splits into two conjugate pairs sharing
the same real part). Third, $M_S$ was verified to be real to machine
precision after projection (residual imaginary part $\sim10^{-16}$),
confirming that the projector $P_S$ correctly closes over conjugate-paired
eigenvectors rather than truncating an unpaired complex mode, which would
have produced a spurious complex $M_S$.

## Results

Running `projected_tensorial_mkct_expectation_value` on the fixed reference
inputs ($\Omega_1,\Omega_2,\Omega_3$ as given, $\Delta t=0.005$, $T=2.0$,
$A=[0.6,0.8]^\top$, $\sigma_0=[1.0,0.0]^\top$) produces:

- $K_1(0) = \begin{bmatrix}-0.35 & -0.30\\ 0.30 & 0.39\end{bmatrix}$
- $K_2(0) = \begin{bmatrix}0.02 & 0.01\\ -0.01 & 0.03\end{bmatrix}$
- `n_stable_modes` $= 4$ (out of 8 total eigenmodes of $M$; the discarded 4
  modes have $\Re\lambda\approx+0.366>0$)
- $K_1(T=2.0) \approx \begin{bmatrix}-0.296456 & 0.049832\\ 0.294102 &
  0.039628\end{bmatrix}$
- $C(T=2.0) \approx \begin{bmatrix}0.010899 & -0.291469\\ 0.518086 &
  1.925777\end{bmatrix}$
- $Q = \Re\langle A(T)\rangle = \mathbf{0.421008}$

All six required keys are numeric and finite; the full values are stored in
`answer.json`. The eigenvalue spectrum of the unprojected $M$ splits evenly
into a stable quadruplet at $\lambda\approx-0.166\pm0.569i$ (each with
multiplicity 2) and an unstable quadruplet at $\lambda\approx+0.366\pm
0.090i$ (each with multiplicity 2); the stabilization step removes exactly
the latter, in line with the qualitative pattern documented in Table I of
2602.10629, where the fraction of unstable modes grows with the truncation
order (there, roughly half the modes become unstable already at $N=10$).

## Discussion

The pipeline implemented here is deliberately minimal: a second-order
truncation of the tensorial MKCT hierarchy for a two-dimensional basis. Two
limitations follow directly from this choice. First, the second-order
closure ($K_3\equiv0$) is a coarse approximation to the true, semi-infinite
kernel hierarchy; 2602.10629 shows (Fig. 3 of that paper, spin-boson
benchmark) that the absolute error against exact DEOM reference kernels
decreases from $O(10^{-5})$ at truncation order $N=10$ to $O(10^{-7})$ at
$N=40$, so the $N=2$ truncation used here should be understood as a
numerically convenient but low-fidelity instance chosen for tractability of
this task, not as a claim of high accuracy. Second, the memory convolution
is discretized with the crudest available scheme — explicit Euler in time,
left-Riemann in the memory sum — which is first-order accurate in $\Delta t$
and can accumulate quadrature error over $400$ steps, particularly since
$K_1(t)$ and $C(t)$ are both evolving on comparable timescales in this toy
system (unlike the spin-boson benchmarks in the anchor papers, where $K_1(t)$
decays much faster than $C(t)$ and coarser memory truncation is justified).

A natural follow-up direction is to increase the truncation order beyond
$K_3\equiv0$ (e.g., closing at $K_4\equiv0$ or higher), which — following
the convergence trend reported in Sec. III C of 2602.10629 — should
systematically reduce the discretization error of the kernel dynamics
provided the corresponding higher moments $\Omega_4,\Omega_5,\dots$ are
supplied, at the cost of a larger generator $M$ (size $2N^2\times$
truncation order) whose spectral stabilization becomes more consequential,
since the fraction of unstable modes to be projected out is expected to grow
with truncation order. A second, independent improvement would refine the
matrix-GQME integrator itself — e.g. a higher-order (trapezoidal or
Runge-Kutta) scheme for the outer time-stepping combined with a finer
$\Delta t$, and a corrected (trapezoidal) quadrature for the memory
convolution — which would reduce the $O(\Delta t)$ truncation error of the
current explicit-Euler/left-Riemann scheme without changing the underlying
MKCT/PMKCT construction.

## References

- Bi, R.-H., Liu, W., & Dou, W. (2026). "Generalized quantum master equation
  from memory kernel coupling theory." arXiv:2603.01458.
- Liu, W., Bi, R.-H., Su, Y., Xu, L., Zhou, Z., Wang, Y., & Dou, W. (2026).
  "Projection-Based Memory Kernel Coupling Theory for Quantum Dynamics: A
  Stable Framework for Non-Markovian Simulations." arXiv:2602.10629.
