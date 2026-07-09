"""Projected tensorial MKCT pipeline (reference implementation)."""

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
