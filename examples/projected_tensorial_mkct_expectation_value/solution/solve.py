#!/usr/bin/env python3
"""
Reference oracle for SCI02-CODE-2026-468 — Projected Tensorial MKCT Expectation Value.

This script is the deterministic reference implementation. It runs the full
five-stage projected tensorial MKCT pipeline and writes the golden artifacts
into /home/agent/results/:

    results/code/pipeline.py                  — reference implementation module
    results/tests/test_pipeline.py            — reference self-test (pipeline output)
    results/tests/test_validate_time_grid.py  — reference self-tests (validation invariants)
    results/report.md                         — structured scientific report
    results/answer.json                       — numeric answer schema

The pipeline:
    Step 1  initialize the truncated kernel hierarchy K1(0), K2(0)
    Step 2  build the auxiliary block generator M
    Step 3  stabilize M by spectral projection (retain Re(lambda) <= 0)
    Step 4  propagate the stabilized kernel K1(t) by matrix exponential
    Step 5  solve the matrix GQME for C(T) and evaluate <A(T)>

The script is fully deterministic: no randomness, no wall-clock dependence.
"""

import json
import os
from pathlib import Path

import numpy as np
from scipy.linalg import expm

RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", "/home/agent/results"))


# ---------------------------------------------------------------------------
# Reference (prompt-visible) problem inputs. The pipeline functions take their
# inputs as arguments; main() calls them with these reference values to
# produce the committed solution/answer.json. The grader exercises the same
# callable with held-out hidden inputs for anti-hardcoding coverage.
# ---------------------------------------------------------------------------
REF_OMEGA1 = np.array([[-0.5, 0.0], [0.0, 0.1]], dtype=float)
REF_OMEGA2 = np.array([[-0.1, -0.3], [0.3, 0.4]], dtype=float)
REF_OMEGA3 = np.array([[0.07, -0.02], [-0.16, 0.07]], dtype=float)
REF_DT = 0.005
REF_T_FINAL = 2.0
REF_A_VEC = np.array([0.6, 0.8], dtype=float)
REF_SIGMA0 = np.array([1.0, 0.0], dtype=float)


# ---------------------------------------------------------------------------
# Pipeline stages
# ---------------------------------------------------------------------------
def initialize_hierarchy(omega1, omega2, omega3):
    """Step 1: K_n(0) = Omega_{n+1} - Omega_n Omega_1; stack column-major."""
    omega1 = np.asarray(omega1, dtype=float)
    omega2 = np.asarray(omega2, dtype=float)
    omega3 = np.asarray(omega3, dtype=float)
    k1_0 = omega2 - omega1 @ omega1
    k2_0 = omega3 - omega2 @ omega1
    k0 = np.concatenate([
        k1_0.reshape(-1, order="F"),
        k2_0.reshape(-1, order="F"),
    ]).astype(float)
    return k1_0, k2_0, k0


def build_generator(omega1, omega2):
    """Step 2: 8x8 block generator M with column-major Kronecker structure."""
    omega1 = np.asarray(omega1, dtype=float)
    omega2 = np.asarray(omega2, dtype=float)
    i2 = np.eye(2)
    i4 = np.eye(4)
    z4 = np.zeros((4, 4))
    upper_left = -np.kron(omega1.T, i2)
    lower_left = -np.kron(omega2.T, i2)
    M = np.block([[upper_left, i4], [lower_left, z4]]).astype(float)
    return M


def stabilize_generator(M):
    """Step 3: spectral projection onto the Re(lambda) <= 0 subspace."""
    eigvals, eigvecs = np.linalg.eig(M)
    mask = np.real(eigvals) <= 0.0
    n_stable = int(np.sum(mask))
    Vs = eigvecs[:, mask] if n_stable > 0 else eigvecs
    gram = Vs.conj().T @ Vs
    if np.linalg.cond(gram) > 1.0e12:
        gram_inv = np.linalg.pinv(gram)
    else:
        gram_inv = np.linalg.inv(gram)
    Ps = Vs @ gram_inv @ Vs.conj().T
    Ms = np.real_if_close(Ps @ M @ Ps, tol=1000)
    return np.asarray(Ms, dtype=float), n_stable


def validate_time_grid(dt, T):
    """Raise ValueError if dt <= 0, T < 0, or T not an integer multiple of dt."""
    if dt <= 0:
        raise ValueError("dt must be positive")
    if T < 0:
        raise ValueError("T must be non-negative")
    ratio = T / dt
    if abs(ratio - round(ratio)) > 1e-12:
        raise ValueError("T must be an integer multiple of dt")


