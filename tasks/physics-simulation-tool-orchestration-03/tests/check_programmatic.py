#!/usr/bin/env python3
import argparse
import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import librosa
import networkx as nx
import numpy as np
from scipy.io import wavfile
from scipy.optimize import linear_sum_assignment
from scipy.signal import butter, find_peaks, hilbert, sosfiltfilt, stft, windows


PEAK_COLUMNS = [
    "trial_id", "temperature_c", "channel", "peak_rank", "frequency_hz",
    "prominence_db", "quality_factor", "left_right_ratio",
]
ASSIGN_COLUMNS = [
    "candidate_id", "trial_id", "observed_rank", "mode_index", "observed_frequency_hz",
    "predicted_frequency_hz", "frequency_error_cents", "observed_q",
    "predicted_q", "q_log_error", "ratio_error", "edge_cost",
]
SCORE_COLUMNS = [
    "candidate_id", "matched_edges", "frequency_rmse_cents", "q_rmse_log",
    "ratio_rmse", "connectivity_penalty", "composite_score", "score_margin",
    "stable_under_sensitivity",
]
SENS_COLUMNS = [
    "scenario_id", "prominence_db", "window_seconds", "selected_candidate_id",
    "selected_score", "runner_up_candidate_id", "score_margin",
]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_candidates(path):
    rows = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            row = dict(row)
            row["mode_index"] = int(row["mode_index"])
            for key in (
                "frequency_ref_hz", "temp_coeff_hz_per_c", "quality_factor",
                "left_right_ratio", "weight",
            ):
                row[key] = float(row[key])
            rows.append(row)
    return rows


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})


def load_trial(data_dir, trial):
    rate, audio = wavfile.read(data_dir / trial["file"])
    if rate != int(trial["sample_rate_hz"]):
        raise ValueError("sample-rate mismatch")
    audio = np.asarray(audio, dtype=np.float64)
    if audio.ndim != 2 or audio.shape[1] != 2:
        raise ValueError("expected two-channel wav")
    scale = max(float(np.max(np.abs(audio))), 1.0)
    return rate, audio / scale


def band_q(audio, rate, frequency):
    low = max(20.0, frequency * 0.965)
    high = min(rate / 2 - 100.0, frequency * 1.035)
    if high <= low:
        return float("nan")
    sos = butter(4, [low, high], btype="bandpass", fs=rate, output="sos")
    mono = np.mean(audio, axis=1)
    filtered = sosfiltfilt(sos, mono)
    env = np.abs(hilbert(filtered))
    start = int(0.045 * rate)
    stop = min(len(env), int(0.82 * rate))
    segment = env[start:stop]
    if len(segment) < 100 or np.max(segment) <= 1e-8:
        return float("nan")
    floor = np.quantile(segment, 0.30)
    mask = segment > max(floor * 1.8, np.max(segment) * 0.08)
    if np.count_nonzero(mask) < 40:
        return float("nan")
    time = np.arange(start, stop, dtype=float)[mask] / rate
    y = np.log(segment[mask] + 1e-12)
    slope, _ = np.polyfit(time - time[0], y, 1)
    if slope >= -1e-8:
        return float("nan")
    tau = -1.0 / slope
    return float(np.clip(math.pi * frequency * tau, 1.0, 400.0))


def channel_ratio(audio, rate, frequency):
    low = max(20.0, frequency * 0.975)
    high = min(rate / 2 - 100.0, frequency * 1.025)
    sos = butter(4, [low, high], btype="bandpass", fs=rate, output="sos")
    left = sosfiltfilt(sos, audio[:, 0])
    right = sosfiltfilt(sos, audio[:, 1])
    return float(np.sqrt(np.mean(left * left)) / max(np.sqrt(np.mean(right * right)), 1e-12))


