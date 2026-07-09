"""
Projected tensorial MKCT expectation-value pipeline.

Implements the two-operator-basis instance of the tensorial memory-kernel
coupling theory (MKCT) of Bi, Liu & Dou (arXiv:2603.01458), stabilized via
the spectral-projection construction of Liu, Bi, Su, Xu, Zhou, Wang & Dou
(arXiv:2602.10629), and propagated with an explicit first-order matrix-GQME
integrator.

Pipeline stages
---------------
1. Kernel-hierarchy initialization (2603.01458, Eq. 22):
       K_n(0) = Omega_{n+1} - Omega_n @ Omega_1.
2. Second-order-truncated kernel ODE (2603.01458, Eq. 21) with K_3(t) = 0:
       dK_1/dt = K_2(t) - K_1(t) @ Omega_1
       dK_2/dt =        - K_1(t) @ Omega_2
   Vectorized (column-major / Fortran order) using the Kronecker identity
   vec(K @ Omega) = (Omega^T kron I) vec(K), this becomes the constant-
   coefficient linear system  dk/dt = M k(t)  with the 2N^2 x 2N^2 block
   generator
       M = [ -(Omega_1^T kron I)      I      ]
           [ -(Omega_2^T kron I)      0      ].
   This is the tensorial (matrix-moment) generalization of the scalar
   generator M_ij = delta_{i+1,j} - Omega_i delta_{j,1} in
   2602.10629, Eq. 7.
3. Spectral stabilization (2602.10629, Sec. II C, Eqs. 8-12): eigendecompose
   M = V Lambda V^{-1}, classify eigenvalues into stable/neutral
   (Re(lambda) <= 0) and unstable (Re(lambda) > 0) subsets, build the
   orthogonal projector P_S = V_S (V_S^H V_S)^{-1} V_S^H onto the stable
   invariant subspace, and form the stabilized generator M_S = P_S M P_S.
4. Propagate k(t) = exp(M_S t) k(0) on the time grid and extract K_1(t)
   (2602.10629, Eq. 19 -- the n=1 block requires no inverse rescaling).
5. Integrate the matrix GQME
       dC/dt = Omega_1 C(t) + int_0^t K_1(tau) C(t-tau) dtau
   with explicit Euler in time and a left-Riemann, right-inclusive
   quadrature for the memory convolution.
6. Reconstruct the observable <A(t)> = A^T C(t) sigma0.
"""

import numpy as np
from scipy.linalg import expm

__all__ = [
    "projected_tensorial_mkct_expectation_value",
    "validate_time_grid",
]


def validate_time_grid(dt, T):
    """Validate the time-stepping parameters for the matrix-GQME integrator.

    Raises ValueError if dt <= 0, if T < 0, or if T is not an integer
    multiple of dt (absolute tolerance 1e-12). Returns None otherwise.
    """
    if dt <= 0:
        raise ValueError(f"dt must be positive, got dt={dt}")
    if T < 0:
        raise ValueError(f"T must be non-negative, got T={T}")
    n_steps = round(T / dt)
    if abs(T - n_steps * dt) > 1e-12:
        raise ValueError(
            f"T={T} is not an integer multiple of dt={dt} within tolerance 1e-12"
        )
    return None


def _vec(mat):
    """Column-major (Fortran-order) vectorization of a 2x2 matrix."""
    return np.asarray(mat, dtype=float).flatten(order="F")


def _unvec(vec4):
    """Inverse of _vec: reshape a length-4 vector into a 2x2 matrix."""
    return np.asarray(vec4, dtype=float).reshape((2, 2), order="F")


def _build_generator(omega1, omega2):
    """Build the 8x8 block MKCT generator M for the second-order truncation.

    Stacked state k = [vec(K1); vec(K2)] (column-major vec, K1-block first).
    M = [[-(Omega1^T kron I), I], [-(Omega2^T kron I), 0]]
    """
    I2 = np.eye(2)
    M = np.zeros((8, 8), dtype=float)
    M[0:4, 0:4] = -np.kron(omega1.T, I2)
    M[0:4, 4:8] = np.eye(4)
    M[4:8, 0:4] = -np.kron(omega2.T, I2)
    return M


