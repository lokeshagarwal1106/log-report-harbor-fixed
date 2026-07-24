# Physics Simulation: acoustic liner modal-state selection

## Objective

Determine which candidate acoustic liner state best explains the mounted two-channel pressure responses from a temperature-varied cavity experiment. The result is intended for acoustics simulation scientists who need a reproducible modal-state choice before using the liner in a reduced-order resonator model.

This is a Tool Orchestration task. Correctness depends on transferring acoustic evidence through four load-bearing stages:

1. SciPy reads the pressure waveforms and performs physically meaningful filtering and spectral estimation.
2. librosa provides reassigned time-frequency evidence that helps locate stable modal peaks.
3. SciPy optimization or assignment routines match observed peaks to temperature-corrected candidate modes.
4. NetworkX or an equivalent graph method validates that matched modal identities remain connected across the three temperature states.

## Environment and Inputs

The container is offline. It provides Python 3.11, NumPy 1.26.4, SciPy 1.11.4, librosa 0.10.2.post1, NetworkX 3.2.1, pandas 2.2.2, and soundfile 0.12.1.

All inputs are under `/home/agent/data/`:

- `/home/agent/data/protocol.json`: numerical protocol, trial metadata, frequency band, peak-selection controls, scoring weights, and sensitivity scenarios.
- `/home/agent/data/candidate_modes.csv`: candidate liner modal catalogs. Frequencies are in hertz at the protocol reference temperature; temperature coefficients are in hertz per degree Celsius; quality factors and left/right pressure ratios are dimensionless.
- `/home/agent/data/cold_load.wav`, `/home/agent/data/nominal_load.wav`, and `/home/agent/data/warm_load.wav`: two-channel pressure responses.
- `/home/agent/data/source_url.txt`: provenance link for the acoustic signal-processing source project. It is not a numerical input.

The workflow must complete on one CPU with 2 GB RAM in 180 seconds.

## Scientific Contract

Use the mounted protocol to extract modal evidence from every trial. For each trial, identify modal peaks inside the protocol frequency band and estimate, for each retained peak, frequency, prominence, quality factor, and left/right pressure ratio. Candidate-mode predictions must be corrected from the reference temperature using the candidate table and the trial temperature.

For every candidate, solve a global one-to-one matching problem between observed trial peaks and that candidate's temperature-corrected modes. Combine frequency error in cents, log quality-factor error, log left/right-ratio error, and cross-temperature modal-connectivity evidence using the protocol scoring weights. Select the candidate with the smallest composite score, breaking ties by lexicographic candidate id.

Run every sensitivity scenario declared in the protocol. Each sensitivity scenario changes the peak prominence and spectral window length. The sensitivity audit must recompute the peak extraction, matching, scoring, and selected candidate for that scenario.

## Deliverables

Write exactly these artifacts below `/home/agent/results/`:

- `/home/agent/results/code/pipeline.py`: a rerunnable offline workflow. Running `python /home/agent/results/code/pipeline.py --data-dir /home/agent/data --output-dir DIR` must recreate every artifact listed below in `DIR`.
- `/home/agent/results/intermediate/spectral_peaks.csv`: columns `trial_id,temperature_c,channel,peak_rank,frequency_hz,prominence_db,quality_factor,left_right_ratio`.
- `/home/agent/results/intermediate/mode_assignments.csv`: columns `candidate_id,trial_id,observed_rank,mode_index,observed_frequency_hz,predicted_frequency_hz,frequency_error_cents,observed_q,predicted_q,q_log_error,ratio_error,edge_cost`.
- `/home/agent/results/intermediate/candidate_scores.csv`: columns `candidate_id,matched_edges,frequency_rmse_cents,q_rmse_log,ratio_rmse,connectivity_penalty,composite_score,score_margin,stable_under_sensitivity`.
- `/home/agent/results/intermediate/sensitivity_audit.csv`: columns `scenario_id,prominence_db,window_seconds,selected_candidate_id,selected_score,runner_up_candidate_id,score_margin`.
- `/home/agent/results/answer.json`: exactly five keys: string `selected_candidate_id`, integer `selected_mode_count`, numeric `selected_score_margin`, numeric `selected_mean_quality_factor`, and numeric `selected_stability_fraction`.
- `/home/agent/results/report.md`: a concise scientific report that identifies actual tool calls and parameters, explains each handoff, states the final decision, compares the selected candidate against the nearest alternative, interprets sensitivity stability, and states limitations.

CSV peak ranks and mode indices are zero-based. `candidate_scores.csv` must contain one row for every candidate id in `/home/agent/data/candidate_modes.csv`. `score_margin` is numeric for the selected candidate and empty for all other rows. `stable_under_sensitivity` must use lowercase `true` or `false`. Floating-point CSV fields must retain at least ten significant digits. JSON must be strict JSON.

The pipeline must be data-dependent. It must accept another otherwise schema-compatible input set in which any one of these changes is made: candidate frequencies and temperature coefficients are perturbed within the same acoustic band; trial temperatures are shifted while the same waveform files are retained; or waveform amplitudes are scaled independently by channel. It must recompute every affected intermediate artifact and final answer from those inputs.

Numeric acceptance uses `rtol=2e-5` and `atol=2e-7` for rounded `answer.json` values. Recomputed CSV quantities use `rtol=5e-4` and `atol=2e-4` for peak and damping evidence and `rtol=2e-6` and `atol=2e-8` for score-table quantities.

## Validation

Validate that every WAV file has the protocol sample rate and exactly two channels, every trial has enough retained peaks, candidate matches are one-to-one within each trial, score rows are consistent with the assignment rows, the selected answer agrees with `candidate_scores.csv`, and sensitivity rows are recomputed rather than copied from the nominal run. A failed or schema-invalid stage must stop the workflow rather than being passed downstream.
