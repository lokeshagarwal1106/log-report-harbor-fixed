# Task record: 468__projected_tensorial_mkct_expectation_value

- Domain: SCI-02 (Scientific Computation)
- Task type: code_generation
- Created: 2026-07-08 (migrated to the current layout from the earlier browsing_sources.md + golden_solution.md record)

## Source

This is a multi-source task derived from two recent arXiv papers. Both PDFs are shipped inside the task at `environment/data/` and reach the agent through the image at `/home/agent/data/`.

### Source 1 (primary): tensorial MKCT matrix-GQME formulation

| Field | Value |
| --- | --- |
| Title | Generalized quantum master equation from memory kernel coupling theory |
| Authors | Rui-Hao Bi, Wei Liu, Wenjie Dou |
| Identifier / URL | arXiv:2603.01458 (v1), https://arxiv.org/abs/2603.01458 |
| Publication date | 2026 (arXiv v1, March 2026) |
| License | CC BY 4.0 (PDF metadata: creativecommons.org/licenses/by/4.0/) |
| Local file | `environment/data/2603.01458v1.pdf`, mounted at `/home/agent/data/2603.01458v1.pdf` |

Search query used: matrix generalized quantum master equation, basis correlation matrix, operator-basis autocorrelation, memory-kernel hierarchy, open quantum systems.

What the task draws from it: the matrix GQME governing the basis correlation matrix, `dC(t)/dt = Omega_1 C(t) + integral_0^t K_1(tau) C(t-tau) dtau`; the truncated kernel-hierarchy initialization rule `K_n(0) = Omega_{n+1} - Omega_n Omega_1`; and the observable reconstruction `<A(t)> = A^T C(t) sigma_0`. These are the paper-specific tensorial ingredients of the pipeline and are not recoverable from generic scalar memory-kernel theory.

### Source 2 (supporting): spectral-stabilization formulation

| Field | Value |
| --- | --- |
| Title | Projection-Based Memory Kernel Coupling Theory for Quantum Dynamics: A Stable Framework for Non-Markovian Simulations |
| Authors | Wei Liu, Rui-Hao Bi, Yu Su, Limin Xu, Zhennan Zhou, Yao Wang, Wenjie Dou |
| Identifier / URL | arXiv:2602.10629 (v1), https://arxiv.org/abs/2602.10629 |
| Publication date | 2026 (arXiv v1, February 2026) |
| License | arXiv nonexclusive-distrib 1.0 (PDF metadata) |
| Local file | `environment/data/2602.10629v1.pdf`, mounted at `/home/agent/data/2602.10629v1.pdf` |

Search query used: stabilize truncated memory-kernel hierarchy, spectral projection, stable subspace, remove positive-real eigenvalues, generator matrix, non-Markovian dynamics.

What the task draws from it: the finite-order linear generator form, the classification of generator eigenvalues into stable / neutral / unstable sets by the sign of `Re(lambda)`, and the orthogonal projector onto the stable subspace `P_S = V_S (V_S^dagger V_S)^{-1} V_S^dagger` followed by the stabilized generator `M_S = P_S M P_S`. This stabilization is a specific remedy for the instability caused by finite-order truncation, not standard textbook numerical practice.

## Eligibility

- Source type: published papers (paper-derived Code Generation task).
- Recency: primary paper arXiv:2603.01458 is dated after the August 31, 2025 single-paper cutoff; the secondary paper arXiv:2602.10629 is also after the March 31, 2025 multi-paper secondary cutoff. Both satisfy the recency rules.
- Duplication check: the `projected_tensorial_mkct_expectation_value` source pair was checked against the Airtable Research Papers / Source Library and is not a duplicate.
- Why an AI agent is needed: the task requires reading two post-cutoff papers, reconciling a column-major vectorization convention across a Kronecker-structured block generator, applying a non-obvious spectral-projection stabilization, and implementing a non-commutative memory convolution correctly. A naive implementation that guesses the conventions produces visibly wrong numbers, which is the intended failure surface for calibration.

## Construction

The task fixes a small, fully specified second-order instance of the papers' pipeline: basis dimension N = 2, hierarchy closed with `K_3(t) = 0`, three tensorial moments printed in the prompt, and a fixed time grid (`dt = 0.005`, `T = 2.0`), observable vectors, and initial condition `C(0) = I_2`. The numerical-scheme scaffolding (explicit first-order Euler step with a left-Riemann, right-inclusive memory sum) is published in the prompt because it is textbook material rather than a paper contribution, and the grader's reference values depend on it. Everything paper-specific is deliberately left out of the prompt: the explicit block form of the auxiliary generator `M`, the stabilized generator `M_S = P_S M P_S`, and the `Re(lambda) <= 0` retention rule must be recovered from the two anchor papers.