def _stabilize(M):
    """Spectral-projection stabilization of the MKCT generator (2602.10629).

    Classifies eigenvalues of M into stable+neutral (Re <= 0) and unstable
    (Re > 0) subsets, builds the orthogonal projector onto the stable
    invariant subspace, and returns the stabilized generator M_S together
    with the number of retained (stable+neutral) modes.
    """
    eigvals, eigvecs = np.linalg.eig(M)
    stable_mask = eigvals.real <= 0.0
    n_stable = int(np.sum(stable_mask))
    V_S = eigvecs[:, stable_mask]
    P_S = V_S @ np.linalg.inv(V_S.conj().T @ V_S) @ V_S.conj().T
    M_S = P_S @ M @ P_S
    # M is real with eigenvalues occurring in conjugate pairs, so M_S is
    # real up to floating-point round-off; discard the numerical imaginary
    # residue to keep downstream propagation real-valued.
    M_S = M_S.real
    return M_S, n_stable


def projected_tensorial_mkct_expectation_value(
    omega1, omega2, omega3, dt, T, A, sigma0,
):
    """Run the projected tensorial MKCT pipeline for a two-operator basis.

    Parameters
    ----------
    omega1, omega2, omega3 : array-like, shape (2, 2)
        The first, second, and third tensorial moments.
    dt : float
        Time step for the uniform grid t_n = n * dt.
    T : float
        Final time; must be an integer multiple of dt.
    A, sigma0 : array-like, shape (2,)
        Observable contraction vector and initial-state vector.

    Returns
    -------
    dict with keys: K1_0, K2_0, n_stable_modes, K1_final, C_final, Q.
    """
    validate_time_grid(dt, T)

    Omega1 = np.asarray(omega1, dtype=float)
    Omega2 = np.asarray(omega2, dtype=float)
    Omega3 = np.asarray(omega3, dtype=float)
    A_vec = np.asarray(A, dtype=float)
    sigma0_vec = np.asarray(sigma0, dtype=float)

    n_steps = int(round(T / dt))

    # --- Kernel-hierarchy initialization (2603.01458, Eq. 22) ---
    K1_0 = Omega2 - Omega1 @ Omega1
    K2_0 = Omega3 - Omega2 @ Omega1
    k0 = np.concatenate([_vec(K1_0), _vec(K2_0)])

    # --- Build and stabilize the MKCT generator ---
    M = _build_generator(Omega1, Omega2)
    M_S, n_stable_modes = _stabilize(M)

    # --- Propagate the stabilized kernel dynamics on the time grid ---
    step_propagator = expm(M_S * dt)
    K1_grid = [_unvec(k0[0:4])]
    k = k0.copy()
    for _ in range(n_steps):
        k = step_propagator @ k
        K1_grid.append(_unvec(k[0:4]))

    # --- Explicit Euler / left-Riemann integration of the matrix GQME ---
    C_grid = [np.eye(2)]
    for n in range(n_steps):
        conv = np.zeros((2, 2))
        for j in range(n + 1):
            conv += K1_grid[j] @ C_grid[n - j]
        conv *= dt
        dCdt = Omega1 @ C_grid[n] + conv
        C_grid.append(C_grid[n] + dt * dCdt)

    K1_final = K1_grid[-1]
    C_final = C_grid[-1]

    # --- Observable reconstruction ---
    expectation_final = A_vec @ C_final @ sigma0_vec
    Q = round(float(np.real(expectation_final)), 6)

    return {
        "K1_0": K1_0.tolist(),
        "K2_0": K2_0.tolist(),
        "n_stable_modes": n_stable_modes,
        "K1_final": K1_final.tolist(),
        "C_final": C_final.tolist(),
        "Q": Q,
    }
