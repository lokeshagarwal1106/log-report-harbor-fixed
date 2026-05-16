# rubric_refinement — iterative rubric calibration via judge + harbor eval

Pairs an LLM judge that edits `tests/rubric.json` with the Harbor eval harness
to converge each task's expected agent score into a calibration band
(default 35–55%). Triggered by the
[`rubric-refinement.yml`](../../workflows/rubric-refinement.yml) workflow.

## The loop

For each task whose `tests/rubric.json` changed in a PR:

```
1. baseline eval (harbor run …)  — score the rubric as-authored. Always runs
                                   first so no edit is unverified.
   if reward in [TARGET_MIN, TARGET_MAX]: stop (rubric untouched)

2. for ITER in 1..MAX_ITER:
     a. edit rubric (refine.py)   — gpt-5.5 reads rubric.json, instruction.md,
                                    and the previous eval's agent output
                                    (report.md, code, figures, reward_details)
                                    and writes an edited rubric back in place
     b. eval again (harbor run …) — Claude Sonnet 4.6 re-attempts the task
     c. if reward in band: stop
```

The loop **always begins and ends on an eval step** — the baseline eval
catches rubrics that don't need editing, and every edit is verified by a
subsequent eval before the loop can exit. Total Harbor runs per task: up to
`MAX_ITER + 1` (1 baseline + up to `MAX_ITER` refinement evals).

## Trigger

- **`pull_request_target`** on changes to `tasks/**/tests/rubric.json` (skipping
  `tasks/_template/`). Each changed task gets its own matrix entry.
- **`workflow_dispatch`** with `task_path`, optional `target_min`,
  `target_max`, `max_iterations`.

The workflow skips itself when the PR head commit is `github-actions[bot]`
with a `chore(rubric-refinement)` message — necessary to prevent the
auto-commit from re-triggering the workflow forever.

## Auto-commit vs comment-only

- **Same-repo PR** (`head.repo.full_name == base repo`): bot commits the
  refined rubric.json to the PR head ref and pushes via the base repo's
  `GITHUB_TOKEN`.
- **Fork PR**: the base-repo token can't push to forks. The refined rubric
  is uploaded as a workflow artifact (`rubric-refinement-<task>` →
  `rubric_final.json`) and the PR comment includes the diff and a note
  pointing at the artifact.

## Files

```
rubric_refinement/
├── refine.py            — single edit pass; reads rubric+instruction+optional
│                          previous agent output, calls gpt-5.5, writes back
├── system_prompt.md     — editor system prompt (rubric schema, target band,
│                          calibration heuristics, anti-leakage rules)
├── requirements.txt     — openai>=1.0
└── README.md            — this file
```

## Local use

```bash
# Set OPENAI_API_KEY in .env or the shell.
pip install -r .github/scripts/rubric_refinement/requirements.txt

# The pipeline always evaluates first, so refine.py is normally called with
# the most recent Harbor run's artifacts. For local testing without a real
# Harbor run, you can omit them — the script will still produce an edit,
# just without grounding from a previous agent attempt.
python3 .github/scripts/rubric_refinement/refine.py tasks/my_task \
  --iteration 1 --target-min 0.35 --target-max 0.55 \
  --prev-agent-output-dir jobs/<task>/<run>/results \
  --prev-eval-json /logs/verifier/reward_details.json

# Dry-run prints the proposed rubric to stdout without overwriting.
python3 .github/scripts/rubric_refinement/refine.py tasks/my_task \
  --iteration 1 --target-min 0.35 --target-max 0.55 --dry-run
```

The script writes the edited `rubric.json` back in place unless `--dry-run`
is given. `refine.py` itself does not call Harbor — the workflow's bash loop
handles the eval steps.

## Knobs (env vars)

| Var | Default | Effect |
|---|---|---|
| `RR_MODEL` | `gpt-5.5` | OpenAI model slug for the editor call |
| `RR_EFFORT` | `high` | `reasoning_effort` (`low` / `medium` / `high`) |
| `OPENAI_API_KEY` | — | required; read from env or `.env` at cwd / repo root |

## Workflow inputs (workflow_dispatch)

| Input | Default | Effect |
|---|---|---|
| `task_path` | — | required; e.g. `tasks/my_task` |
| `target_min` | `0.35` | lower bound of the calibration band |
| `target_max` | `0.55` | upper bound of the calibration band |
| `max_iterations` | `3` | hard cap on (edit + eval) cycles |

## Cost notes

One baseline Harbor run + up to `max_iterations` refinement cycles, where
each cycle is 1 OpenAI editor call (~10–60K input + 32K reasoning) + 1 Harbor
run (Sonnet 4.6, up to 2 hr agent + verifier). With the default
`max_iterations=3`, that's up to **4 Harbor runs and 3 OpenAI editor calls**
per task. If the baseline is already in band, only the 1 baseline Harbor run
happens and no OpenAI calls are made. Concurrency is capped at
`max-parallel: 1` in the matrix to avoid running multiple long-running Harbor
jobs in parallel.

## Interaction with other workflows

- `task-qc.yml` runs the dual-agent (GPT-5 + Sonnet) pass/fail check on the
  same PR. The auto-commit from rubric-refinement triggers another
  `task-qc.yml` run on the updated rubric — that's intentional; it re-asserts
  the pass/fail verdict on the new rubric.
- `instruction-qc.yml` is advisory and unaffected.
- `central-qc-review.yml` will also re-run on the auto-commit; the refined
  rubric goes through the broader central review.

## Stop reasons

| `stopped_reason` | Meaning |
|---|---|
| `baseline_in_band` | The rubric as-authored already scored in the target band on the baseline eval. No edits were performed; nothing to commit. |
| `converged` | Some refinement iteration's eval landed in band. The rubric on disk at exit is the one that produced that score. |
| `max_iter_reached` | All `max_iterations` refinement cycles ran without converging. The rubric on disk is whatever the final iteration's edit produced, and was eval'd in the final iteration's Harbor run. |
| `refine_failure_iter_N` | `refine.py` failed on iteration N (LLM error, unparseable response, schema-invalid). Loop aborted; the rubric on disk is from the most recent successful edit. |

## Failure modes

| Failure | Behavior |
|---|---|
| `refine.py` fails | Loop breaks; `stopped_reason=refine_failure_iter_N`; partial artifacts uploaded |
| Harbor exception or unparseable reward | That eval's `reward=N/A`; loop continues unless max iter reached |
| Same-repo `git push` rejected | Step fails (visible in CI); comment + artifact still posted; rubric reverts on next checkout |
