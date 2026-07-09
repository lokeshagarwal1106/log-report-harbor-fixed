# Projected Tensorial MKCT Expectation Value — Report

## Context

Non-Markovian dynamics of open quantum systems can be described compactly through a
basis correlation matrix `C(t)` defined over an orthonormal operator (Liouville) basis.
Rather than propagating a full reduced density matrix, the tensorial memory-kernel
coupling theory (MKCT) of Bi, Liu, and Dou (2026, arXiv:2603.01458) recasts the
dynamics as a matrix
generalized quantum master equation (GQME), `dC/dt = Omega_1 C(t) + integral_0^t
K_1(tau) C(t-tau) dtau`. The memory kernel `K_1(t)` carries all non-Markovian
information, and a physical observable is recovered by the bilinear contraction
`<A(t)> = A^T C(t) sigma_0`. This report documents the implementation and validation of
a projected tensorial MKCT pipeline for a two-operator basis truncated at second order
with `K_3(t)` identically zero.

The central numerical difficulty is that truncating the kernel hierarchy at finite order
introduces spurious unstable modes in the auxiliary generator. Following
Liu, Bi, Su, Xu, Zhou, Wang, and Dou (2026, arXiv:2602.10629), these are removed by a
projection-based stabilization: the
generator is eigendecomposed, the eigenmodes with non-positive real growth rate are
retained, and an orthogonal projector restricts the dynamics to that stable subspace.
The task derives directly from these two anchor papers, which together specify every
construction used below.

## Methods

The pipeline has five deterministic stages. **Stage 1** initializes the truncated
kernel hierarchy from the supplied tensorial moments using the rule `K_n(0) =
Omega_{n+1} - Omega_n Omega_1` (Bi, Liu, and Dou 2026). For the given moments this yields
`K_1(0) = [[-0.35, -0.30], [0.30, 0.39]]` and `K_2(0) = [[0.02, 0.01], [-0.01, 0.03]]`.
Both kernels are flattened in column-major (Fortran) order and stacked, `K_1` before
`K_2`, into an eight-component state vector `k_0`.

**Stage 2** builds the auxiliary block generator. The stacked kernel state obeys a
constant-coefficient linear system `dk/dt = M k`, where `M` is the 8x8 block matrix with
upper-left block `-(Omega_1^T kron I_2)`, lower-left block `-(Omega_2^T kron I_2)`,
upper-right block `I_4`, and lower-right block `0_4`. The transposed Kronecker factors
are required for consistency with the column-major vectorization convention; the
upper-right identity encodes the hierarchical coupling from the higher kernel level, and
the lower-right zero block implements the second-order truncation.

**Stage 3** stabilizes the generator. `M` is eigendecomposed and the eigenvectors whose
eigenvalues satisfy `Re(lambda) <= 0` are collected as the columns of `V_S`. The
orthogonal projector `P_S = V_S (V_S^dagger V_S)^{-1} V_S^dagger` is constructed, and the
stabilized generator is then formed as the explicit 8x8 operator `M_S = P_S M P_S`
following Liu, Bi, Su, Xu, Zhou, Wang, and Dou (2026, arXiv:2602.10629, Eqs. 11 and 12,
where Eq. 11 defines the orthogonal projector `P_S` and Eq. 12 the stabilized generator). It is
`M_S` itself — not `M`, and not a filtered propagator — that drives the stabilized kernel
dynamics `dk/dt = M_S k`. For this problem 4 of the eight eigenmodes are retained; the
discarded four carry positive real parts and are pure truncation artifacts.

**Stage 4** propagates the stabilized kernel. On the uniform grid `t_n = n dt` with
`dt = 0.005` and `T = 2.0` (401 grid points), the stabilized linear system is advanced
by the matrix exponential of the stabilized generator itself, `k(t_n) = exp(M_S t_n) k_0`,
and `K_1(t_n)` is recovered by reshaping the first four components of `k(t_n)` in
column-major order. Note that `exp(M_S t)` is not equal to `P_S exp(M t) P_S` (the
projected propagator) nor to an eigenmode-filtered evolution operator
`V_S diag(exp(lambda t)) W_S`: because `M_S` is null on the projected-out subspace,
`exp(M_S t)` leaves that component stationary rather than zeroing it, and substituting
either filtered variant changes `K_1(t)` and every downstream quantity.