The reference oracle is `solution/solve.py`; it is fully deterministic (no randomness, no wall clock, no network) and writes every golden artifact, including `solution/answer.json`. All golden values baked into `tests/check_programmatic.py` were produced by running solve.py, never typed by hand.

## Reviewer notes

### Source mapping and key derivations

The expert solution proceeds in seven deterministic steps. Steps 1, 5, and 6 come from Bi, Liu, and Dou (2026, arXiv:2603.01458): the hierarchy initialization rule, the matrix GQME, and the observable reconstruction. Steps 2 through 4 come from Liu, Bi, Su, Xu, Zhou, Wang, and Dou (2026, arXiv:2602.10629): the auxiliary generator, its eigenvalue classification, and the stabilized generator (their Eq. 12, built from the orthogonal projector of Eq. 11).

**Step 1, initialize the kernel hierarchy.** Using $K_n(0)=\Omega_{n+1}-\Omega_n\Omega_1$ with the supplied moments:

$$
\Omega_1^2=\begin{bmatrix}0.25 & 0.0\\ 0.0 & 0.01\end{bmatrix},\qquad
\Omega_2\Omega_1=\begin{bmatrix}0.05 & -0.03\\ -0.15 & 0.04\end{bmatrix},
$$

hence

$$
K_1(0)=\Omega_2-\Omega_1^2=\begin{bmatrix}-0.35 & -0.30\\ 0.30 & 0.39\end{bmatrix},
\qquad
K_2(0)=\Omega_3-\Omega_2\Omega_1=\begin{bmatrix}0.02 & 0.01\\ -0.01 & 0.03\end{bmatrix}.
$$

Vectorize each kernel in column-major (Fortran) order and stack $K_1$ before $K_2$:

$$
k_0=\bigl[-0.35,\;0.30,\;-0.30,\;0.39,\;0.02,\;-0.01,\;0.01,\;0.03\bigr]^\top .
$$

**Step 2, build the auxiliary generator.** The stacked kernel state obeys the constant-coefficient linear system $\dot k(t)=M k(t)$ with the $8\times8$ block generator (column-major convention, so each block coupling is $-(\Omega^\top\otimes I_2)$):

$$
M=\begin{bmatrix}-(\Omega_1^\top\otimes I_2) & I_4\\[3pt]
-(\Omega_2^\top\otimes I_2) & 0_4\end{bmatrix}.
$$

Explicitly,

$$
M=\begin{bmatrix}
0.5 & 0 & 0 & 0 & 1 & 0 & 0 & 0\\
0 & 0.5 & 0 & 0 & 0 & 1 & 0 & 0\\
0 & 0 & -0.1 & 0 & 0 & 0 & 1 & 0\\
0 & 0 & 0 & -0.1 & 0 & 0 & 0 & 1\\
0.1 & 0 & -0.3 & 0 & 0 & 0 & 0 & 0\\
0 & 0.1 & 0 & -0.3 & 0 & 0 & 0 & 0\\
0.3 & 0 & -0.4 & 0 & 0 & 0 & 0 & 0\\
0 & 0.3 & 0 & -0.4 & 0 & 0 & 0 & 0
\end{bmatrix}.
$$

The upper-right $I_4$ encodes the hierarchical coupling $K_{n+1}\to K_n$; the lower-right $0_4$ implements the second-order truncation $K_3(t)\equiv0$.

**Step 3, stabilize by spectral projection.** Eigendecompose $M=V\Lambda V^{-1}$. The eight eigenvalues come in a degenerate pattern with real parts $\{-0.1663\,(\times4),\ +0.3663\,(\times4)\}$. The four eigenvectors with $\Re(\lambda)\le0$ form $V_S$; the four positive-real-part modes are unstable truncation artifacts that must be discarded, therefore **`n_stable_modes = 4`**. Construct the orthogonal projector onto the stable subspace and the stabilized generator

$$
P_S=V_S\,(V_S^\dagger V_S)^{-1}V_S^\dagger,\qquad M_S=P_S\,M\,P_S .
$$

$M_S$ is taken to its real part (the spectrum is closed under conjugation, so the imaginary residue is numerical noise).

**Step 4, propagate the stabilized kernel.** On the uniform grid $t_n=n\Delta t$ with $\Delta t=0.005$, $T=2.0$, $n_{\text{steps}}=400$ (401 grid points), propagate the stabilized linear system with the matrix exponential and recover $K_1$ by reshaping the first four components in column-major order:

