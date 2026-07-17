#!/usr/bin/env bash
# Stage a task to a temp dir and apply Harbor's agent-phase network policy.
# The environment remains public for setup and verification; only agent.run()
# is switched to an empty allowlist. run_baseline.sh supplies the selected
# provider API as that phase's sole allowed host.
#
# Usage:
#   wrap_task.sh <task_dir> [staging_dir]
#
# If staging_dir is omitted, a temp dir is created and its path is printed on
# the LAST line of stdout. Other diagnostic chatter goes to stderr.
#
# Excludes `eval/` so prior baseline outputs don't bleed back into the next
# run (and so the agent can never see them via the staged tree).

set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 <task_dir> [staging_dir]" >&2
  exit 2
fi
SRC=$(realpath "$1")
[ -d "$SRC" ] || { echo "not a directory: $SRC" >&2; exit 2; }

SELF_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PYTHON_BIN="${EVAL_BASELINE_PYTHON:-python3}"

if [ -n "${2-}" ]; then
  STAGING="$2"
  rm -rf "$STAGING"
  mkdir -p "$STAGING"
else
  STAGING=$(mktemp -d -t eval_baseline_stage_XXXXXX)
fi

echo "wrap_task: staging $SRC -> $STAGING (excluding eval/)" >&2

# Copy the task minus eval/. rsync is the obvious choice; fall back to a
# cp + rm pattern if rsync isn't installed.
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete \
        --exclude='eval' \
        --exclude='eval/' \
        --exclude='**/eval/' \
        "$SRC"/ "$STAGING"/
else
  cp -a "$SRC"/. "$STAGING"/
  rm -rf "$STAGING/eval"
fi

# Harbor 0.18 applies this policy outside the task container. The staged image
# is intentionally left unchanged, so its package installation and entrypoint
# behave exactly like the source task.
"$PYTHON_BIN" "$SELF_DIR/configure_agent_network.py" "$STAGING/task.toml"
echo "wrap_task: applied Harbor agent-phase allowlist policy" >&2

# [task].name and top-level artifacts=["/home/agent/results"] are part of the
# task.toml spec (harbor contract, enforced by the skill validator), so there is
# nothing to inject here — the staged task.toml already carries both.

# Emit the staging path (consumed by run_baseline.sh).
echo "$STAGING"
