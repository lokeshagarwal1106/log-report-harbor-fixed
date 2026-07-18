#!/usr/bin/env bash
# Orchestrate a single baseline eval run for one (task, agent, model) tuple.
#
# 1. Validate the task is structurally runnable (validate_runnable.sh).
# 2. Stage the task with a Harbor agent-phase allowlist (wrap_task.sh).
# 3. Run harbor against the wrapped task, capturing all output.
# 4. Organize artifacts into tasks/<task>/eval/<model>/ (store_run.py).
#
# Usage:
#   run_baseline.sh <task_dir> <agent> <model>
#
# Env:
#   OPENAI_API_KEY      required for `codex` agent
#   ANTHROPIC_API_KEY   required for `claude-code` agent (and ALWAYS for the verifier)
#   GOOGLE_API_KEY      required for `gemini-cli` agent
#   GEMINI_API_KEY      required for the gemini-cli agent (GOOGLE_API_KEY alone is not accepted)
#   HARBOR_FLAGS        whitespace-separated extra `harbor run` flags
#                       (default: --env docker -y --debug)
#
# Exits non-zero on infra failure (harbor crash, missing deps, validation
# failure). A normal harbor run that yields a low reward still exits 0 —
# baseline is descriptive, not pass/fail.

set -uo pipefail

if [ $# -ne 3 ]; then
  echo "usage: $0 <task_dir> <agent> <model>" >&2
  exit 2
fi
TASK_DIR=$(realpath "$1")
AGENT="$2"
MODEL="$3"
HARBOR_FLAGS_VALUE="${HARBOR_FLAGS:---env docker -y --debug}"
read -r -a HARBOR_ARGS <<< "$HARBOR_FLAGS_VALUE"

# Harbor 0.18.0 defaults the verifier to 600 seconds. SciCode verification
# combines repeated scientific recomputation with an LLM judge, so keep the
# fleet-wide baseline budget at 30 minutes without changing the agent budget or
# letting individual tasks grant themselves different run conditions.
VERIFIER_TIMEOUT_MULTIPLIER=3

SELF_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$SELF_DIR/versions.env"

# The task's empty agent allowlist blocks every destination until this runner
# adds the one API host required by the selected agent. Provider-side browsing
# must also be disabled because those tools execute beyond the container's
# network boundary.
NETWORK_ARGS=()
AGENT_ARGS=()
case "$AGENT" in
  codex)
    PROVIDER_HOST="api.openai.com"
    NETWORK_ARGS+=(--allow-agent-host "$PROVIDER_HOST")
    AGENT_ARGS+=(--ak "version=$CODEX_VERSION")
    AGENT_ARGS+=(--ak "web_search=disabled")
    ;;
  gemini-cli)
    PROVIDER_HOST="generativelanguage.googleapis.com"
    NETWORK_ARGS+=(--allow-agent-host "$PROVIDER_HOST")
    AGENT_ARGS+=(--ak "version=$GEMINI_CLI_VERSION")
    AGENT_ARGS+=(--ae "GEMINI_TELEMETRY_ENABLED=false")
    ;;
  claude-code)
    PROVIDER_HOST="api.anthropic.com"
    NETWORK_ARGS+=(--allow-agent-host "$PROVIDER_HOST")
    AGENT_ARGS+=(--ak "disallowed_tools=WebSearch,WebFetch")
    AGENT_ARGS+=(--ae "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1")
    AGENT_ARGS+=(--ae "DISABLE_AUTOUPDATER=1")
    ;;
  *)
    echo "::error::no fail-closed network policy configured for agent: $AGENT" >&2
    exit 2
    ;;
esac

# 0. Sanity: harbor on PATH + the API keys the verifier actually needs.
# Fail loudly BEFORE we wrap anything so we don't leave a half-written
# staging dir behind on misconfigured environments.
if ! command -v harbor >/dev/null 2>&1; then
  echo "::error::harbor not on PATH. Install it with:" >&2
  echo "    uv pip install \"harbor==$HARBOR_PACKAGE_VERSION\" --system" >&2
  echo "  or run \`just setup\` to provision the local .venv." >&2
  exit 127
fi
HARBOR_ACTUAL=$(harbor --version 2>/dev/null | head -1 || true)
if [ "$HARBOR_ACTUAL" != "$HARBOR_PACKAGE_VERSION" ]; then
  echo "::error::eval baseline requires Harbor $HARBOR_PACKAGE_VERSION (found: ${HARBOR_ACTUAL:-unknown})" >&2
  exit 78
fi

# Required env. The agent under test needs ONE of these (per agent). The
# verifier ALWAYS needs ANTHROPIC_API_KEY because `tests/llm_judge.py` calls
# Claude Sonnet for the LLM-judge score, regardless of which agent ran.
MISSING=()
case "$AGENT" in
  codex)       [ -z "${OPENAI_API_KEY:-}" ]    && MISSING+=("OPENAI_API_KEY (agent=codex)") ;;
  claude-code) [ -z "${ANTHROPIC_API_KEY:-}" ] && MISSING+=("ANTHROPIC_API_KEY (agent=claude-code)") ;;
  gemini-cli)  [ -z "${GEMINI_API_KEY:-}" ] && MISSING+=("GEMINI_API_KEY (agent=gemini-cli; the CLI does not accept GOOGLE_API_KEY alone)") ;;