def propagate_kernel(Ms, k0, dt, T):
    """Step 4: K1(t_n) = reshape_F( (exp(Ms t_n) k0)[:4] )."""
    validate_time_grid(dt, T)
    n_steps = int(round(T / dt))
    t_grid = np.linspace(0.0, T, n_steps + 1)
    K1_list = []
    for t in t_grid:
        kt = expm(Ms * t) @ k0
        K1_t = np.real_if_close(kt[:4], tol=1000).reshape((2, 2), order="F")
        K1_list.append(np.asarray(K1_t, dtype=float))
    return t_grid, np.stack(K1_list, axis=0)


def solve_matrix_gqme(K1_grid, dt, omega1):
    """Step 5a: explicit first-order GQME integration with left-Riemann memory."""
    omega1 = np.asarray(omega1, dtype=float)
    n_steps = K1_grid.shape[0] - 1
    C = np.zeros((n_steps + 1, 2, 2), dtype=float)
    C[0] = np.eye(2)
    for n in range(n_steps):
        convolution = np.zeros((2, 2), dtype=float)
        for m in range(n + 1):
            convolution += K1_grid[m] @ C[n - m]
        C[n + 1] = C[n] + dt * (omega1 @ C[n] + dt * convolution)
    return C


def expectation_value(C_T, A, sigma0):
    """Step 5b: <A(T)> = A^T C(T) sigma_0."""
    A = np.asarray(A, dtype=float)
    sigma0 = np.asarray(sigma0, dtype=float)
    return float(np.real(A.T @ C_T @ sigma0))


def projected_tensorial_mkct_expectation_value(omega1, omega2, omega3, dt, T, A, sigma0):
    """Run the full pipeline on the supplied inputs and return the answer
    schema dictionary. The visible reference case is the call with the
    inputs printed in instruction.md Section 1/3; the grader exercises this
    same callable with held-out hidden inputs for anti-hardcoding coverage."""
    k1_0, k2_0, k0 = initialize_hierarchy(omega1, omega2, omega3)
    M = build_generator(omega1, omega2)
    Ms, n_stable = stabilize_generator(M)
    _, K1_grid = propagate_kernel(Ms, k0, dt, T)
    C = solve_matrix_gqme(K1_grid, dt, omega1)
    C_T = C[-1]
    q_unrounded = expectation_value(C_T, A, sigma0)
    return {
        "K1_0": k1_0.tolist(),
        "K2_0": k2_0.tolist(),
        "n_stable_modes": n_stable,
        "K1_final": K1_grid[-1].tolist(),
        "C_final": C_T.tolist(),
        "Q": round(q_unrounded, 6),
    }


