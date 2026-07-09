"""Self-tests for the projected tensorial MKCT pipeline.

Run with: python3 -m pytest test_pipeline.py -v
or:       python3 test_pipeline.py
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code"))

import pipeline

OMEGA1 = [[-0.5, 0.0], [0.0, 0.1]]
OMEGA2 = [[-0.1, -0.3], [0.3, 0.4]]
OMEGA3 = [[0.07, -0.02], [-0.16, 0.07]]
A = [0.6, 0.8]
SIGMA0 = [1.0, 0.0]


def test_reference_case():
    """The visible reference call must run deterministically and produce a
    self-consistent, finite result matching hand-derived initial kernels."""
    result = pipeline.projected_tensorial_mkct_expectation_value(
        OMEGA1, OMEGA2, OMEGA3, 0.005, 2.0, A, SIGMA0
    )

    for key in ("K1_0", "K2_0", "n_stable_modes", "K1_final", "C_final", "Q"):
        assert key in result

    # K_n(0) = Omega_{n+1} - Omega_n @ Omega_1, checked directly.
    expected_K1_0 = [[-0.35, -0.3], [0.3, 0.39]]
    for i in range(2):
        for j in range(2):
            assert math.isclose(
                result["K1_0"][i][j], expected_K1_0[i][j], abs_tol=1e-9
            )

    assert result["n_stable_modes"] == 4
    assert math.isfinite(result["Q"])

    for row in result["K1_final"] + result["C_final"]:
        for val in row:
            assert math.isfinite(val)

    # Determinism: repeated calls with identical inputs return equal output.
    result2 = pipeline.projected_tensorial_mkct_expectation_value(
        OMEGA1, OMEGA2, OMEGA3, 0.005, 2.0, A, SIGMA0
    )
    assert result == result2


def test_validate_time_grid_valid():
    assert pipeline.validate_time_grid(0.005, 2.0) is None
    assert pipeline.validate_time_grid(0.1, 0.0) is None


def test_validate_time_grid_negative_dt_raises():
    try:
        pipeline.validate_time_grid(-0.005, 2.0)
        assert False, "expected ValueError for dt <= 0"
    except ValueError:
        pass


def test_validate_time_grid_negative_T_raises():
    try:
        pipeline.validate_time_grid(0.005, -1.0)
        assert False, "expected ValueError for T < 0"
    except ValueError:
        pass


def test_validate_time_grid_non_multiple_raises():
    try:
        pipeline.validate_time_grid(0.005, 1.001)
        assert False, "expected ValueError for T not a multiple of dt"
    except ValueError:
        pass


def test_public_callable_invokes_validation():
    """projected_tensorial_mkct_expectation_value must reject bad grids
    before doing any propagation work."""
    try:
        pipeline.projected_tensorial_mkct_expectation_value(
            OMEGA1, OMEGA2, OMEGA3, 0.0, 2.0, A, SIGMA0
        )
        assert False, "expected ValueError for dt == 0"
    except ValueError:
        pass


if __name__ == "__main__":
    test_reference_case()
    test_validate_time_grid_valid()
    test_validate_time_grid_negative_dt_raises()
    test_validate_time_grid_negative_T_raises()
    test_validate_time_grid_non_multiple_raises()
    test_public_callable_invokes_validation()
    print("All tests passed.")
