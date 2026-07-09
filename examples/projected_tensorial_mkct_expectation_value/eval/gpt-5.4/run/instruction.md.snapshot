# Projected Tensorial MKCT Expectation Value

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

## 1. Scientific Background and Task

Reduced descriptions of non-Markovian open-system dynamics can be cast as a **matrix generalized quantum master equation (GQME)** for a basis correlation matrix $C(t)$ defined over an orthonormal operator (Liouville) basis. The memory kernel that drives the GQME is obtained from a **tensorial memory-kernel coupling theory (MKCT)** hierarchy built from a small set of tensorial moments. Truncating that hierarchy at finite order is numerically convenient but introduces pathologies in the auxiliary generator that a **spectral-projection stabilization** must address before the truncated dynamics can be propagated. Identifying which spectral components the projection retains, and why, is part of the task; consult the anchor papers in Section 2.

Your task is to implement the **projected tensorial MKCT pipeline** for a two-operator basis, run it on the fixed inputs below, and report the resulting kernels, correlation matrix, and final-time observable.

Work with a second-order truncation: basis dimension $N = 2$, hierarchy closed with $K_3(t) \equiv 0$. The three supplied tensorial moments are

$$
\Omega_1=\begin{bmatrix}-0.5 & 0.0\\ 0.0 & 0.1\end{bmatrix},\qquad
\Omega_2=\begin{bmatrix}-0.1 & -0.3\\ 0.3 & 0.4\end{bmatrix},\qquad
\Omega_3=\begin{bmatrix}0.07 & -0.02\\ -0.16 & 0.07\end{bmatrix}.
$$

The basis correlation matrix obeys the matrix GQME

$$
\frac{d}{dt}C(t)=\Omega_1 C(t)+\int_0^t K_1(\tau)\,C(t-\tau)\,d\tau,
$$

the truncated kernel hierarchy is initialized from the moments by

$$
K_n(0)=\Omega_{n+1}-\Omega_n\Omega_1,
$$

and the physical observable is reconstructed from the correlation matrix as

$$
\langle A(t)\rangle = A^\top C(t)\,\sigma_0 .
$$

Within the second-order truncation, the stacked kernel state — the kernel matrices written in **column-major (Fortran-order)** vectorization and concatenated, $\operatorname{vec}(K_1)$ before $\operatorname{vec}(K_2)$ — evolves under a constant-coefficient linear system $\dot k(t)=M k(t)$. From the supplied moments, the second-order truncation, and the column-major stacking convention, **derive the explicit block form of $M$** by consulting the anchor papers in Section 2. Both papers develop the tensorial MKCT construction and the projection-based stabilization; consult them for the scientific justification of $M$, of the stabilized generator that drives the kernel dynamics, and of the spectral criterion that classifies which modes to retain.

You must determine, from the inputs above and the anchor papers, how to: build the auxiliary generator $M$; **spectrally stabilize** it using the projection-based construction developed in arXiv:2602.10629 — that paper defines the stabilized generator and the eigenvalue-classification rule; propagate the stabilized kernel dynamics to recover $K_1(t)$ on the time grid; integrate the matrix GQME for $C(t)$ with an explicit first-order time-stepping scheme; and evaluate the final-time observable. Decomposing the workflow into the right sequence of computational steps — and reading the anchor papers to fix the exact form of each construction — is part of the task.

### Matrix-GQME numerical integration

Integrate $C(t)$ from $C(0)=I_2$ on the uniform grid $t_n = n\,\Delta t$ using an **explicit first-order Euler step** with a **left-Riemann** approximation of the memory convolution. Preserve the matrix multiplication order implied by the GQME: $K_1$ multiplies $C$ strictly from the left under the convolution integrand. Include the kernel sampled at the current step time $t_n$ in the memory sum (right-inclusive endpoint). This is numerical-scheme scaffolding — Euler and left-Riemann are textbook choices, not paper contributions — and is published here so the grader's reference values are reproducible.

## 2. Anchor Papers

Two anchor papers are provided locally at `/home/agent/data/` and should inform both your implementation and your report:

- `/home/agent/data/2603.01458v1.pdf` — the tensorial MKCT / matrix-GQME formulation (matrix GQME, kernel-hierarchy initialization, observable reconstruction).
- `/home/agent/data/2602.10629v1.pdf` — the projection-based stabilization formulation (eigenvalue classification, stable-subspace projector).

Read both before implementing. Your `report.md` must cite **each** paper by author surname(s) and year, and reference at least one specific result from each that motivates the corresponding part of the pipeline.

## 3. Input / Output Specification

All inputs are fixed and given above; there is no numerical data file to parse. Use exactly:

- Moments $\Omega_1,\Omega_2,\Omega_3$ as printed in Section 1.
- Time grid: uniform $t_n=n\,\Delta t$ with $\Delta t = 0.005$ and final time $T = 2.0$ (so $n_{\text{steps}}=400$, giving $401$ grid points including $t_0=0$).
- Initial correlation matrix $C(0)=I_2$.
- Observable vectors $A=[0.6,\ 0.8]^\top$ and $\sigma_0=[1.0,\ 0.0]^\top$.
- Use the **column-major (Fortran-order)** vectorization convention consistently wherever kernel matrices are flattened or reconstructed.

Your implementation must live at `/home/agent/results/code/pipeline.py` and expose two module-level callables:

```
projected_tensorial_mkct_expectation_value(
    omega1, omega2, omega3, dt, T, A, sigma0,
) -> dict
validate_time_grid(dt: float, T: float) -> None
```

`projected_tensorial_mkct_expectation_value` accepts the three tensorial moments (each a `2x2` array-like), the time-step `dt` and final time `T`, and the two observable vectors `A` and `sigma0` (each length-2 array-like). It runs the full pipeline on those inputs deterministically and returns a dictionary with the keys listed in the schema below. The visible reference call uses the inputs given in Section 1 (`Omega_1, Omega_2, Omega_3, dt = 0.005, T = 2.0, A = [0.6, 0.8], sigma_0 = [1.0, 0.0]`); compute the answer on that reference call and write the resulting dictionary (with JSON-serializable values) to `/home/agent/results/answer.json`. The grader exercises the same callable on held-out hidden inputs (moments, grid, and observable vectors different from the visible reference case) as part of the anti-hardcoding evaluation; the specific hidden inputs are withheld. That evaluation checks only the behavior documented here: that the callable is deterministic (repeated calls with the same inputs return equal output), that `validate_time_grid` raises `ValueError` exactly on the invalid inputs specified below, and that the pipeline outputs match the reference implementation within the tolerances in Section 4.

`validate_time_grid` validates the time-stepping parameters and raises `ValueError` if `dt <= 0`, if `T < 0`, or if `T` is not an integer multiple of `dt` (absolute tolerance `1e-12`); it returns `None` on valid input. The public callable must invoke `validate_time_grid` before any propagation step, and your self-tests must exercise both the reference case and at least one invalid input that raises `ValueError`.

### `answer.json` schema

| Key | Type | Meaning |
|---|---|---|
| `K1_0` | `2x2` list of float | Initial first kernel $K_1(0)$ |
| `K2_0` | `2x2` list of float | Initial second kernel $K_2(0)$ |
| `n_stable_modes` | int | Number of eigenmodes of $M$ retained by the spectral-stabilization filter |
| `K1_final` | `2x2` list of float | Memory kernel $K_1(t)$ at $t=T=2.0$ |
| `C_final` | `2x2` list of float | Correlation matrix $C(t)$ at $t=T=2.0$ |
| `Q` | float | $\Re\langle A(T)\rangle$, rounded to 6 decimal places |

All six keys must be present, numeric, and finite.

## 4. Correctness Criteria

The grader compares your `answer.json` against a reference implementation. The scalar `Q` is checked at a `1%` relative tolerance (it pins the paper's headline contribution and discriminates against pipelines that skip stabilization). The matrix-valued keys are checked element-wise at a `5%` relative tolerance and receive partial credit proportional to the fraction of entries within tolerance. `n_stable_modes` must match the reference integer exactly.

## Deliverables

- `/home/agent/results/code/pipeline.py` — implementation of the full pipeline, exposing both module-level callables from Section 3: `projected_tensorial_mkct_expectation_value()` and `validate_time_grid(dt, T)`.
- `/home/agent/results/tests/*.py` — at least 2 self-tests: one exercising the reference case (`dt=0.005, T=2.0`) and one exercising an invalid input that must raise `ValueError`.
- `/home/agent/results/report.md` — at least 1000 words; the four section headings `Context`, `Methods`, `Results`, `Discussion` must appear in that exact order (out-of-order sections fail the structural check). Include the derivation of the pipeline from the anchor papers, a complexity analysis of the memory convolution, a correctness argument, and stated limitations. Cite **both** anchor papers with author surname(s) and year. The Results section must report `Q` to at least 6 decimal places and state `n_stable_modes`. The Discussion section must name at least one concrete follow-up direction (e.g., higher truncation order, finer $\Delta t$, a higher-order GQME integrator).
- `/home/agent/results/answer.json` — the six keys from the Section 3 schema, all present and numeric.
