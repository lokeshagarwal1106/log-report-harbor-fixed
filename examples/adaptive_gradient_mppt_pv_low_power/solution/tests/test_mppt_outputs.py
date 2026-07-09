#!/usr/bin/env python3
"""Self-tests for the low-power PV MPPT benchmark outputs.

Run with:
    SCI_RESULTS_DIR=/home/agent/results python tests/test_mppt_outputs.py
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import unittest
from pathlib import Path


RESULTS = Path(os.environ.get("SCI_RESULTS_DIR", Path(__file__).resolve().parents[1]))
DATA = Path(os.environ.get("SCI_DATA_DIR", RESULTS.parent / "data"))
ANSWER_KEYS = {
    "pmpp_stc_mw",
    "vmpp_stc_mv",
    "n_local_maxima_psc",
    "p_gmpp_psc_mw",
    "baseline_eta_step_pct",
    "adaptive_eta_step_pct",
    "baseline_eta_ramp_pct",
    "adaptive_eta_ramp_pct",
    "baseline_eta_psc_pct",
    "adaptive_eta_psc_pct",
    "adaptive_init_eta_psc_pct",
    "baseline_ttrack_step_ms",
    "adaptive_ttrack_step_ms",
    "fom_baseline_mean",
    "fom_adaptive_mean",
    "acceptance_criteria_met",
}


def read_rows(name: str) -> list[dict[str, str]]:
    with (RESULTS / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_api_module():
    path = RESULTS / "code" / "mppt_benchmark.py"
    spec = importlib.util.spec_from_file_location("mppt_benchmark_under_test", path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MpptOutputSelfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.answer = json.loads((RESULTS / "answer.json").read_text(encoding="utf-8"))
        cls.metrics = read_rows("metrics.csv")

    def test_answer_schema_and_acceptance_clauses(self) -> None:
        self.assertEqual(set(self.answer), ANSWER_KEYS)
        self.assertIs(self.answer["acceptance_criteria_met"], True)
        self.assertGreater(self.answer["fom_adaptive_mean"], self.answer["fom_baseline_mean"])
        self.assertGreaterEqual(
            self.answer["adaptive_init_eta_psc_pct"] - self.answer["baseline_eta_psc_pct"],
            15.0,
        )
        self.assertGreaterEqual(
            self.answer["adaptive_eta_step_pct"],
            self.answer["baseline_eta_step_pct"] - 0.5,
        )

    def test_metrics_cover_three_by_three_design(self) -> None:
        expected_algorithms = {"baseline", "adaptive", "adaptive_init"}
        expected_profiles = {"step", "en50530_ramp", "psc"}
        expected_pairs = {(a, p) for a in expected_algorithms for p in expected_profiles}
        observed = {(row["algorithm"], row["profile"]) for row in self.metrics}
        self.assertEqual(len(self.metrics), 9)
        self.assertEqual(observed, expected_pairs)
        for row in self.metrics:
            eta = float(row["eta_pct"])
            x_comp = float(row["x_comp"])
            fom = float(row["fom"])
            self.assertGreaterEqual(eta, 0.0)
            self.assertLessEqual(eta, 100.0)
            self.assertGreater(x_comp, 0.0)
            self.assertLessEqual(x_comp, 30.0)
            self.assertGreater(fom, 0.0)
            if row["algorithm"] == "baseline":
                self.assertGreaterEqual(x_comp, 4.0)
                self.assertLessEqual(x_comp, 6.0)
            else:
                self.assertGreaterEqual(x_comp, 7.0)
                self.assertLess(x_comp, 20.0)

        keyed = {(row["algorithm"], row["profile"]): row for row in self.metrics}
        base_fom = sum(float(keyed[("baseline", p)]["fom"]) for p in expected_profiles) / 3.0
        init_fom = sum(float(keyed[("adaptive_init", p)]["fom"]) for p in expected_profiles) / 3.0
        psc_gap = (
            float(keyed[("adaptive_init", "psc")]["eta_pct"])
            - float(keyed[("baseline", "psc")]["eta_pct"])
        )
        step_delta = (
            float(keyed[("adaptive", "step")]["eta_pct"])
            - float(keyed[("baseline", "step")]["eta_pct"])
        )
        self.assertGreater(init_fom, base_fom)
        self.assertGreaterEqual(psc_gap, 15.0)
        self.assertGreaterEqual(step_delta, -0.5)

    def test_curve_tables_have_expected_coverage(self) -> None:
        iv = read_rows("iv_curve_stc.csv")
        psc = read_rows("pv_curve_psc.csv")
        self.assertGreaterEqual(len(iv), 200)
        self.assertGreaterEqual(len(psc), 400)
        self.assertLessEqual(min(float(row["v_v"]) for row in iv), 0.05)
        self.assertGreaterEqual(max(float(row["v_v"]) for row in iv), 0.60)
        self.assertLessEqual(min(float(row["v_v"]) for row in psc), 0.05)
        self.assertGreaterEqual(max(float(row["v_v"]) for row in psc), 1.80)

    def test_public_api_deterministic_and_rejects_invalid_inputs(self) -> None:
        api = load_api_module()
        params = api.load_pv_params(DATA / "pv_module.json")
        current_a = api.cell_current(0.45, 1000.0, 25.0, params)
        self.assertGreater(current_a, 0.0)
        self.assertEqual(current_a, api.cell_current(0.45, 1000.0, 25.0, params))
        curve = api.psc_power_curve([900.0, 500.0, 250.0], 25.0, params, n_points=17)
        self.assertEqual(len(curve), 17)
        self.assertTrue(all({"v_v", "i_a", "p_w"} <= set(row) for row in curve))
        self.assertGreater(max(row["p_w"] for row in curve), 0.0)
        self.assertAlmostEqual(api.figure_of_merit(90.0, 10.0, 5.0, 0.0), 1800.0)
        with self.assertRaises(ValueError):
            api.cell_current(-0.1, 1000.0, 25.0, params)
        with self.assertRaises(ValueError):
            api.cell_current(0.1, -1.0, 25.0, params)
        with self.assertRaises(ValueError):
            api.psc_power_curve([1000.0, 400.0], 25.0, params)
        with self.assertRaises(ValueError):
            api.psc_power_curve([1000.0, 400.0, 200.0], 25.0, params, n_points=2)
        with self.assertRaises(ValueError):
            api.figure_of_merit(90.0, 0.0, 5.0, 0.0)


if __name__ == "__main__":
    unittest.main()
