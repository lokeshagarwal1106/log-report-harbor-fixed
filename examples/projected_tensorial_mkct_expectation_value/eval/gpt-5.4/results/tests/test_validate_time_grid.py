from __future__ import annotations

import sys

import pytest

sys.path.insert(0, "/home/agent/results/code")

from pipeline import validate_time_grid


def test_validate_time_grid_rejects_noninteger_multiple() -> None:
    with pytest.raises(ValueError):
        validate_time_grid(0.3, 1.0)


def test_validate_time_grid_rejects_nonpositive_dt() -> None:
    with pytest.raises(ValueError):
        validate_time_grid(0.0, 1.0)