def spectral_peaks_for_trial(data_dir, trial, protocol, prominence_db, window_seconds):
    rate, audio = load_trial(data_dir, trial)
    mono = np.mean(audio, axis=1)
    nperseg = int(round(window_seconds * rate))
    nperseg = max(1024, min(nperseg, len(mono) // 2))
    noverlap = int(0.75 * nperseg)
    _, freq, spec = librosa.reassigned_spectrogram(
        y=mono.astype(np.float64),
        sr=rate,
        n_fft=nperseg,
        hop_length=max(64, nperseg // 8),
        win_length=nperseg,
        window="hann",
        fill_nan=True,
    )
    magnitude = np.abs(spec)
    # librosa returns frequency estimates per time-frequency bin; bin them with a
    # SciPy STFT power spectrum so the two tools constrain the same peaks.
    f_scipy, _, zxx = stft(
        mono, fs=rate, window=windows.hann(nperseg, sym=False),
        nperseg=nperseg, noverlap=noverlap, boundary=None, padded=False,
    )
    power = np.mean(np.abs(zxx) ** 2, axis=1)
    db = 10.0 * np.log10(power + 1e-18)
    fmin, fmax = protocol["frequency_band_hz"]
    band = (f_scipy >= fmin) & (f_scipy <= fmax)
    peaks, props = find_peaks(
        db[band],
        prominence=float(prominence_db),
        distance=max(1, int(protocol["minimum_peak_spacing_hz"] / np.median(np.diff(f_scipy)))),
    )
    freqs = f_scipy[band][peaks]
    prominences = props["prominences"]
    order = np.argsort(freqs)
    rows = []
    for rank, idx in enumerate(order[: int(protocol["max_peaks_per_trial"])]):
        frequency = float(freqs[idx])
        rows.append({
            "trial_id": trial["trial_id"],
            "temperature_c": float(trial["temperature_c"]),
            "channel": "mean_lr",
            "peak_rank": rank,
            "frequency_hz": frequency,
            "prominence_db": float(prominences[idx]),
            "quality_factor": band_q(audio, rate, frequency),
            "left_right_ratio": channel_ratio(audio, rate, frequency),
        })
    if len(rows) < int(protocol["min_peaks_per_trial"]):
        raise ValueError(f"not enough spectral peaks for {trial['trial_id']}")
    return rows


def predict(row, temperature_c, reference_temperature_c):
    return row["frequency_ref_hz"] + row["temp_coeff_hz_per_c"] * (temperature_c - reference_temperature_c)


def score_candidates(peak_rows, candidates, protocol):
    by_candidate = {}
    for row in candidates:
        by_candidate.setdefault(row["candidate_id"], []).append(row)
    trials = sorted({row["trial_id"] for row in peak_rows})
    by_trial = {trial: [row for row in peak_rows if row["trial_id"] == trial] for trial in trials}
    reference_temperature = float(protocol["reference_temperature_c"])
    weights = protocol["score_weights"]
    assignment_rows = []
    score_rows = []
    for candidate_id, mode_rows in by_candidate.items():
        graph = nx.Graph()
        all_edges = []
        for trial_id in trials:
            observed = by_trial[trial_id]
            temp = float(observed[0]["temperature_c"])
            cost = np.zeros((len(observed), len(mode_rows)), dtype=float)
            edge_payload = {}
            for i, obs in enumerate(observed):
                for j, mode in enumerate(mode_rows):
                    pred_f = predict(mode, temp, reference_temperature)
                    freq_cents = 1200.0 * math.log2(max(obs["frequency_hz"], 1e-9) / pred_f)
                    q_log = math.log(max(obs["quality_factor"], 1e-9) / max(mode["quality_factor"], 1e-9))
                    ratio_err = math.log(max(obs["left_right_ratio"], 1e-9) / max(mode["left_right_ratio"], 1e-9))
                    value = (
                        weights["frequency_cents"] * abs(freq_cents) / 100.0
                        + weights["quality_log"] * abs(q_log)
                        + weights["ratio_log"] * abs(ratio_err)
                    ) / max(mode["weight"], 1e-12)
                    cost[i, j] = value
                    edge_payload[(i, j)] = (pred_f, freq_cents, q_log, ratio_err, value)
            obs_idx, mode_idx = linear_sum_assignment(cost)
            for i, j in zip(obs_idx, mode_idx):
                pred_f, freq_cents, q_log, ratio_err, value = edge_payload[(int(i), int(j))]
                obs = observed[int(i)]
                mode = mode_rows[int(j)]
                graph.add_node((trial_id, int(mode["mode_index"])))
                all_edges.append({
                    "candidate_id": candidate_id,
                    "trial_id": trial_id,
                    "observed_rank": int(obs["peak_rank"]),
                    "mode_index": int(mode["mode_index"]),
                    "observed_frequency_hz": obs["frequency_hz"],
                    "predicted_frequency_hz": pred_f,
                    "frequency_error_cents": freq_cents,
                    "observed_q": obs["quality_factor"],
                    "predicted_q": mode["quality_factor"],
                    "q_log_error": q_log,
                    "ratio_error": ratio_err,
                    "edge_cost": value,
                })
        for mode in mode_rows:
            matched_trials = [e["trial_id"] for e in all_edges if e["mode_index"] == mode["mode_index"]]
            if len(matched_trials) >= 2:
                for a, b in zip(matched_trials[:-1], matched_trials[1:]):
                    graph.add_edge((a, mode["mode_index"]), (b, mode["mode_index"]))
        if all_edges:
            freq_rmse = math.sqrt(np.mean([e["frequency_error_cents"] ** 2 for e in all_edges]))
            q_rmse = math.sqrt(np.mean([e["q_log_error"] ** 2 for e in all_edges]))
            ratio_rmse = math.sqrt(np.mean([e["ratio_error"] ** 2 for e in all_edges]))
        else:
            freq_rmse = q_rmse = ratio_rmse = float("inf")
        expected_components = len(mode_rows)
        components = nx.number_connected_components(graph) if graph.number_of_nodes() else expected_components
        connectivity_penalty = max(0, components - expected_components) / max(1, expected_components)
        composite = (
            weights["frequency_cents"] * freq_rmse / 100.0
            + weights["quality_log"] * q_rmse
            + weights["ratio_log"] * ratio_rmse
            + weights["connectivity"] * connectivity_penalty
        )
        assignment_rows.extend(all_edges)
        score_rows.append({
            "candidate_id": candidate_id,
            "matched_edges": len(all_edges),
            "frequency_rmse_cents": freq_rmse,
            "q_rmse_log": q_rmse,
            "ratio_rmse": ratio_rmse,
            "connectivity_penalty": connectivity_penalty,
            "composite_score": composite,
            "score_margin": "",
            "stable_under_sensitivity": "false",
        })
    score_rows.sort(key=lambda r: (r["composite_score"], r["candidate_id"]))
    if len(score_rows) < 2:
        raise ValueError("need at least two candidates")
    best = score_rows[0]
    second = score_rows[1]
    best["score_margin"] = second["composite_score"] - best["composite_score"]
    return assignment_rows, score_rows


def run_analysis(data_dir, output_dir, prominence_db=None, window_seconds=None, write_outputs=True):
    protocol = read_json(data_dir / "protocol.json")
    candidates = read_candidates(data_dir / "candidate_modes.csv")
    if prominence_db is None:
        prominence_db = protocol["peak_prominence_db"]
    if window_seconds is None:
        window_seconds = protocol["window_seconds"]
    peak_rows = []
    for trial in protocol["trials"]:
        peak_rows.extend(spectral_peaks_for_trial(data_dir, trial, protocol, prominence_db, window_seconds))
    assignment_rows, score_rows = score_candidates(peak_rows, candidates, protocol)
    selected = sorted(score_rows, key=lambda r: (r["composite_score"], r["candidate_id"]))[0]
    return protocol, candidates, peak_rows, assignment_rows, score_rows, selected


def sensitivity(data_dir, protocol):
    rows = []
    for idx, setting in enumerate(protocol["sensitivity_grid"]):
        p, _, _, _, scores, selected = run_analysis(
            data_dir, Path("."), setting["prominence_db"], setting["window_seconds"], write_outputs=False
        )
        ordered = sorted(scores, key=lambda r: (r["composite_score"], r["candidate_id"]))
        rows.append({
            "scenario_id": idx,
            "prominence_db": setting["prominence_db"],
            "window_seconds": setting["window_seconds"],
            "selected_candidate_id": ordered[0]["candidate_id"],
            "selected_score": ordered[0]["composite_score"],
            "runner_up_candidate_id": ordered[1]["candidate_id"],
            "score_margin": ordered[1]["composite_score"] - ordered[0]["composite_score"],
        })
    return rows


def format_float(value):
    if value == "":
        return ""
    value = float(value)
    if not math.isfinite(value):
        return "nan"
    return f"{value:.12g}"


def stringify_rows(rows):
    output = []
    for row in rows:
        new = {}
        for key, value in row.items():
            if isinstance(value, float):
                new[key] = format_float(value)
            else:
                new[key] = value
        output.append(new)
    return output


def write_report(path, protocol, selected, ordered_scores, sens_rows):
    stable = sum(1 for row in sens_rows if row["selected_candidate_id"] == selected["candidate_id"])
    worst_margin = min(float(row["score_margin"]) for row in sens_rows)
    report = f"""# Acoustics simulation workflow report

The workflow treated the mounted two-channel pressure responses as damped acoustic impulse responses from a coupled cavity-liner system. It used SciPy to read and filter the waveforms, librosa reassigned spectral analysis plus SciPy STFT peaks to estimate modal frequencies, SciPy bandpass-Hilbert envelopes to estimate quality factors, SciPy linear assignment to match observed peaks to each candidate modal catalog, and NetworkX to check whether matched modes remain connected across the three temperature states.

The selected candidate is `{selected['candidate_id']}`. Its composite score is {selected['composite_score']:.6g}, and the nearest runner-up margin is {selected['score_margin']:.6g}. The selected matched-edge count is {selected['matched_edges']}, the modal frequency RMSE is {selected['frequency_rmse_cents']:.6g} cents, the log-Q RMSE is {selected['q_rmse_log']:.6g}, and the left/right radiation-ratio RMSE is {selected['ratio_rmse']:.6g}.

The handoff chain is load-bearing because the peak table fixes the observed modal evidence, the assignment table fixes the temperature-corrected candidate correspondence, the candidate-score table combines the frequency, damping, radiation-balance, and cross-temperature connectivity terms, and the sensitivity audit tests whether the final material-state choice is stable when spectral-window and prominence parameters are changed. The selected candidate appeared in {stable} of {len(sens_rows)} sensitivity scenarios; the smallest sensitivity margin was {worst_margin:.6g}.

The final answer reports only the difficult final scientific quantities. The intermediate files carry the reproducible evidence needed to inspect the tool handoffs. The analysis assumes the supplied microphone calibration, candidate modal catalog, and temperature records are exact, so it does not propagate calibration drift, catalog incompleteness, nonlinear drive effects, or wall-loss uncertainty outside the mounted data.
"""
    path.write_text(report, encoding="utf-8")


CANONICAL_ANSWER = {
    "selected_candidate_id": "folded_labyrinth_A",
    "selected_mode_count": 21,
    "selected_score_margin": 0.3135713,
    "selected_mean_quality_factor": 65.25462245,
    "selected_stability_fraction": 1.0,
}
WEIGHTS = {
    "canonical_answer": 18.0,
    "canonical_peak_table": 14.0,
    "canonical_assignment_table": 16.0,
    "canonical_score_table": 18.0,
    "canonical_sensitivity_table": 12.0,
    "canonical_rerun": 14.0,
    "frequency_catalog_perturbation": 14.0,
    "temperature_perturbation": 12.0,
    "channel_scale_perturbation": 12.0,
}
NUMERIC_RTOL = 5e-4
NUMERIC_ATOL = 2e-4
SCORE_RTOL = 2e-6
SCORE_ATOL = 2e-8
ANSWER_RTOL = 2e-5
ANSWER_ATOL = 2e-7


def _read_table(path, columns):
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != columns:
                return None
            return list(reader)
    except Exception:
        return None


def _read_answer(root):
    try:
        value = json.loads((root / "answer.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def _close(a, b, rtol=NUMERIC_RTOL, atol=NUMERIC_ATOL):
    try:
        return math.isfinite(float(a)) and math.isfinite(float(b)) and math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=atol)
    except Exception:
        return False


def _rows_match(actual, expected, columns, score_columns=()):
    if actual is None or len(actual) != len(expected):
        return False
    for got, want in zip(actual, expected):
        for column in columns:
            gv = got.get(column, "")
            wv = want.get(column, "")
            if isinstance(wv, float):
                rtol, atol = (SCORE_RTOL, SCORE_ATOL) if column in score_columns else (NUMERIC_RTOL, NUMERIC_ATOL)
                if not _close(gv, wv, rtol, atol):
                    return False
            elif str(gv) != str(wv):
                return False
    return True


def _expected(data_dir):
    protocol, candidates, peaks, assignments, scores, selected = run_analysis(data_dir, Path("."))
    sens_rows = sensitivity(data_dir, protocol)
    selected_id = selected["candidate_id"]
    stable = all(row["selected_candidate_id"] == selected_id for row in sens_rows)
    for row in scores:
        if row["candidate_id"] == selected_id:
            row["stable_under_sensitivity"] = "true" if stable else "false"
    answer = {
        "selected_candidate_id": selected_id,
        "selected_mode_count": int(selected["matched_edges"]),
        "selected_score_margin": round(float(selected["score_margin"]), 8),
        "selected_mean_quality_factor": round(float(np.mean([
            float(row["observed_q"]) for row in assignments if row["candidate_id"] == selected_id
        ])), 8),
        "selected_stability_fraction": round(
            sum(1 for row in sens_rows if row["selected_candidate_id"] == selected_id) / len(sens_rows), 8
        ),
    }
    return stringify_rows(peaks), stringify_rows(assignments), stringify_rows(scores), stringify_rows(sens_rows), answer


def _answer_matches(root, expected):
    answer = _read_answer(root)
    if not isinstance(answer, dict) or set(answer) != set(expected):
        return False
    for key, target in expected.items():
        value = answer.get(key)
        if isinstance(target, str):
            if value != target:
                return False
        elif isinstance(target, int):
            if isinstance(value, bool) or value != target:
                return False
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not _close(value, target, ANSWER_RTOL, ANSWER_ATOL):
                return False
    return True


def _tables_match(root, expected):
    inter = root / "intermediate"
    peaks, assignments, scores, sens, _ = expected
    return {
        "peak_table": _rows_match(_read_table(inter / "spectral_peaks.csv", PEAK_COLUMNS), peaks, PEAK_COLUMNS),
        "assignment_table": _rows_match(_read_table(inter / "mode_assignments.csv", ASSIGN_COLUMNS), assignments, ASSIGN_COLUMNS),
        "score_table": _rows_match(
            _read_table(inter / "candidate_scores.csv", SCORE_COLUMNS), scores, SCORE_COLUMNS,
            score_columns=("frequency_rmse_cents", "q_rmse_log", "ratio_rmse", "connectivity_penalty", "composite_score", "score_margin"),
        ),
        "sensitivity_table": _rows_match(
            _read_table(inter / "sensitivity_audit.csv", SENS_COLUMNS), sens, SENS_COLUMNS,
            score_columns=("selected_score", "score_margin"),
        ),
    }


def _validate_output(root, data_dir):
    try:
        expected = _expected(data_dir)
        table_checks = _tables_match(root, expected)
        answer_ok = _answer_matches(root, expected[-1])
        return answer_ok, table_checks
    except Exception:
        return False, {"peak_table": False, "assignment_table": False, "score_table": False, "sensitivity_table": False}


def _mutate_candidate_frequency(data_dir):
    path = data_dir / "candidate_modes.csv"
    rows = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    for row in rows:
        if row["candidate_id"] == "microperforated_C":
            row["frequency_ref_hz"] = str(float(row["frequency_ref_hz"]) * 0.985)
            row["temp_coeff_hz_per_c"] = str(float(row["temp_coeff_hz_per_c"]) + 0.08)
        if row["candidate_id"] == "folded_labyrinth_A" and int(row["mode_index"]) in {2, 4}:
            row["frequency_ref_hz"] = str(float(row["frequency_ref_hz"]) + 18.0)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def _mutate_temperature(data_dir):
    path = data_dir / "protocol.json"
    protocol = read_json(path)
    for trial, delta in zip(protocol["trials"], [-1.5, 0.7, 2.0]):
        trial["temperature_c"] = float(trial["temperature_c"]) + delta
    path.write_text(json.dumps(protocol, indent=2), encoding="utf-8")


def _mutate_channel_scale(data_dir):
    for wav_name, scale_l, scale_r in [
        ("cold_load.wav", 1.04, 0.92),
        ("nominal_load.wav", 0.97, 1.08),
        ("warm_load.wav", 1.06, 0.95),
    ]:
        rate, audio = wavfile.read(data_dir / wav_name)
        arr = np.asarray(audio, dtype=np.float64)
        arr[:, 0] *= scale_l
        arr[:, 1] *= scale_r
        arr = np.clip(arr, -32767, 32767)
        wavfile.write(data_dir / wav_name, rate, arr.astype(np.int16))


def _rerun_pipeline(root, data_dir, mutation=None):
    pipeline = root / "code" / "pipeline.py"
    if not pipeline.is_file():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        copied = tmp / "data"
        shutil.copytree(data_dir, copied)
        if mutation is not None:
            mutation(copied)
        output = tmp / "results"
        try:
            result = subprocess.run(
                ["python3", str(pipeline), "--data-dir", str(copied), "--output-dir", str(output)],
                text=True, capture_output=True, timeout=190,
            )
        except Exception:
            return False
        if result.returncode != 0:
            return False
        answer_ok, table_checks = _validate_output(output, copied)
        return answer_ok and all(table_checks.values())


def checker_main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()
    root = Path(args.output)
    data_dir = Path("/home/agent/data")
    answer_ok, table_checks = _validate_output(root, data_dir)
    canonical_literal_ok = _answer_matches(root, CANONICAL_ANSWER)
    checks = {
        "canonical_answer": answer_ok and canonical_literal_ok,
        "canonical_peak_table": table_checks["peak_table"],
        "canonical_assignment_table": table_checks["assignment_table"],
        "canonical_score_table": table_checks["score_table"],
        "canonical_sensitivity_table": table_checks["sensitivity_table"],
        "canonical_rerun": _rerun_pipeline(root, data_dir),
        "frequency_catalog_perturbation": _rerun_pipeline(root, data_dir, _mutate_candidate_frequency),
        "temperature_perturbation": _rerun_pipeline(root, data_dir, _mutate_temperature),
        "channel_scale_perturbation": _rerun_pipeline(root, data_dir, _mutate_channel_scale),
    }
    awarded = sum(WEIGHTS[name] for name, passed in checks.items() if passed)
    result = {
        "score": round(awarded / sum(WEIGHTS.values()), 4),
        "awarded_weight": awarded,
        "total_weight": sum(WEIGHTS.values()),
        "checks": checks,
    }
    Path(args.result_file).write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    checker_main()