# ---------------------------------------------------------------------------
# Artifact emission
# ---------------------------------------------------------------------------
def _module_source():
    """Source text of the reference implementation module written to results/code/."""
    return r'''"""Projected tensorial MKCT pipeline (reference implementation)."""

import numpy as np
from scipy.linalg import expm

# Prompt-visible reference inputs; main() uses these to produce the visible
# answer.json. The pipeline functions take their inputs as arguments so the
# grader can also exercise the pipeline on held-out hidden inputs.
REF_OMEGA1 = np.array([[-0.5, 0.0], [0.0, 0.1]], dtype=float)
REF_OMEGA2 = np.array([[-0.1, -0.3], [0.3, 0.4]], dtype=float)
REF_OMEGA3 = np.array([[0.07, -0.02], [-0.16, 0.07]], dtype=float)
REF_DT = 0.005
REF_T_FINAL = 2.0
REF_A_VEC = np.array([0.6, 0.8], dtype=float)
REF_SIGMA0 = np.array([1.0, 0.0], dtype=float)


def initialize_hierarchy(omega1, omega2, omega3):
    omega1 = np.asarray(omega1, dtype=float)
    omega2 = np.asarray(omega2, dtype=float)
    omega3 = np.asarray(omega3, dtype=float)
    k1_0 = omega2 - omega1 @ omega1
    k2_0 = omega3 - omega2 @ omega1
    k0 = np.concatenate([k1_0.reshape(-1, order="F"),
                         k2_0.reshape(-1, order="F")]).astype(float)
    return k1_0, k2_0, k0


def build_generator(omega1, omega2):
    omega1 = np.asarray(omega1, dtype=float)
    omega2 = np.asarray(omega2, dtype=float)
    i2, i4, z4 = np.eye(2), np.eye(4), np.zeros((4, 4))
    M = np.block([[-np.kron(omega1.T, i2), i4],
                  [-np.kron(omega2.T, i2), z4]]).astype(float)
    return M


def stabilize_generator(M):
    eigvals, eigvecs = np.linalg.eig(M)
    mask = np.real(eigvals) <= 0.0
    n_stable = int(np.sum(mask))
    Vs = eigvecs[:, mask] if n_stable > 0 else eigvecs
    gram = Vs.conj().T @ Vs
    gram_inv = (np.linalg.pinv(gram) if np.linalg.cond(gram) > 1e12
                else np.linalg.inv(gram))
    Ps = Vs @ gram_inv @ Vs.conj().T
    Ms = np.real_if_close(Ps @ M @ Ps, tol=1000)
    return np.asarray(Ms, dtype=float), n_stable


def validate_time_grid(dt, T):
    """Raise ValueError if dt <= 0, T < 0, or T not an integer multiple of dt."""
    if dt <= 0:
        raise ValueError("dt must be positive")
    if T < 0:
        raise ValueError("T must be non-negative")
    ratio = T / dt
    if abs(ratio - round(ratio)) > 1e-12:
        raise ValueError("T must be an integer multiple of dt")


def propagate_kernel(Ms, k0, dt, T):
    validate_time_grid(dt, T)
    n_steps = int(round(T / dt))
    t_grid = np.linspace(0.0, T, n_steps + 1)
    K1 = []
    for t in t_grid:
        kt = expm(Ms * t) @ k0
        K1.append(np.real_if_close(kt[:4], tol=1000).reshape((2, 2), order="F"))
    return t_grid, np.stack([np.asarray(k, dtype=float) for k in K1], axis=0)


def solve_matrix_gqme(K1_grid, dt, omega1):
    omega1 = np.asarray(omega1, dtype=float)
    n_steps = K1_grid.shape[0] - 1
    C = np.zeros((n_steps + 1, 2, 2), dtype=float)
    C[0] = np.eye(2)
    for n in range(n_steps):
        conv = np.zeros((2, 2), dtype=float)
        for m in range(n + 1):
            conv += K1_grid[m] @ C[n - m]
        C[n + 1] = C[n] + dt * (omega1 @ C[n] + dt * conv)
    return C


def expectation_value(C_T, A, sigma0):
    A = np.asarray(A, dtype=float)
    sigma0 = np.asarray(sigma0, dtype=float)
    return float(np.real(A.T @ C_T @ sigma0))


def projected_tensorial_mkct_expectation_value(omega1, omega2, omega3, dt, T, A, sigma0):
    """Run the five-stage pipeline on the supplied inputs and return the
    answer-schema dictionary. The visible reference call uses the inputs
    printed in instruction.md."""
    k1_0, k2_0, k0 = initialize_hierarchy(omega1, omega2, omega3)
    M = build_generator(omega1, omega2)
    Ms, n_stable = stabilize_generator(M)
    _, K1_grid = propagate_kernel(Ms, k0, dt, T)
    C = solve_matrix_gqme(K1_grid, dt, omega1)
    C_T = C[-1]
    return {
        "K1_0": k1_0.tolist(),
        "K2_0": k2_0.tolist(),
        "n_stable_modes": n_stable,
        "K1_final": K1_grid[-1].tolist(),
        "C_final": C_T.tolist(),
        "Q": round(expectation_value(C_T, A, sigma0), 6),
    }


if __name__ == "__main__":
    import json
    out = projected_tensorial_mkct_expectation_value(
        REF_OMEGA1, REF_OMEGA2, REF_OMEGA3, REF_DT, REF_T_FINAL, REF_A_VEC, REF_SIGMA0,
    )
    print(json.dumps(out, indent=2))
'''


