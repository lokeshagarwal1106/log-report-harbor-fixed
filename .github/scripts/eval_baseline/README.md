# eval_baseline

Produces a **static, agent-internet-restricted baseline eval run** for each task, per model. The baseline lives inside the task itself at `tasks/<task>/eval/<model>/` so rubric authors and reviewers can reference a known-good reference run when designing rubrics or comparing harness behavior over time.

## When it fires

`.github/workflows/eval-baseline.yml` runs on every `pull_request_target` that touches eval-affecting paths inside a task:
- `tasks/<task>/instruction.md`
- `tasks/<task>/task.toml`
- `tasks/<task>/browsing_sources.md`
- `tasks/<task>/data/**`
- `tasks/<task>/environment/**`
- `tasks/<task>/tests/**`
- `tasks/<task>/solution/**`

Changes to `tasks/<task>/eval/**` are explicitly excluded so a baseline commit doesn't re-trigger the workflow.

A `workflow_dispatch` entrypoint accepts a single `task_path` for manual runs.

For internal-branch PRs the baseline is committed back to the PR head under `tasks/<task>/eval/<model>/`. For fork PRs the commit-back step is skipped (the base repo can't push to a fork branch); the run is still uploaded as a workflow artifact so reviewers can pull it down.

## Running locally

The same scripts back the `baseline*` recipes in `.github/scripts/justfile` —
see `docs/local-testing.md` for invocation (`just --justfile .github/scripts/justfile ...`
or the recommended `j` alias). Quick reference:

```bash
j baseline <task_name>                        # all three models
j baseline <task_name> gpt                    # codex / gpt-5.4 only
j baseline <task_name> gemini                 # gemini-cli only
j baseline <task_name> claude-sonnet-4-6      # claude-code only
j baseline-debug <task_name> gpt              # keeps the staging dir for inspection
j baseline-check <task_name>                  # preflight only
j baseline-wrap  <task_name>                  # stage + print wrapped dir
```

Local runs require Python 3.12+, Docker, and the relevant agent API key.
`ANTHROPIC_API_KEY` is always required because the verifier uses Claude for the
LLM-judge score regardless of agent. Put keys in `.env` at the repo root. CI
loads them from AWS Secrets Manager (`code-envs-llm-api-keys`).

The baseline runner applies Harbor's verifier-timeout multiplier of `3` to the
pinned 600-second default, giving every verifier 1,800 seconds (30 minutes).
This is a fleet-wide harness setting; it does not change the agent budget or
allow individual tasks to select different verification conditions.

## What gets stored

```
tasks/<task>/eval/<model>/
├── meta.json
├── README.md
├── results/                  ← agent's outputs (mirrors /home/agent/results/ from the run)
└── run/
    ├── instruction.md.snapshot
    ├── task.toml.snapshot
    ├── browsing_sources.md.snapshot
    ├── trajectory.json
    ├── reward.json
    ├── agent_log.txt
    └── harbor_stdout.txt
```

**Latest only** — re-baselining overwrites the prior `(task, model)` directory. History stays in git.

## Output-only convention (IMPORTANT)

`eval/` is a write-only zone for this workflow. No part of the eval pipeline — agent container, verifier container, instruction_qc, central-qc-review, paper-screening — should read from `eval/`. Three layers of defense:

1. **Staging exclusion**: `wrap_task.sh` rsyncs the task to a temp directory with `--exclude=eval` before invoking harbor. The wrapped container never sees prior baseline output.
2. **Harbor mount semantics**: harbor mounts only `data/` into the agent and `tests/` into the verifier. `eval/` is in neither.
3. **Documentation**: each baseline directory gets a `README.md` reminder; instruction_qc's image scanner is restricted to `data/` and `solution/` (not `eval/`).

If you write a new script that consumes task content, always exclude `eval/`.

## Preflight gate — what "runnable" means

`validate_runnable.sh` requires all of the following before a baseline is attempted:
- `instruction.md` exists and is ≥ 50 words
- `task.toml` exists and contains `[task]` and `name`
- `environment/Dockerfile` (or `docker-compose.yaml`) exists
- `tests/test.sh` exists and is non-empty
- `data/` exists with ≥ 1 file matching common data extensions (`.pdf .md .csv .json .txt .xml .yaml`)

Tasks that fail any check are SKIPPED with the reason logged. No partial baseline.

## Harbor-native agent networking

The baseline uses Harbor 0.18's phase-scoped network policy; it does not edit
`/etc/hosts`, override the image entrypoint, or modify the task Dockerfile.

1. `wrap_task.sh` stages the task and applies an empty `[agent]` allowlist to
   `task.toml`. The environment's baseline remains public.
2. Harbor starts the environment and installs the selected agent while the
   public baseline is active.
3. During `agent.run()`, Harbor's Docker egress-control sidecar switches the
   container to the allowlist. `run_baseline.sh` adds exactly one host:
   `api.openai.com`, `generativelanguage.googleapis.com`, or
   `api.anthropic.com`, depending on the agent.
4. Harbor restores the public baseline before verification, so package setup
   and the Anthropic LLM judge continue to work.

GitHub, raw GitHub, Hugging Face, arXiv, other preprint servers, package
registries, arbitrary domains, and direct IP connections are therefore blocked
during the agent phase because none is allowlisted. The policy is enforced by
Harbor outside the task container, including when the agent runs as root.

Provider-side browsing is a separate path through the allowed API endpoint.
The runner disables Codex web search and Claude's `WebSearch`/`WebFetch` tools;
the patched Gemini adapter excludes `google_web_search` and `web_fetch` and
disables telemetry. If stronger resistance to a deliberately adversarial agent
is ever needed, put a credential-holding request filter in front of each model
API. That additional hardening is intentionally outside the current design.

## Models

Matrix runs all three:
- `codex` agent + `gpt-5.4` model
- `gemini-cli` agent + `google/gemini-3.1-pro-preview` model
- `claude-code` agent + `claude-sonnet-4-6` model

Identical to the task-qc matrix.

## Adapting for other QC layers (e.g. autoQC)

`run_baseline.sh` deliberately supports only agents with an explicit provider-host and provider-tool policy. Add both policies before enabling another agent.

## File reference

| File | Role |
|---|---|
| `validate_runnable.sh` | Preflight: is the task complete enough to run? Exits 0 if yes. |
| `wrap_task.sh` | Stages the task without `eval/` and applies the agent-phase policy. |
| `configure_agent_network.py` | Validates public setup/verifier phases and injects the empty agent allowlist. |
| `run_baseline.sh` | Orchestrator: preflight → wrap → harbor run → store. |
| `store_run.py` | Reads harbor's outputs and organizes them into `tasks/<task>/eval/<model>/`. |
| `versions.env` | Pins the Harbor/agent compatibility tuple used by CI and local runs. |
| `eval_agents/patched_gemini.py` | Preserves the Gemini 3.1 binary-render fix and disables provider web tools. |
