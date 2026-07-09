from __future__ import annotations

import sys

import numpy as np

sys.path.insert(0, "/home/agent/results/code")

from pipeline import projected_tensorial_mkct_expectation_value


def test_reference_case_is_deterministic_and_matches_expected_output() -> None:
    omega1 = [[-0.5, 0.0], [0.0, 0.1]]
    omega2 = [[-0.1, -0.3], [0.3, 0.4]]
    omega3 = [[0.07, -0.02], [-0.16, 0.07]]
    dt = 0.005
    T = 2.0
    A = [0.6, 0.8]
    sigma0 = [1.0, 0.0]

    expected = {
        "K1_0": [[-0.35, -0.3], [0.3, 0.39]],
        "K2_0": [[0.02, 0.01], [-0.01, 0.03]],
        "n_stable_modes": 4,
        "K1_final": [
            [-0.12032658156867292, 0.0035593587114843093],
            [0.1541606078016052, 0.073642696180082],
        ],
        "C_final": [
            [0.17427802049794255, -0.3961779349960915],
            [0.3101386112253592, 2.0378113756578435],
        ],
        "Q": 0.352678,
    }

    first = projected_tensorial_mkct_expectation_value(omega1, omega2, omega3, dt, T, A, sigma0)
    second = projected_tensorial_mkct_expectation_value(omega1, omega2, omega3, dt, T, A, sigma0)

    assert first == second
    assert first["n_stable_modes"] == expected["n_stable_modes"]
    assert first["Q"] == expected["Q"]
    assert np.allclose(first["K1_0"], expected["K1_0"], rtol=0.0, atol=1e-12)
    assert np.allclose(first["K2_0"], expected["K2_0"], rtol=0.0, atol=1e-12)
    assert np.allclose(first["K1_final"], expected["K1_final"], rtol=0.0, atol=1e-12)
    assert np.allclose(first["C_final"], expected["C_final"], rtol=0.0, atol=1e-12)
