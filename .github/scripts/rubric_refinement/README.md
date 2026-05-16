# rubric_refinement — iterative rubric calibration via judge + harbor eval

Pairs an LLM judge that edits `tests/rubric.json` with the Harbor eval harness
to converge each task's expected agent score into a calibration band
(default 35–55%). Triggered by the
[`rubric-refinement.yml`](../../workflows/rubric-refinement.yml) workflow.

## The loop

For each task whose `tests/rubric.json` changed in a PR:

```
for ITER in 1..MAX_ITER:
  1. edit rubric  (refine.py)        — gpt-5.5 reads rubric.json + instruction.md
                                       (+ previous agent output from ITER>=2)
                                       and writes an edited rubric.json back
  2. run eval     (harbor run …)     — Claude Sonnet 4.6 attempts the task,
                                       verifier produces a reward in [0, 1]
  3. if reward in [TARGET_MIN, TARGET_MAX]: stop
```

The loop **always terminates on an eval step** — no rubric is committed
without being tested by Harbor first.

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

# Iteration 1: edit-only based on rubric + instruction.
python3 .github/scripts/rubric_refinement/refine.py tasks/my_task \
  --iteration 1 --target-min 0.35 --target-max 0.55

# Iteration N>=2: pass the previous Harbor run's artifacts so the judge
# can see what the agent produced.
python3 .github/scripts/rubric_refinement/refine.py tasks/my_task \
  --iteration 2 --target-min 0.35 --target-max 0.55 \
  --prev-agent-output-dir jobs/<task>/<run>/results \
  --prev-eval-json /logs/verifier/reward_details.json
```

The script writes the edited `rubric.json` back in place. Use `--dry-run` to
print the proposed rubric to stdout without overwriting.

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

Each iteration = 1 OpenAI editor call (~10–60K input + 32K reasoning) + 1
Harbor run (Sonnet 4.6, up to 2 hr agent + verifier). Default `max_iterations=3`
gives ~3 Harbor runs per task. Concurrency is capped at `max-parallel: 1` in
the matrix to avoid running multiple long-running Harbor jobs in parallel.

## Interaction with other workflows

- `task-qc.yml` runs the dual-agent (GPT-5 + Sonnet) pass/fail check on the
  same PR. The auto-commit from rubric-refinement triggers another
  `task-qc.yml` run on the updated rubric — that's intentional; it re-asserts
  the pass/fail verdict on the new rubric.
- `instruction-qc.yml` is advisory and unaffected.
- `central-qc-review.yml` will also re-run on the auto-commit; the refined
  rubric goes through the broader central review.

## Failure modes

| Failure | Behavior |
|---|---|
| `refine.py` fails (LLM error / unparseable / schema-invalid) | Loop breaks; `stopped_reason=refine_failure_iter_N`; partial artifacts uploaded |
| Harbor exception or unparseable reward | Iteration's `reward=N/A`; loop continues unless max iter reached |
| All iterations land outside band | `stopped_reason=max_iter_reached`; whatever rubric is on disk after the last iteration's edit is committed (and was eval'd in the last iteration's harbor run) |
| Same-repo `git push` rejected | Step fails (visible in CI); comment + artifact still posted; rubric reverts on next checkout |
