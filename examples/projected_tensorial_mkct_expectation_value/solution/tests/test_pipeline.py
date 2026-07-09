"""Reference self-test: pipeline reproduces the documented golden values."""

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
