#!/usr/bin/env bash
# Preflight check: is a task's structure complete enough to run an eval?
# Exits 0 if runnable, 1 otherwise. Prints a single human-readable reason
# on the LAST line of stdout when not runnable.
#
# Usage: validate_runnable.sh <task_dir>

set -uo pipefail

if [ $# -ne 1 ]; then
  echo "usage: $0 <task_dir>" >&2
  exit 2
fi
TASK_DIR="$1"

fail() { echo "$1"; exit 1; }

[ -d "$TASK_DIR" ] || fail "not a directory: $TASK_DIR"
[ -f "$TASK_DIR/instruction.md" ] || fail "missing instruction.md"
WC=$(wc -w < "$TASK_DIR/instruction.md" | tr -d ' ')
[ "$WC" -ge 50 ] || fail "instruction.md too short ($WC words, need >= 50)"

[ -f "$TASK_DIR/task.toml" ] || fail "missing task.toml"
grep -q '\[task\]' "$TASK_DIR/task.toml" || fail "task.toml missing [task] section"
# harbor contract (no wrap-time injection): [task].name identifies the task and
# top-level artifacts captures the agent's deliverables. Match the key lines, not
# a bare 'name' substring (which also hit domain_name / file {name=...}).
grep -qE '^[[:space:]]*name[[:space:]]*=' "$TASK_DIR/task.toml" \
  || fail "task.toml missing [task] name (harbor identifies the task by it)"
grep -qE '^[[:space:]]*artifacts[[:space:]]*=' "$TASK_DIR/task.toml" \
  || fail "task.toml missing top-level artifacts (harbor deliverable capture)"

[ -d "$TASK_DIR/environment" ] || fail "missing environment/ directory"
[ -f "$TASK_DIR/environment/Dockerfile" ] \
  || [ -f "$TASK_DIR/environment/docker-compose.yaml" ] \
  || [ -f "$TASK_DIR/environment/docker-compose.yml" ] \
  || fail "environment/ has no Dockerfile or docker-compose.yaml"

[ -d "$TASK_DIR/tests" ] || fail "missing tests/ directory"
[ -s "$TASK_DIR/tests/test.sh" ] || fail "tests/test.sh missing or empty"

# New format ships agent data under environment/data/; older tasks used data/.
if [ -d "$TASK_DIR/environment/data" ]; then
  DATA_DIR="$TASK_DIR/environment/data"
elif [ -d "$TASK_DIR/data" ]; then
  DATA_DIR="$TASK_DIR/data"
else
  fail "missing data directory (environment/data/ or data/)"
fi
FILES=$(find "$DATA_DIR" -type f \( \
  -name '*.pdf' -o -name '*.md' -o -name '*.csv' -o -name '*.json' \
  -o -name '*.txt' -o -name '*.xml' -o -name '*.yaml' -o -name '*.yml' \
\) | wc -l | tr -d ' ')
[ "$FILES" -ge 1 ] || fail "$DATA_DIR has no data files (pdf/md/csv/json/txt/xml/yaml)"

echo "runnable"
exit 0
