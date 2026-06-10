# Task pipeline workflow chain

Task workflows run as a chain. Each stage triggers the next via `workflow_run`
on success, so a failure blocks everything downstream and shows a red check on
the PR.

```
  pull_request_target (touches tasks/**)
            │
            ▼
  ┌─────────────────────────────────────┐
  │  Auto QC                            │  auto-qc.yml  (qceval engine)
  │  ─────────────────────────────      │
  │  detect changed task, then per      │
  │  phase (parallel):                  │
  │    static  — files, leaks, env,     │
  │              per-task-type contract │
  │    llm     — instruction / source / │
  │              verifier / novelty     │
  │    docker  — build, bidirectional   │
  │              oracle, determinism    │
  │  report aggregates the phase JSON,  │
  │  comments the verdict, and gates    │
  │  the PR on blocking failures.       │
  └────────────┬────────────────────────┘
               │ workflow_run: success
               ▼
  ┌─────────────────────────────────────┐
  │  Eval Baseline                      │  eval-baseline.yml
  │  per (task × model): harbor run,    │
  │  commits eval/<model>/ back to PR.  │
  └────────────┬────────────────────────┘
               │ workflow_run: success
               ▼
  ┌─────────────────────────────────────┐
  │  Rubric Pipeline                    │  rubric-pipeline.yml
  │  generates tests/synth rubric       │
  │  artifacts from fresh trajectories. │
  └─────────────────────────────────────┘
```

Auto QC is the `qceval` engine vendored at `.github/scripts/qceval/`. It replaces
the previous per-concern QC workflows (paper screening, instruction QC, verifier
QC, validate-task-structure, golden self-test, determinism check, qc-aggregate),
which are now layers inside it. See `.github/scripts/qceval/projects/scicode/` for
the layer set and `scicode-qc-layer-reference.md` in the QC repo for per-layer
detail.

## Auto QC phases

Each phase is a check group in the engine; the `report` job consumes all three.

- **static** — no services: assets open, Unix line endings, instruction present,
  environment buildable, no answer leak, data mounted, solution sound, provenance,
  base image + judge dependency, and the per-task-type contract (one layer per type).
- **llm** — gpt-5.4 judges: instruction quality, source suitability, verifier respects
  the task type, reference-trajectory match, and instruction targets the paper's novelty.
- **docker** — build reproducibly, bidirectional oracle (golden 1.0 / no-op 0.0),
  deterministic reruns.

Blocking failures (`REJECT`/`ERROR`) fail the check; `NEEDS_REVIEW` is advisory.

## Trigger paths

`pull_request_target` fires Auto QC when a `tasks/<label>/` file changes, excluding
`tasks/_template/**` and `tasks/**/eval/**` (bot output).

## Manual dispatch

```sh
gh workflow run "Auto QC"        -f task_path=tasks/my_task
gh workflow run "Eval Baseline"  -f task_path=tasks/my_task
gh workflow run "Rubric Pipeline" -f task_path=tasks/my_task
```

Downstream stages do not auto-fire from a manual dispatch (`workflow_run` only
chains from real `pull_request_target` events).

## Required secrets (org-level on `mercor-code-envs`)

- `AWS_ROLE_ARN` — assume-role for Secrets Manager.
- `code-envs-llm-api-keys` in Secrets Manager with `CODE_ENVS_OPENAI_API_KEY`
  (and `CODE_ENVS_ANTHROPIC_API_KEY`).

## Other workflows

- `bootstrap-task.yml` — scaffolds a new task from `_template`.
- `sync-forks.yml` — keeps writer forks aligned with template main.
- `rubric-synth*.yml.disabled`, `rubric-refinement.yml.disabled` — earlier rubric
  generation experiments, disabled.
