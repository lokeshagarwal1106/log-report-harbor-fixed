"""Reference self-tests: validate_time_grid raises on the documented invariants."""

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