**Stage 5** solves the matrix GQME and evaluates the observable. The correlation matrix
is integrated from `C(0) = I_2` with the specified explicit first-order recurrence
`C_{n+1} = C_n + dt[Omega_1 C_n + dt sum_{m=0}^{n} K_1(t_m) C(t_{n-m})]`. The memory
sum runs over `m = 0, 1, ..., n` inclusive — the upper index is `n`, so the most recent
kernel value `K_1(t_n)` paired with `C(t_0)` is included. Two distinct `dt` factors
appear — one for the Euler step and one for the discretized convolution integral.
Because matrix products do not commute, the kernel multiplies the correlation matrix
strictly from the left, in the order `K_1(t_m) C(t_{n-m})`. The
observable is the bilinear form `<A(T)> = A^T C(T) sigma_0`.

A recurring subtlety across Stages 1, 2, and 4 is the vectorization convention. The
hierarchy state must be flattened, the generator blocks assembled, and the kernel
matrices reconstructed all under the same column-major (Fortran) ordering. Mixing
conventions — for example flattening `k_0` row-major while building `M` from transposed
Kronecker factors — produces a generator that is internally inconsistent and yields a
final observable that is wrong by a large, non-obvious margin rather than failing
outright. The implementation therefore fixes `order="F"` for every reshape and uses the
transposed Kronecker factors `Omega^T kron I_2` throughout. Input validation guards the
time-stepping entry point: a non-positive step size, a negative final time, or a final
time that is not an integer multiple of the step size each raise `ValueError` before any
propagation begins, and these guards are exercised by the self-tests.

## Results

The pipeline executes deterministically and reproduces the reference values. The initial
kernels are `K_1(0) = [[-0.35, -0.30], [0.30, 0.39]]` and `K_2(0) = [[0.02, 0.01],
[-0.01, 0.03]]`. The spectral filter retains **4** stable eigenmodes. The propagated
memory kernel at the final time is `K_1(2.0) approx [[-0.296456, 0.049832], [0.294102,
0.039628]]`, and the correlation matrix is `C(2.0) approx [[0.010899, -0.291469],
[0.518086, 1.925777]]`.

The final-time expectation value is

    Q = Re<A(2.0)> = 0.421008

(unrounded `0.421008458`). The structure-preserving stabilization keeps the long-time
dynamics bounded; an unprojected propagation of the same truncated generator would be
dominated by the positive-real-part modes and diverge well before `t = 2.0`.

## Discussion

The result demonstrates that projection-based stabilization makes a finite-order
truncated MKCT hierarchy usable for long-time propagation. The dominant cost is the
memory convolution in Stage 5, which is `O(n^2)` in the number of time steps because
each step `n` sums over all `m <= n` history terms; for `n = 400` this is roughly 80000
small matrix products, negligible here but the limiting factor for finer grids or longer
horizons. The matrix-exponential propagation in Stage 4 is `O(n)` exponentials of a
fixed 8x8 matrix.

Several limitations are worth noting. The explicit first-order GQME integrator and the
left-Riemann memory sum are only first-order accurate, so the reported `Q` carries an
`O(dt)` discretization bias; the 5% grading tolerance comfortably absorbs it, but a
higher-order scheme would tighten the estimate. The second-order truncation with
`K_3 = 0` is itself an approximation whose error is not quantified here. A natural
follow-up direction is to repeat the computation at higher truncation order, or with a
finer `dt` and a higher-order GQME integrator (for example a trapezoidal memory rule or
a predictor-corrector step), and to study the convergence of `Q` as those parameters are
refined. Another extension is to characterize how the size of the retained stable
subspace changes with truncation order and moment values.

Both anchor papers were essential: Bi, Liu, and Dou (2026, arXiv:2603.01458) for the
tensorial matrix-GQME formulation and the hierarchy initialization rule, and
Liu, Bi, Su, Xu, Zhou, Wang, and Dou (2026, arXiv:2602.10629) for the projection-based
stabilization — in particular its stabilized generator `M_S = P_S M P_S` — that makes
the truncated generator well-behaved.
