# eval_baseline

Produces a **static, web-search-blocked baseline eval run** for each task, per model. The baseline lives inside the task itself at `tasks/<task>/eval/<model>/` so rubric authors and reviewers can reference a known-good reference run when designing rubrics or comparing harness behavior over time.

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
j baseline <task_name>                        # both models
j baseline <task_name> gpt-5                  # codex / gpt-5 only
j baseline <task_name> claude-sonnet-4-6      # claude-code only
j baseline-debug <task_name> gpt-5            # keeps the staging dir for inspection
j baseline-check <task_name>                  # preflight only
j baseline-wrap  <task_name>                  # stage + print wrapped dir
```

Local runs need `OPENAI_API_KEY` (for `codex`) and `ANTHROPIC_API_KEY` (always — the verifier uses Claude for the LLM-judge score regardless of agent) in `.env` at the repo root. CI pulls both from AWS Secrets Manager (`code-envs-llm-api-keys`).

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

## Web-search blocking

Cookbook-style. `wrap_task.sh` appends `network/Dockerfile.fragment` to the task's Dockerfile in the staging copy, which adds:
- A blocklist file (`network/blocklist.txt`) of known web-search and academic-search hosts.
- `entrypoint.sh` that writes `127.0.0.1 <host>` lines to `/etc/hosts` for every blocked host, then starts a small Python HTTP server on `:80` and `:443`.
- `block-server.py` returns `403` with body:
  > `ACCESS DENIED: web search is disabled for baseline eval runs. Use only the files mounted at /home/agent/data/ and any URLs explicitly listed in /home/agent/data/browsing_sources.md. Do not retry this request.`

Acknowledged limitations (same as harbor-cookbook): an adversarial agent could bypass via direct IP, edit `/etc/hosts`, or use non-HTTP exfil. The clear 403 message is the practical mitigation — the agent stops trying.

## Models

Matrix runs both:
- `codex` agent + `gpt-5` model
- `claude-code` agent + `claude-sonnet-4-6` model

Identical to the task-qc matrix.

## Adapting for other QC layers (e.g. autoQC)

`run_baseline.sh` is a generic wrapper around `harbor run`. To use it for an agentic autoQC pass: invoke with a different `<agent>` argument that has file-access tools. Storage and network blocking work the same way.

## File reference

| File | Role |
|---|---|
| `validate_runnable.sh` | Preflight: is the task complete enough to run? Exits 0 if yes. |
| `wrap_task.sh` | Stages the task to a temp dir + appends the network-block layer to its Dockerfile. |
| `run_baseline.sh` | Orchestrator: preflight → wrap → harbor run → store. |
| `store_run.py` | Reads harbor's outputs and organizes them into `tasks/<task>/eval/<model>/`. |
| `network/blocklist.txt` | Search-engine domains routed to the 403 server. |
| `network/block-server.py` | The local 403 server. |
| `network/entrypoint.sh` | Container entrypoint that wires up routing + starts the server. |
| `network/Dockerfile.fragment` | Appended to a task's Dockerfile in the staging copy. |
