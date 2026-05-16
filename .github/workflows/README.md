# Task pipeline workflow chain

The task-quality workflows run as an explicit 3-stage chain. Each stage's
success triggers the next via `workflow_run`. A failure at any stage blocks
everything downstream and shows a red check on the PR.

```
  pull_request_target (touches tasks/**)
            │
            ▼
  ┌─────────────────────────────────────┐
  │  Validate Task Structure            │  validate-task-structure.yml
  │  ─────────────────────────────      │
  │  per changed task:                  │
  │    .github/scripts/eval_baseline/   │
  │    validate_runnable.sh             │
  │                                     │
  │  Fails if any task is missing:      │
  │    instruction.md (≥ 50 words)      │
  │    task.toml [task].name            │
  │    environment/Dockerfile           │
  │    tests/test.sh (non-empty)        │
  │    data/ with at least one file     │
  └────────────┬────────────────────────┘
               │ workflow_run: success
               ▼
  ┌─────────────────────────────────────┐
  │  Eval Baseline                      │  eval-baseline.yml
  │  ─────────────────────────────      │
  │  per (task × model) matrix:         │
  │    harbor run codex/gpt-5           │
  │    harbor run claude-code/sonnet    │
  │                                     │
  │  Commits eval/<model>/ back to PR.  │
  │  Re-runs preflight as a safety net  │
  │  (fails loud if structure drifted). │
  └────────────┬────────────────────────┘
               │ workflow_run: success
               ▼
  ┌─────────────────────────────────────┐
  │  Rubric Synth                       │  rubric-synth.yml
  │  ─────────────────────────────      │
  │  per task w/ fresh trajectory:      │
  │    generate_rubrics.py (codex)      │
  │    eval_rubrics.py    (codex)       │
  │                                     │
  │  Commits tests/rubric.json +        │
  │  tests/rubric_eval.json back to PR. │
  └─────────────────────────────────────┘
```

## Bot-owned paths

Experts MUST NOT edit these by hand — the pipeline regenerates them and
any manual edits get overwritten on the next eval-affecting change.

```
tasks/<label>/eval/<model>/                 — owned by Eval Baseline
tasks/<label>/tests/synth/rubric.json       — owned by Rubric Synth
tasks/<label>/tests/synth/rubric_eval.json  — owned by Rubric Synth
```

The expert's own rubric stays at `tasks/<label>/tests/rubric.json` (top
level). The workflow stashes it across generation so the bot's output
never collides with it.

To change what the bot produces, edit one of the *trigger* inputs
(`instruction.md`, `task.toml`, `data/`, `environment/`, `solution/`,
`tests/check_*.py`, `tests/llm_judge.py`, `tests/rubric.json` (expert),
`browsing_sources.md`, `golden_*.json`) and let the chain regenerate.

## Trigger paths

`pull_request_target` fires the first stage when any of these paths change
inside a `tasks/<label>/` dir:

- `instruction.md`, `task.toml`, `browsing_sources.md`
- `data/**`, `environment/**`, `solution/**`
- `tests/check_*.py`, `tests/llm_judge.py`, `tests/test.sh`
- `golden_answer.json`, `golden_trajectory.json`

**Excluded** (so bot commits don't loop):
- `tasks/**/eval/**`
- `tasks/**/tests/synth/**`

## Manual dispatch

Each stage supports `workflow_dispatch` with a `task_path` input for ad-hoc
runs:

```sh
gh workflow run "Validate Task Structure" -f task_path=tasks/my_task
gh workflow run "Eval Baseline"           -f task_path=tasks/my_task
gh workflow run "Rubric Synth"            -f task_path=tasks/my_task
```

When dispatching manually, downstream stages do NOT auto-fire (workflow_run
only triggers from real `pull_request_target` events). Dispatch each stage
explicitly if you want to walk the full chain on a single task.

## Required secrets (org-level on `mercor-code-envs`)

- `AWS_ROLE_ARN` — assume-role for Secrets Manager (already in use)
- `code-envs-llm-api-keys` secret in Secrets Manager with keys:
  - `CODE_ENVS_OPENAI_API_KEY`
  - `CODE_ENVS_ANTHROPIC_API_KEY`

## Adjacent (non-chain) workflows

These run in parallel with the chain — they catch concerns the chain doesn't
address. None gate `Eval Baseline` directly; they fail their own PR check
when problems are found, and reviewers / branch protection rules decide
whether to block merge.

### Verifier / golden / determinism — the validity layer

- **`verifier-qc.yml`** — LLM-as-judge (10 dimensions) on `tests/check_*.py`
  + `tests/test.sh` + (optionally) `tests/llm_judge.py`. Catches over-tight
  tolerances, missing coverage of instruction-mandated outputs, spurious
  checks, and "the golden would fail its own verifier". Emits
  `::warning::`/`::error::` annotations inline on the PR diff plus a
  per-dimension table in the PR summary.

- **`golden-self-test.yml`** — Runs the actual verifier (`tests/test.sh`)
  against `solution/` (treating the expert's solution as the agent's
  output). Hard fail if reward < 0.9. Triggers on changes to verifier code,
  rubric, solution, environment, or `golden_answer.json` — so a rubric edit
  alone fires this check **even when eval-baseline doesn't need to rerun**.

- **`determinism-check.yml`** — Runs `solution/solve.sh` twice in the task's
  docker image, diffs `answer.json` against `task.toml [eval_config].programmatic_tolerance`.
  Hard fail on diverging fields. Triggers on changes to solution, environment,
  or data — anywhere non-determinism could enter.

### Existing surrounding workflows

- `instruction-qc.yml` — LLM-as-judge on instruction quality, advisory.
  No longer posts its own PR comment; its feedback is rolled into the
  single aggregate comment by `qc-aggregate.yml`.
- `bootstrap-task.yml` — creates a new task scaffold from `_template`.
- `paper-screening.yml` — screens the input paper. (Still posts its own
  rejection comment; can be folded into the aggregate when needed.)
- `sync-forks.yml` — keeps writer forks aligned with template main.

### Disabled workflows

These remain in `.github/workflows/` with a `.disabled` suffix so GitHub
Actions does not pick them up. Their content is preserved; rename back to
`.yml` to re-enable.

- `task-qc.yml.disabled` — superseded by the new chain (`validate-task-structure.yml`
  does the structure gate; `eval-baseline.yml` runs harbor; the aggregator
  surfaces the verdict).
- `central-qc-review.yml.disabled` — disabled per project decision.

## Which check fires on which path

| You changed... | Validate | Eval | Synth | Verifier-QC | Golden | Determinism |
|---|---|---|---|---|---|---|
| `instruction.md` | ✅ | ✅ | ✅ | ✅ | — | — |
| `task.toml` | ✅ | ✅ | ✅ | ✅ | — | — |
| `data/**` | ✅ | ✅ | ✅ | — | — | ✅ |
| `environment/**` | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `solution/**` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `tests/check_*.py` | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| `tests/test.sh` | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| `tests/llm_judge.py` | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| `tests/rubric.json` (expert) | ✅ | ✅ | ✅ | — | ✅ | — |
| `tests/synth/**` (bot output) | — | — | — | — | — | — |
| `eval/**` (bot output) | — | — | — | — | — | — |
