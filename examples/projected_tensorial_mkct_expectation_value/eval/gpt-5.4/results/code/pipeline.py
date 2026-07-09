from __future__ import annotations

from typing import Any, Dict

import numpy as np

try:
    from scipy.linalg import expm as _scipy_expm
except Exception:  # pragma: no cover - exercised only when SciPy is unavailable
    _scipy_expm = None


_FLOAT_TOL = 1e-12


def validate_time_grid(dt: float, T: float) -> None:
    """Validate the uniform time grid used by the explicit GQME integrator."""
    if dt <= 0:
        raise ValueError("dt must be positive")
    if T < 0:
        raise ValueError("T must be non-negative")

    n_steps = round(T / dt)
    if abs(n_steps * dt - T) > _FLOAT_TOL:
        raise ValueError("T must be an integer multiple of dt")


def _as_matrix(value: Any, name: str) -> np.ndarray:
    array = np.asarray(value, dtype=float)
    if array.shape != (2, 2):
        raise ValueError(f"{name} must have shape (2, 2)")
    return array


def _as_vector(value: Any, name: str) -> np.ndarray:
    array = np.asarray(value, dtype=float)
    if array.shape != (2,):
        raise ValueError(f"{name} must have shape (2,)")
    return array


def _vec_f(matrix: np.ndarray) -> np.ndarray:
    return np.asarray(matrix, dtype=float).reshape(-1, order="F")


def _unvec_f(vector: np.ndarray) -> np.ndarray:
    return np.asarray(vector, dtype=float).reshape((2, 2), order="F")


def _real_if_close(array: np.ndarray) -> np.ndarray:
    return np.asarray(np.real_if_close(array, tol=1000), dtype=float)


def _fallback_expm(matrix: np.ndarray) -> np.ndarray:
    eigenvalues, eigenvectors = np.linalg.eig(matrix)
    inverse = np.linalg.pinv(eigenvectors)
    exponential = eigenvectors @ np.diag(np.exp(eigenvalues)) @ inverse
    return _real_if_close(exponential)


def _matrix_exponential(matrix: np.ndarray) -> np.ndarray:
    if _scipy_expm is not None:
        return _real_if_close(_scipy_expm(matrix))
    return _fallback_expm(matrix)


def _build_generator(omega1: np.ndarray, omega2: np.ndarray) -> np.ndarray:
    identity = np.eye(2, dtype=float)
    block11 = -np.kron(omega1.T, identity)
    block12 = np.eye(4, dtype=float)
    block21 = -np.kron(omega2.T, identity)
    block22 = np.zeros((4, 4), dtype=float)
    return np.block([[block11, block12], [block21, block22]])


def _stable_projector(generator: np.ndarray) -> tuple[np.ndarray, int]:
    eigenvalues, eigenvectors = np.linalg.eig(generator)
    tol = _FLOAT_TOL * max(1.0, np.linalg.norm(generator, ord=2))
    retained = (eigenvalues.real < -tol) | (np.abs(eigenvalues.real) <= tol)
    n_retained = int(np.count_nonzero(retained))

    if n_retained == 0:
        return np.zeros_like(generator), 0

    stable_vectors = eigenvectors[:, retained]
    gram = stable_vectors.conj().T @ stable_vectors
    projector = stable_vectors @ np.linalg.inv(gram) @ stable_vectors.conj().T
    return _real_if_close(projector), n_retained


def _propagate_kernel(
    omega1: np.ndarray,
    omega2: np.ndarray,
    omega3: np.ndarray,
    dt: float,
    n_steps: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    generator = _build_generator(omega1, omega2)
    projector, n_stable_modes = _stable_projector(generator)
    stabilized_generator = _real_if_close(projector @ generator @ projector)

    k1_0 = omega2 - omega1 @ omega1
    k2_0 = omega3 - omega2 @ omega1
    initial_state = np.concatenate((_vec_f(k1_0), _vec_f(k2_0)))
    propagated_state = _real_if_close(projector @ initial_state)

    step_propagator = _matrix_exponential(stabilized_generator * dt)

    stacked_states = np.zeros((n_steps + 1, initial_state.size), dtype=float)
    stacked_states[0] = propagated_state
    for step in range(n_steps):
        stacked_states[step + 1] = step_propagator @ stacked_states[step]

    kernels = np.zeros((n_steps + 1, 2, 2), dtype=float)
    for step in range(n_steps + 1):
        kernels[step] = _unvec_f(stacked_states[step, :4])

    return k1_0, k2_0, kernels, n_stable_modes


def _propagate_correlation(
    omega1: np.ndarray,
    kernels: np.ndarray,
    dt: float,
) -> np.ndarray:
    n_steps = kernels.shape[0] - 1
    correlations = np.zeros((n_steps + 1, 2, 2), dtype=float)
    correlations[0] = np.eye(2, dtype=float)

    for n in range(n_steps):
        memory = np.zeros((2, 2), dtype=float)
        for m in range(n + 1):
            memory += kernels[m] @ correlations[n - m]
        memory *= dt

        derivative = omega1 @ correlations[n] + memory
        correlations[n + 1] = correlations[n] + dt * derivative

    return correlations


def projected_tensorial_mkct_expectation_value(
    omega1: Any,
    omega2: Any,
    omega3: Any,
    dt: float,
    T: float,
    A: Any,
    sigma0: Any,
) -> Dict[str, Any]:
    """
    Run the projected second-order tensorial MKCT pipeline for a two-operator basis.
    """
    validate_time_grid(dt, T)

    omega1_array = _as_matrix(omega1, "omega1")
    omega2_array = _as_matrix(omega2, "omega2")
    omega3_array = _as_matrix(omega3, "omega3")
    a_vector = _as_vector(A, "A")
    sigma0_vector = _as_vector(sigma0, "sigma0")

    n_steps = round(T / dt)
    k1_0, k2_0, kernels, n_stable_modes = _propagate_kernel(
        omega1=omega1_array,
        omega2=omega2_array,
        omega3=omega3_array,
        dt=dt,
        n_steps=n_steps,
    )
    correlations = _propagate_correlation(omega1=omega1_array, kernels=kernels, dt=dt)

    c_final = correlations[-1]
    q_value = float(np.real(a_vector @ c_final @ sigma0_vector))

    result = {
        "K1_0": _real_if_close(k1_0).tolist(),
        "K2_0": _real_if_close(k2_0).tolist(),
        "n_stable_modes": int(n_stable_modes),
        "K1_final": _real_if_close(kernels[-1]).tolist(),
        "C_final": _real_if_close(c_final).tolist(),
        "Q": round(q_value, 6),
    }

    for key, value in result.items():
        if key == "n_stable_modes":
            continue
        array = np.asarray(value, dtype=float)
        if not np.all(np.isfinite(array)):
            raise ValueError(f"{key} contains non-finite values")

    return result