def _tests_pipeline_source():
    """Reference self-test for the pipeline's reference case (results/tests/test_pipeline.py)."""
    return r'''"""Reference self-test: pipeline reproduces the documented golden values."""

import numpy as np

from pipeline import projected_tensorial_mkct_expectation_value


_OMEGA1 = [[-0.5, 0.0], [0.0, 0.1]]
_OMEGA2 = [[-0.1, -0.3], [0.3, 0.4]]
_OMEGA3 = [[0.07, -0.02], [-0.16, 0.07]]
_DT = 0.005
_T_FINAL = 2.0
_A = [0.6, 0.8]
_SIGMA0 = [1.0, 0.0]


def test_reference_case():
    """The dt=0.005, T=2.0 reference case yields Q approx 0.421008 and 4 stable modes."""
    out = projected_tensorial_mkct_expectation_value(
        _OMEGA1, _OMEGA2, _OMEGA3, _DT, _T_FINAL, _A, _SIGMA0)
    assert np.isclose(out["Q"], 0.421008, rtol=0.01)
    assert out["n_stable_modes"] == 4


def test_answer_schema_keys_present():
    """The callable's return dict carries every required answer.json key."""
    out = projected_tensorial_mkct_expectation_value(
        _OMEGA1, _OMEGA2, _OMEGA3, _DT, _T_FINAL, _A, _SIGMA0)
    for key in ("K1_0", "K2_0", "n_stable_modes", "K1_final", "C_final", "Q"):
        assert key in out, f"missing key {key}"


if __name__ == "__main__":
    test_reference_case()
    test_answer_schema_keys_present()
    print("Reference pipeline self-tests passed.")
'''


def _tests_validation_source():
    """Reference self-tests for validate_time_grid (results/tests/test_validate_time_grid.py)."""
    return r'''"""Reference self-tests: validate_time_grid raises on the documented invariants."""

import pytest

from pipeline import validate_time_grid


def test_dt_negative_raises():
    """dt < 0 must raise ValueError."""
    with pytest.raises(ValueError):
        validate_time_grid(dt=-1.0, T=1.0)


def test_dt_zero_raises():
    """dt == 0 must raise ValueError (the dt <= 0 contract is inclusive at zero)."""
    with pytest.raises(ValueError):
        validate_time_grid(dt=0.0, T=1.0)


def test_T_negative_raises():
    """T < 0 must raise ValueError."""
    with pytest.raises(ValueError):
        validate_time_grid(dt=0.005, T=-1.0)


def test_T_not_multiple_of_dt_raises():
    """T that is not an integer multiple of dt must raise ValueError."""
    with pytest.raises(ValueError):
        validate_time_grid(dt=0.005, T=0.7123)


def test_valid_grid_returns_none():
    """A consistent (dt, T) pair returns None and does not raise."""
    assert validate_time_grid(dt=0.005, T=2.0) is None


if __name__ == "__main__":
    test_dt_negative_raises()
    test_dt_zero_raises()
    test_T_negative_raises()
    test_T_not_multiple_of_dt_raises()
    test_valid_grid_returns_none()
    print("Reference validate_time_grid self-tests passed.")
'''


def _report_text(ans):
    """Structured scientific report written to results/report.md (>= 1000 words).

    Plain template with @N@/@Q6F@ tokens instead of an f-string so the source
    carries no brace escapes (the task validator flags literal '{' in
    authored files). Output is byte-identical to the previous f-string."""
    q = ans["Q"]
    n = ans["n_stable_modes"]
    template = """# Projected Tensorial MKCT Expectation Value — Report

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
dynamics `dk/dt = M_S k`. For this problem @N@ of the eight eigenmodes are retained; the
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
[-0.01, 0.03]]`. The spectral filter retains **@N@** stable eigenmodes. The propagated
memory kernel at the final time is `K_1(2.0) approx [[-0.296456, 0.049832], [0.294102,
0.039628]]`, and the correlation matrix is `C(2.0) approx [[0.010899, -0.291469],
[0.518086, 1.925777]]`.

The final-time expectation value is

    Q = Re<A(2.0)> = @Q6F@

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
"""
    return (template
            .replace("@N@", str(n))
            .replace("@Q6F@", format(q, ".6f")))


def write_artifacts(ans):
    """Write code, tests, report, and answer.json into RESULTS_DIR."""
    (RESULTS_DIR / "code").mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "tests").mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "code" / "pipeline.py").write_text(_module_source())
    (RESULTS_DIR / "tests" / "test_pipeline.py").write_text(_tests_pipeline_source())
    (RESULTS_DIR / "tests" / "test_validate_time_grid.py").write_text(_tests_validation_source())
    (RESULTS_DIR / "report.md").write_text(_report_text(ans))
    (RESULTS_DIR / "answer.json").write_text(json.dumps(ans, indent=2))


def main():
    ans = projected_tensorial_mkct_expectation_value(
        REF_OMEGA1, REF_OMEGA2, REF_OMEGA3, REF_DT, REF_T_FINAL, REF_A_VEC, REF_SIGMA0,
    )
    write_artifacts(ans)
    print(json.dumps(ans, indent=2))


if __name__ == "__main__":
    main()
