from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path("/home/agent/results")
sys.path.insert(0, str(ROOT / "code"))

import mppt_benchmark as bench


def assert_raises(exc_type, func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except exc_type:
        return
    raise AssertionError(f"expected {exc_type.__name__}")


def main() -> None:
    params = bench.load_pv_params("/home/agent/data/pv_module.json")
    i_stc = bench.cell_current(0.60, 1000.0, 25.0, params)
    assert 0.05 < i_stc < 0.20

    psc = bench.psc_power_curve((1000.0, 400.0, 150.0), 25.0, params, n_points=401)
    p = pd.Series([row["p_w"] for row in psc])
    local_maxima = sum((p.iloc[1:-1].values > p.iloc[:-2].values) & (p.iloc[1:-1].values >= p.iloc[2:].values))
    assert local_maxima >= 2

    fom = bench.figure_of_merit(99.0, 10.0, 79.0, 0.0)
    assert fom > 100.0

    assert_raises(ValueError, bench.cell_current, -0.1, 1000.0, 25.0, params)
    assert_raises(ValueError, bench.psc_power_curve, (1000.0, 400.0), 25.0, params)
    assert_raises(ValueError, bench.figure_of_merit, 101.0, 10.0, 79.0, 0.0)

    tmp_bad = ROOT / "tests" / "bad_params.json"
    tmp_bad.write_text(json.dumps({"iph_stc_a": 0.1}))
    assert_raises(KeyError, bench.load_pv_params, tmp_bad)
    tmp_bad.unlink()

    metrics = pd.read_csv(ROOT / "metrics.csv")
    assert metrics.shape[0] == 9
    assert set(metrics["algorithm"]) == {"baseline", "adaptive", "adaptive_init"}
    assert set(metrics["profile"]) == {"step", "en50530_ramp", "psc"}

    answer = json.loads((ROOT / "answer.json").read_text())
    recomputed_acceptance = (
        answer["fom_adaptive_mean"] > answer["fom_baseline_mean"]
        and answer["adaptive_init_eta_psc_pct"] >= answer["baseline_eta_psc_pct"] + 15.0
        and answer["adaptive_eta_step_pct"] >= answer["baseline_eta_step_pct"] - 0.5
    )
    assert answer["acceptance_criteria_met"] == recomputed_acceptance


if __name__ == "__main__":
    main()