$$
k(t_n)=e^{M_S t_n}k_0,\qquad K_1(t_n)=\operatorname{reshape}_F\!\bigl(k(t_n)_{1:4}\bigr).
$$

At the final time,

$$
K_1(2.0)=\begin{bmatrix}-0.29645640 & 0.04983179\\
0.29410173 & 0.03962785\end{bmatrix}\quad(\text{abs tol }5\times10^{-7}).
$$

A correctness subtlety a reviewer should check in submissions: $e^{M_S t}$ is not equal to $P_S e^{M t} P_S$ (the projected propagator), and not equal to an eigenmode-filtered evolution operator $V_S\,\mathrm{diag}(e^{\lambda t})\,W_S$. Because $M_S$ is null on the projected-out subspace, $e^{M_S t}$ leaves that component stationary rather than zeroing it; substituting either filtered variant changes $K_1(t)$ and every downstream quantity.

**Step 5, solve the matrix GQME.** Integrate $C(t)$ from $C(0)=I_2$ with an explicit first-order scheme, approximating the memory integral $\int_0^{t_n}K_1(\tau)C(t_n-\tau)\,d\tau$ by a left Riemann sum. Matrix products do not commute, so the kernel multiplies the correlation matrix from the left:

$$
C_{n+1}=C_n+\Delta t\Bigl[\Omega_1 C_n+\Delta t\sum_{m=0}^{n}K_1(t_m)\,C_{n-m}\Bigr].
$$

The double $\Delta t$ factor is essential: one factor is the Euler step, the second discretizes the convolution integral. The memory sum is right-inclusive (upper index $m=n$). At the final time,

$$
C(2.0)=\begin{bmatrix}0.01089908 & -0.29146884\\
0.51808626 & 1.92577663\end{bmatrix}\quad(\text{abs tol }5\times10^{-7}).
$$

**Step 6, evaluate the observable.** With $A=[0.6,\ 0.8]^\top$, $\sigma_0=[1.0,\ 0.0]^\top$,

$$
C(T)\sigma_0=\begin{bmatrix}0.01089908\\ 0.51808626\end{bmatrix},\qquad
\langle A(T)\rangle = 0.6(0.01089908)+0.8(0.51808626)=0.42100846 .
$$

The unrounded value is $0.42100845836640$; rounded to 6 decimal places, $Q=0.421008$.

**Step 7, assemble the answer schema.** The deterministic pipeline yields the following `answer.json` values:

- `K1_0` = `[[-0.35, -0.30], [0.30, 0.39]]`
- `K2_0` = `[[0.02, 0.01], [-0.01, 0.03]]`
- `n_stable_modes` = `4`
- `K1_final` = `[[-0.29645640, 0.04983179], [0.29410173, 0.03962785]]`
- `C_final` = `[[0.01089908, -0.29146884], [0.51808626, 1.92577663]]`
- `Q` = `0.421008`

`Q` is graded within `rtol=0.01` (1 percent); the matrix keys are graded element-wise within `rtol=0.05` with partial credit; `n_stable_modes` must match exactly. The Q tolerance is deliberately tighter than the CLI default 5 percent: the no-projection baseline (propagating the unstabilized $M$) lands about 1.9 percent off on Q, so the 1 percent gate makes the scalar check alone reject a pipeline that skips the stabilization, which is the headline contribution of the supporting paper.

**Complexity.** The dominant cost is the matrix-GQME convolution sum in Step 5. At step $n$, the explicit memory sum touches $n+1$ history terms, so a single Euler step is $O(n)$ work and the full integration to $N$ steps is $O(N^2)$ in the number of grid points. For $N = 400$ this is roughly $8 \times 10^4$ small ($2\times 2$) matrix products, negligible at the chosen grid resolution but the leading cost for finer grids or longer integration horizons. The matrix-exponential propagation in Step 4 is $O(N)$ exponentials of a fixed $8 \times 8$ matrix and the eigendecomposition in Step 3 is $O(1)$ in the time grid, so neither dominates at any realistic $N$.

