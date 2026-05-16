# SciCode Rubric Synth Generator

This tool generates `tests/rubric.json` for a SciCode task directory.

The normal command is:

```powershell
python generate_rubrics.py "I:\MERCOR\PROJECT SCI\scicode-template-feat-eval-baseline\tasks\qt_sequence_correlation_matching"
```

The output is written to:

```text
<task_dir>/tests/rubric.json
```

Existing `tests/rubric.json` is backed up as
`tests/rubric.json.bak-<timestamp>` before the first overwrite unless
`--no-backup` is passed.

## What It Generates

The full default pipeline produces 20 final rubric items:

- 10 standard rubrics, IDs `1` through `10`.
- 10 adversarial rubrics, IDs `11` through `20`.

Both groups contain exactly 2 items in each SciCode category:

- `Scientific Correctness`
- `Source Grounding`
- `Execution & Validation`
- `Communication`
- `Completeness`

Each item is a valid SciCode JSON rubric object with:

```json
{
  "id": 1,
  "category": "Scientific Correctness",
  "weight": 5,
  "criterion": "A self-contained binary criterion.",
  "description": "Concrete verification guidance for the judge."
}
```

Optional fields:

- `source`: for source-grounded criteria.
- `process_evaluation`: boolean, for criteria that require trajectory evidence.

## Required Task Layout

Standard generation requires:

```text
instruction.md
golden_solution.md
data/
tests/check_programmatic.py
tests/check_structural.py
```

Full standard + adversarial generation also requires:

```text
eval/gpt-5/run/trajectory.json
eval/gpt-5/results/
```

The eval model folder defaults to `gpt-5`, and falls back to `gpt-5.5` when
`eval/gpt-5` does not contain the required trajectory and results. Override it
with:

```powershell
python generate_rubrics.py "<task_dir>" --eval-model gpt-5.1
```

## Visibility Boundaries

The script copies allowed files into temporary read-only Codex contexts.

Standard phase can see:

```text
instruction.md
golden_solution.md
data/
tests/ excluding tests/rubric.json
solution/ when present
task.toml when present
browsing_sources.md when present
source_dataset.md when present
environment/Dockerfile when present
```

Standard phase cannot see:

```text
eval/
```

Adversarial phase can see:

```text
instruction.md
data/
tests/ excluding tests/rubric.json
existing_standard_rubric.json
eval/<model>/run/trajectory.json
eval/<model>/results/
task.toml when present
browsing_sources.md when present
source_dataset.md when present
environment/Dockerfile when present
```

Adversarial phase cannot see:

```text
golden_solution.md
solution/
other eval/ contents
```

## Generation Flow

Default full run:

1. Generate 10 standard rubrics from task files and the golden solution.
2. Review the 10 standard rubrics up to 5 times.
3. Stop reviewing early if the model returns exactly:

```text
No Improvements are needed
```

4. Write the reviewed 10-item set to `tests/rubric.json`.
5. Generate 10 adversarial rubrics from the GPT-5 trajectory and results.
6. Append them to the standard 10.
7. Review the full 20-item set up to 5 times.
8. Write the final 20-item set to `tests/rubric.json`.

Run artifacts are saved under:

```text
sci-rubric-synth-gen/runs/<task-name>-<timestamp>/
```

Artifacts include prompts, raw model outputs, validated JSON snapshots, context
manifests, invalid outputs, and `final-rubric.json`.

## Modes

Generate only the standard 10-item set:

```powershell
python generate_rubrics.py "<task_dir>" --standard-only
```

Generate only the adversarial additions using the existing first 10 items in
`tests/rubric.json`:

```powershell
python generate_rubrics.py "<task_dir>" --adversarial-only
```

Skip review loops:

```powershell
python generate_rubrics.py "<task_dir>" --max-review-loops 0
```

Choose Codex runtime options:

```powershell
python generate_rubrics.py "<task_dir>" --model gpt-5.5 --reasoning-effort xhigh --service-tier fast
```

## Authentication

The script uses the local Codex CLI.

If Codex is already logged in, the script uses that login.

If not logged in, it reads an API key from `.env` in this directory. Supported
formats:

```text
openai-key:sk-...
```

or:

```text
OPENAI_API_KEY=sk-...
```

When using `.env`, the script creates a temporary Codex login and deletes it
after the run.

To force `.env` API-key authentication and fail instead of using an existing
Codex login, pass `--key`:

```powershell
python generate_rubrics.py "<task_dir>" --key
python eval_rubrics.py "<task_dir>" --key
```

## Run All Tasks

Use `run-all.py` to process every direct task folder under
`I:\MERCOR\PROJECT SCI\Scicode Tasks` that does not already have
`rubric_eval.json`:

```powershell
python run-all.py
```

The runner launches multiple tasks asynchronously. Each task runs
`generate_rubrics.py <task_dir> --key` and, if generation succeeds,
immediately runs `eval_rubrics.py <task_dir> --key`.

Useful options:

```powershell
python run-all.py --concurrency 100
python run-all.py --dry-run
python run-all.py --pattern "T806*"
python run-all.py --eval-model gpt-5.5
```

By default, `run-all.py` auto-detects a valid `eval/<model>/run/trajectory.json`
and `eval/<model>/results/` folder for each task, preferring `gpt-5.5` when
present.

It creates `run_all_log.txt` at startup, appends every generation/evaluation
completion immediately, and writes full stdout/stderr for failures.

## Validation

Every model output is validated before it is written:

- Raw JSON only, no markdown fences.
- Top-level `rubrics` array.
- Exact item count for the phase.
- Sequential IDs.
- Valid SciCode categories only.
- Exact category balance.
- Integer weights from 1 to 5.
- Required non-empty `criterion` and `description`.
- No duplicate normalized criteria.
- Adversarial items must not duplicate standard criteria.

Invalid model outputs are preserved in the run artifact directory and the
command exits with a non-zero status.
