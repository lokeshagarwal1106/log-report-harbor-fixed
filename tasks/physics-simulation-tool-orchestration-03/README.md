# Physics Simulation Tool Orchestration 03

## Source Record

- Source URL: https://github.com/librosa/librosa
- Source type: open-source project
- Source role: local acoustic signal-processing library used for time-frequency modal evidence.
- License: ISC license for librosa.
- Domain: Physics Simulation
- Subdomain: Acoustics
- Task type: Tool Orchestration

## Scientific Framing

The task asks an agent to choose the acoustic liner modal state that best explains two-channel pressure responses from a temperature-varied cavity experiment. This is scientific simulation work because the answer depends on modal frequency shifts, damping evidence, microphone pressure balance, cross-temperature modal identity, and sensitivity to spectral-analysis parameters.

## Tool Orchestration Rationale

The task cannot be solved by one isolated library call. The intended workflow uses:

1. SciPy waveform reading and filtering to convert WAV pressure responses into usable time-domain evidence.
2. librosa time-frequency analysis to support modal peak localization.
3. SciPy assignment and numerical calculations to match observed peaks to temperature-corrected candidate modes.
4. NetworkX graph connectivity to verify that modal identities persist across cold, nominal, and warm conditions.

Each tool output feeds the next stage. A wrong peak table changes assignments, wrong temperature correction changes candidate residuals, wrong one-to-one matching changes scores, and missing connectivity or sensitivity validation can choose a less stable liner state.

## Key Parameters

The prompt exposes the frequency band, peak prominence, spectral window length, score weights, and sensitivity scenarios through `protocol.json`. The candidate table exposes modal frequency, temperature coefficient, quality factor, left/right pressure ratio, and mode weight. The final selected state depends on all of these values.

## Load-Bearing Stages

- Peak extraction: skipping waveform analysis and reading only the candidate table cannot produce the observed peak frequencies, damping estimates, or pressure ratios.
- Temperature correction: matching candidates at reference temperature gives different frequency residuals from matching each trial at its recorded temperature.
- Assignment: nearest-neighbor matching can reuse modes and produce inconsistent rows; the task requires one-to-one modal correspondence.
- Connectivity: per-trial agreement alone does not prove the same modal identity is tracked across temperature states.
- Sensitivity audit: a copied nominal result cannot establish robustness to changed prominence and window settings.

## Validation Notes

The deterministic checker recomputes the acoustic evidence from `/home/agent/data`, compares all intermediate tables against the submitted artifacts, checks the compact final answer, and reruns the submitted pipeline on valid perturbed input sets. The perturbations cover candidate-catalog shifts, trial-temperature shifts, and channel-amplitude scaling.

The rubric judges workflow reasoning, tool choice, handoff interpretation, validation, and limitations. It does not re-award exact numeric values already owned by the deterministic checker.

## Common Failure Modes

- Treating the candidate catalog as the answer and never analyzing the WAV files.
- Ignoring temperature coefficients.
- Matching peaks independently rather than with one-to-one assignment.
- Reporting sensitivity rows copied from the nominal run.
- Writing a report that claims tool calls not supported by code or trajectory evidence.
- Hard-coding canonical outputs so perturbed input reruns fail.