**Limitations acknowledged in the golden solution.** (i) The GQME integrator is an explicit first-order Euler step with a left-Riemann memory sum; both contribute $O(\Delta t)$ discretization bias, which the 5%/1% grading tolerances absorb but a higher-order scheme would tighten. (ii) The second-order truncation $K_3(t) \equiv 0$ is itself an approximation whose error is not quantified here; the spectrum of the truncated generator $M$ does not coincide with that of the full non-truncated hierarchy. (iii) The reported `n_stable_modes` depends on a numerical spectral cut at $\Re(\lambda) = 0$; the spectrum here has a degenerate $\Re(\lambda) = -0.1663$ cluster well separated from zero, but a problem with eigenvalues near the cut would be sensitive to floating-point noise in the eigendecomposition. (iv) The orthogonal Gram-inverse projector inverts the (well-conditioned here) overlap matrix $V_S^\dagger V_S$, which would lose accuracy if the stable eigenvectors became near-parallel.

**Outlook directions a strong report may name** (the prompt requires at least one concrete follow-up in the Discussion): repeating the computation at finer $\Delta t$ and confirming the $O(\Delta t)$ scaling of the bias in $Q$; replacing the Euler step with a higher-order GQME integrator (Heun, predictor-corrector, or a trapezoidal memory rule); lifting the second-order truncation by including $K_3(t)$ with a fourth moment $\Omega_4$ and studying how $Q$ and `n_stable_modes` change with truncation order; exploring alternative orthogonal projector constructions (QR or Schur orthonormalization of $V_S$); and a convergence study of $Q$ versus $(\Delta t,\, N_{\text{trunc}})$.

### HIDDEN_CASES rationale

`tests/check_programmatic.py` carries one held-out case in `HIDDEN_CASES` whose expected values were baked from running `solution/solve.py`'s pipeline callable on the hidden inputs. Every hidden input differs from the prompt's reference case: different moments $\Omega_1,\Omega_2,\Omega_3$, different grid (`dt = 0.01`, `T = 1.0`), and a different observable vector `A = [0.5, 0.7]`. The case probes:

- **Anti-hardcoding on every graded key.** An agent that inlines the visible `answer.json` values (or the prompt's reference example) cannot pass; the checker imports the agent's module and calls `projected_tensorial_mkct_expectation_value` on the hidden inputs.
- **The spectral classification specifically.** The hidden moment set selects 6 stable modes versus the visible case's 4, so `n_stable_modes` is itself discriminating: a hardcoded 4, or a wrong sign convention in the eigenvalue filter, fails this slot.
- **The full numeric pipeline on new data.** Hidden `Q` (0.32725) differs from the visible value at the second decimal place, and `K1_final` / `C_final` are checked element-wise at the same tolerances as the visible case (Q at rtol 0.01, matrices at the CLI tolerance, `n_stable_modes` exact).

Beyond the hidden case, the executable probe also checks: the callable is exposed with the documented 7-input signature, returns a dict, is deterministic across two calls, agrees with the committed `answer.json` on the visible inputs (so a hand-edited answer.json that contradicts the code fails), and that `validate_time_grid` raises `ValueError` on `dt < 0`, `dt == 0`, `T < 0`, and `T` not an integer multiple of `dt`.

### Valid alternative implementations

The checkers grade outcomes, not implementation, so the following scientifically valid variants must and do pass:

- **Kernel propagation by stepping instead of per-point exponentials.** Computing $E=e^{M_S\Delta t}$ once and iterating $k_{n+1}=E\,k_n$ is exactly equivalent (constant generator) and cheaper; direct `expm(M_S t_n)` per grid point, as in the oracle, is equally valid.
- **Any orthonormalization of the stable subspace.** $P_S$ depends only on the span of $V_S$, so building the projector from a QR or SVD orthonormal basis ($P_S = QQ^\dagger$) gives the same matrix as the Gram-inverse form up to rounding, well inside the 5 percent matrix tolerance.
- **ODE-solver propagation of the stabilized system.** Integrating $\dot k = M_S k$ with a sufficiently accurate integrator (e.g. RK45 at tight tolerances) instead of the matrix exponential lands within the graded tolerances.
- **Equivalent generator assembly.** Building $M$ from the Kronecker identity for column-major vectorization ($\operatorname{vec}(KA) = (A^\top\otimes I)\operatorname{vec}(K)$) elementwise or via `np.kron`/`np.block` are all fine; only the resulting matrix is exercised.
- **Complex-arithmetic bookkeeping.** Keeping $M_S$ complex and taking the real part of the final observables, versus realifying $M_S$ upfront as the oracle does, changes nothing beyond rounding noise.

What must not vary: the column-major stacking convention (row-major flattening silently permutes the generator and produces plausible but wrong numbers), the left-multiplication order $K_1(t_m)\,C_{n-m}$ in the convolution, the right-inclusive memory sum, the double $\Delta t$ factor, and propagation under $M_S$ itself rather than a filtered propagator (see the Step 4 note above).
