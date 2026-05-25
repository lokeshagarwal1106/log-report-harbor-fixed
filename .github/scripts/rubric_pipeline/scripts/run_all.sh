#!/usr/bin/env bash
# Run the rubric pipeline on every task under tasks_0/ with a concurrency cap.
#
# Usage:
#   ./rubric_pipeline/scripts/run_all.sh                 # default concurrency 6
#   ./rubric_pipeline/scripts/run_all.sh 10              # concurrency 10
#   ./rubric_pipeline/scripts/run_all.sh 6 --stop-after grade_trajectories
#
# Per-task logs land in qc-logs/<timestamp>_rubric/<task>.log.
# Mirrors the destination repo's `just reverify-all` ergonomics.

set -o pipefail

CONCURRENCY="${1:-6}"
shift 2>/dev/null || true

# scripts/run_all.sh -> ../.. is the git repo root (where tasks_0/ lives).
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PACKAGE_ROOT="$REPO_ROOT/rubric_pipeline"
export PYTHONPATH="$PACKAGE_ROOT${PYTHONPATH:+:$PYTHONPATH}"

VENV_PY="${VENV_PY:-$REPO_ROOT/.venv/bin/python}"
if [ ! -x "$VENV_PY" ]; then
    if command -v python3 >/dev/null; then
        VENV_PY=python3
    else
        echo "ERROR: no python interpreter (looked for $VENV_PY and python3)" >&2
        exit 1
    fi
fi

tasks=()
for d in "$REPO_ROOT"/tasks_0/T*__*; do
    [ -d "$d" ] || continue
    [ -f "$d/tests/rubric.json" ] || continue
    tasks+=("$(basename "$d")")
done

total=${#tasks[@]}
[ "$total" -eq 0 ] && { echo "no tasks found under $REPO_ROOT/tasks_0/" >&2; exit 1; }

ts="$(date -u +%Y%m%dT%H%M%SZ)"
LOG_DIR="$REPO_ROOT/qc-logs/${ts}_rubric"
mkdir -p "$LOG_DIR"

echo "queued: $total tasks  conc=$CONCURRENCY  logs=$LOG_DIR"
echo "extra args passed to rubric_pipeline: $*"

declare -A pid_to_task
finished=0
failed=0

drain() {
    local rc dp ds
    if wait -n; then rc=0; else rc=$?; fi
    finished=$((finished + 1))
    for dp in "${!pid_to_task[@]}"; do
        if ! kill -0 "$dp" 2>/dev/null; then
            ds="${pid_to_task[$dp]}"
            unset 'pid_to_task[$dp]'
            if [ "$rc" -eq 0 ]; then
                printf '  [%3d/%3d] OK   %s\n' "$finished" "$total" "$ds"
            else
                printf '  [%3d/%3d] FAIL %s (exit %d)  log=%s/%s.log\n' \
                       "$finished" "$total" "$ds" "$rc" "$LOG_DIR" "$ds"
                failed=$((failed + 1))
            fi
            break
        fi
    done
}

for t in "${tasks[@]}"; do
    while [ "${#pid_to_task[@]}" -ge "$CONCURRENCY" ]; do drain; done
    log="$LOG_DIR/${t}.log"
    (
        "$VENV_PY" -m rubric_pipeline "$REPO_ROOT/tasks_0/$t" "$@"
    ) > "$log" 2>&1 &
    pid_to_task[$!]="$t"
done

while [ "${#pid_to_task[@]}" -gt 0 ]; do drain; done

echo "done: total=$total failed=$failed  logs=$LOG_DIR"
