#!/usr/bin/env bash
# Stage a task to a temp dir + append the network-block layer to its
# Dockerfile, so a subsequent `harbor run -p <staging>` runs the task with web
# search disabled.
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
NETWORK_DIR="$SELF_DIR/network"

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

# Place the network-block payload alongside the staged Dockerfile.
mkdir -p "$STAGING/environment/.eval_baseline_block"
cp "$NETWORK_DIR/block-server.py" "$STAGING/environment/.eval_baseline_block/"
cp "$NETWORK_DIR/blocklist.txt"   "$STAGING/environment/.eval_baseline_block/"
cp "$NETWORK_DIR/entrypoint.sh"   "$STAGING/environment/.eval_baseline_block/"
chmod +x "$STAGING/environment/.eval_baseline_block/entrypoint.sh"

# Append the fragment if the task uses a Dockerfile. (docker-compose tasks
# are out of scope for V1 — they need a per-service fragment; flag it.)
DF="$STAGING/environment/Dockerfile"
if [ -f "$DF" ]; then
  printf '\n' >> "$DF"
  cat "$NETWORK_DIR/Dockerfile.fragment" >> "$DF"
  echo "wrap_task: appended network-block layer to $DF" >&2
else
  echo "wrap_task: WARNING — no environment/Dockerfile found; docker-compose-based tasks aren't wrapped in V1." >&2
fi

# Inject `artifacts = ["/home/agent/results"]` into the staged task.toml so
# harbor captures the agent's deliverable tree at the end of the run.
# (Harbor's documented mechanism — see harbor-cookbook/recipes/multi-step.)
# Idempotent: skip if the task.toml already declares an artifacts line.
TOML="$STAGING/task.toml"
if [ -f "$TOML" ]; then
  if ! grep -qE '^[[:space:]]*artifacts[[:space:]]*=' "$TOML"; then
    {
      echo '# Injected by eval_baseline/wrap_task.sh — capture agent deliverables.'
      echo 'artifacts = ["/home/agent/results"]'
      echo ''
      cat "$TOML"
    } > "$TOML.tmp" && mv "$TOML.tmp" "$TOML"
    echo "wrap_task: injected artifacts=[\"/home/agent/results\"] into $TOML" >&2
  else
    echo "wrap_task: task.toml already declares artifacts; leaving alone" >&2
  fi
fi

# Emit the staging path (consumed by run_baseline.sh).
echo "$STAGING"