esac
[ -z "${ANTHROPIC_API_KEY:-}" ] && MISSING+=("ANTHROPIC_API_KEY (verifier always uses Claude Sonnet for the LLM-judge step)")

if [ ${#MISSING[@]} -gt 0 ]; then
  echo "::error::missing required env vars before invoking harbor:" >&2
  for m in "${MISSING[@]}"; do echo "  - $m" >&2; done
  echo "" >&2
  echo "  Add them to .env at the repo root (auto-loaded by \`just\`):" >&2
  echo "    OPENAI_API_KEY=sk-..." >&2
  echo "    ANTHROPIC_API_KEY=sk-ant-..." >&2
  exit 78  # EX_CONFIG
fi

# 1. Preflight. Capture stdout to a temp file so we can read the last line
# regardless of exit code (piping through `tail` swallows the exit status).
PREFLIGHT_OUT=$(mktemp)
if bash "$SELF_DIR/validate_runnable.sh" "$TASK_DIR" > "$PREFLIGHT_OUT" 2>&1; then
  PREFLIGHT=$(tail -1 "$PREFLIGHT_OUT")
  echo "preflight: $PREFLIGHT"
else
  PREFLIGHT=$(tail -1 "$PREFLIGHT_OUT")
  echo "::error::baseline preflight failed for $TASK_DIR: $PREFLIGHT"
  rm -f "$PREFLIGHT_OUT"
  exit 1
fi
rm -f "$PREFLIGHT_OUT"

# 2. Stage with Harbor's agent-phase allowlist. wrap_task.sh emits diagnostics
# on stderr and the final staging path on the LAST line of stdout. Capture them
# separately
# so we can fail loudly if it didn't produce a valid path.
WRAP_OUT=$(mktemp)
if ! bash "$SELF_DIR/wrap_task.sh" "$TASK_DIR" > "$WRAP_OUT"; then
  echo "::error::wrap_task.sh exited non-zero"
  cat "$WRAP_OUT" >&2
  rm -f "$WRAP_OUT"
  exit 1
fi
STAGING=$(tail -1 "$WRAP_OUT")
rm -f "$WRAP_OUT"
[ -d "$STAGING" ] || { echo "::error::wrap_task.sh did not produce a valid staging dir: $STAGING"; exit 1; }
echo "staged at: $STAGING"

# 3. Run harbor.
TASK_NAME=$(basename "$TASK_DIR")
RUN_LABEL="${TASK_NAME}__${MODEL//[^a-zA-Z0-9._-]/-}"
JOBS_DIR=$(mktemp -d -t harbor_jobs_${RUN_LABEL}_XXXXXX)
HARBOR_STDOUT="/tmp/harbor_baseline_${RUN_LABEL}.log"
# Publish paths for the workflow's failed-attempt salvage step (must happen
# BEFORE the long harbor run so a step timeout still finds them).
if [ -n "${GITHUB_ENV:-}" ]; then
  {
    echo "EB_HARBOR_STDOUT=$HARBOR_STDOUT"
    echo "EB_JOBS_DIR=$JOBS_DIR"
  } >> "$GITHUB_ENV"
fi

# gemini-cli ships a broken multimodal-functionResponse gate for gemini-3.1-*
# models: binary tool results (PDF reads) make the model return an empty
# candidate and the CLI aborts, zeroing the eval. Run our patched agent
# subclass instead (see eval_agents/patched_gemini.py); the friendly name
# stays in preflight, slugs, and meta.json.
HARBOR_AGENT="$AGENT"
if [ "$AGENT" = "gemini-cli" ]; then
  export PYTHONPATH="${SELF_DIR}${PYTHONPATH:+:$PYTHONPATH}"
  HARBOR_AGENT="eval_agents.patched_gemini:PatchedGeminiCli"
  echo "gemini-cli: using PatchedGeminiCli (multimodal-FR fix)"
fi

echo "running harbor: agent=$AGENT model=$MODEL"
echo "  agent net: allowlist ($PROVIDER_HOST only)"
echo "  staging:    $STAGING"
echo "  jobs dir:   $JOBS_DIR"
echo "  stdout log: $HARBOR_STDOUT"

# Harbor writes its `jobs/` dir relative to CWD. Run from a controlled
# output dir so we know exactly where it lands. Pass an absolute -p so the
# staging path doesn't depend on CWD. The justfile sets PATH using an
# absolute venv path so `cd` here doesn't break harbor binary lookup.
mkdir -p "$JOBS_DIR"
(
  cd "$JOBS_DIR" && \
  harbor run \
    -p "$STAGING" \
    -a "$HARBOR_AGENT" \
    -m "$MODEL" \
    --verifier-timeout-multiplier "$VERIFIER_TIMEOUT_MULTIPLIER" \
    "${HARBOR_ARGS[@]}" \
    "${NETWORK_ARGS[@]}" \
    "${AGENT_ARGS[@]}" \
    2>&1
) | tee "$HARBOR_STDOUT"
HARBOR_EXIT=${PIPESTATUS[0]}
echo "harbor exit: $HARBOR_EXIT"

# Harbor's jobs dir is now exactly $JOBS_DIR/jobs/.
if [ -d "$JOBS_DIR/jobs" ]; then
  REAL_JOBS="$JOBS_DIR/jobs"
else
  # Defensive fallback — try the staging dir and the script's invocation dir
  # in case a future harbor version puts jobs/ elsewhere.
  for cand in "$STAGING/jobs" "$STAGING/.harbor/jobs" "$PWD/jobs"; do
    [ -d "$cand" ] && { REAL_JOBS="$cand"; break; }
  done
  REAL_JOBS="${REAL_JOBS:-$JOBS_DIR}"
fi
echo "harbor jobs dir: $REAL_JOBS"

# Best-effort harbor version capture for meta.json.
HARBOR_VERSION=$(harbor --version 2>/dev/null | head -1 || echo "")

# 4. Organize outputs into the per-task eval/ tree.
python3 "$SELF_DIR/store_run.py" \
  --task-dir "$TASK_DIR" \
  --model "$MODEL" \
  --agent "$AGENT" \
  --jobs-dir "$REAL_JOBS" \
  --harbor-stdout "$HARBOR_STDOUT" \
  --exit-code "$HARBOR_EXIT" \
  --harbor-version "$HARBOR_VERSION"
STORE_EXIT=$?

# 5. Clean up the staging dir to keep the runner image lean.
# Set EVAL_BASELINE_KEEP_STAGING=1 to preserve it for debugging.
if [ "${EVAL_BASELINE_KEEP_STAGING:-0}" = "1" ]; then
  echo "EVAL_BASELINE_KEEP_STAGING=1 — leaving staging dir at $STAGING"
else
  rm -rf "$STAGING"
fi

if [ "$STORE_EXIT" -eq 3 ]; then
  echo "::error::baseline run produced no harbor outputs — refusing to commit an empty placeholder."
  echo "  Investigate:"
  echo "    * did harbor finish building the image?"
  echo "    * did the run hit a wall-clock or OOM limit?"
  echo "    * is OPENAI_API_KEY valid (agent codex/gpt-5)?"
  echo "    * is ANTHROPIC_API_KEY valid (verifier always uses Claude for the LLM-judge step)?"
  echo "    * is the docker daemon reachable?"
  echo "  Harbor stdout was captured at: $HARBOR_STDOUT"
  exit 3
fi
if [ "$STORE_EXIT" -eq 5 ]; then
  echo "::error::the verifier left no trustworthy completed measurement — refusing to record a score."
  echo "  Its verifier-scoped reward_details.json is missing, invalid, or inconsistent"
  echo "  with the sibling reward.txt; see store_run.py's diagnostic above."
  echo "  reward.txt may still contain the upfront 0.0 placeholder written so a killed"
  echo "  verifier does not trip harbor's RewardFileNotFoundError. Without a validated"
  echo "  completion record, it must not be committed as a score."
  echo "  Investigate:"
  echo "    * did the verifier exceed harbor's wall-clock limit (VerifierTimeoutError)?"
  echo "    * did a check script or the llm_judge hang or get OOM-killed?"
  echo "  Note harbor exits 0 even when it reports VerifierTimeoutError, so a green"
  echo "  harbor exit code does not mean the run was graded."
  echo "  Harbor stdout was captured at: $HARBOR_STDOUT"
  exit 5
fi
if [ "$STORE_EXIT" -ne 0 ]; then
  echo "::error::store_run.py failed (exit $STORE_EXIT)"
  exit "$STORE_EXIT"
fi
if [ "$HARBOR_EXIT" -ne 0 ]; then
  echo "::warning::harbor exited non-zero ($HARBOR_EXIT); baseline artifacts still committed"
fi

# 6. A verifier component that crashed (llm_judge/check_* setup error) makes the
# reward a silent partial score — test.sh's fault-tolerance records it in
# reward.json setup_errors. That must red the row, never pass as a real 0.
# (This is exactly how the always-keyless llm_judge went unnoticed for weeks.)
MODEL_SAFE=$(printf '%s' "$MODEL" | tr -c 'a-zA-Z0-9._-' '-')
REWARD_JSON="$TASK_DIR/eval/$MODEL_SAFE/run/reward.json"
if [ -f "$REWARD_JSON" ]; then
  SETUP_ERRS=$(python3 -c "
import json, sys
try:
    d = json.load(open('$REWARD_JSON'))
except Exception:
    sys.exit(0)
errs = d.get('setup_errors') or []
for e in errs:
    print(e)
")
  if [ -n "$SETUP_ERRS" ]; then
    echo "::error::verifier setup errors — the reward is a partial score, not a real measurement:"
    printf '%s\n' "$SETUP_ERRS" | sed 's/^/    /'
    echo "  (artifacts are stored/uploaded; commit-back is withheld so a broken-verifier reward is never recorded as a baseline)"
    exit 4
  fi
fi
exit 0
