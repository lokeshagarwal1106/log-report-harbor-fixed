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
  │  report gates the PR on blocking    │
  │  failures (NEEDS_REVIEW advisory).  │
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

  QC Aggregate (qc-aggregate.yml) listens to all three stages completing and
  maintains ONE sticky PR comment: the Auto QC per-dimension findings plus the
  eval rewards and rubric state committed on the PR head, with not-yet-run
  stages marked pending. Rendering: .github/scripts/qceval/render_report.py.
```

Auto QC is the `qceval` engine vendored at `.github/scripts/qceval/`. It replaces
the previous per-concern QC workflows (paper screening, instruction QC, verifier
QC, validate-task-structure, golden self-test, determinism check), which are now
layers inside it. See `.github/scripts/qceval/projects/scicode/` for the layer set
and `scicode-qc-layer-reference.md` in the QC repo for per-layer detail.

## Auto QC phases

Each phase is a check group in the engine; the `report` job consumes all three.

- **static** — no services: assets open, Unix line endings, instruction present,
  environment buildable, no answer leak, data mounted, solution sound, provenance,
  base image + judge dependency, and the per-task-type contract (one layer per type).
- **llm** — gpt-5.4 judges: instruction QC (the 19-dimension rubric), source suitability,
  verifier QC (the 10-dimension A-J rubric), reference-trajectory match, and novelty
  (paper/repo-sourced tasks only).
- **docker** — image builds, bidirectional oracle (golden >= 0.9 / no-op <= 0.3,
  via the canonical test.sh with the in-container judge keys), deterministic reruns.

Blocking failures (`REJECT`/`ERROR`) fail the check; `NEEDS_REVIEW` is advisory.

## Trigger paths

`pull_request_target` fires Auto QC when a `tasks/<label>/` file changes, excluding
`tasks/_template/**` and `tasks/**/eval/**` (bot output).

## Rubric Pipeline from an external platform (JSON payload)

The rubric pipeline also runs from a `repository_dispatch` with the task content in a
JSON payload instead of committed files (for the external tasking platform):

```sh
curl -X POST \
  -H "Authorization: Bearer $GITHUB_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/mercor-code-envs/scicode-template/dispatches \
  -d '{"event_type": "rubric-pipeline", "client_payload": {
        "task_id": "my_task",
        "callback_url": "https://platform.example/hook",
        "task": {"rubric": {...}, "instruction": "...",
                 "files": {"solution/solve.py": {"content": "..."}}},
        "trajectories": {"codex__gpt-5": {"url": "https://presigned..."}}
      }}'
```

The full payload schema is documented in
`.github/scripts/rubric_pipeline/payload_to_task.py`. Each file is inline
(`content` / `content_b64`) or fetched (`url`); GitHub caps `client_payload` at
~64 KB, so large content (trajectories) should come via presigned URLs. Results
land in a `rubric-payload-<task_id>-<run_id>` artifact, and are POSTed to
`callback_url` (status + `rubric.final.json` + `calibrate_analysis.json`) when one is given. The PR-chain
jobs skip on this event.

## Overriding a QC REJECT (reviewer escape hatch)

LLM-judge layers can occasionally REJECT on a hallucinated finding. A reviewer
(triage/write permission) can adjudicate: apply the **`qc-override`** label to
the PR and re-run the Auto QC workflow. When that run completes, eval-baseline's
QC-pass gate proceeds despite the failing verdict (with a `::warning::` naming
the override) and results commit back normally. Scope: only the QC-verdict gate
is overridable — the docker-build and runnable-preflight gates stay hard, and
the Auto QC check itself remains red on the PR so the disputed verdict stays
visible. The label application is the audit trail.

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
