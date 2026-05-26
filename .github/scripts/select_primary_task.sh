#!/usr/bin/env bash
# Pick a PR's single "primary" task — the one with the most-sizable diff,
# scoring by lines changed (insertions + deletions). Bot-generated paths
# (eval/, tests/synth*, tests/rubric.refined.json) are excluded from scoring
# so we don't reward eval-baseline-bot / rubric-pipeline-bot commits.
#
# Args:  BASE_SHA HEAD_SHA
# Stdout: single task path (e.g. "tasks/foo") or empty if none qualify.
# Exit:  0 always (empty stdout means "no qualifying task").
#
# Use this everywhere a workflow needs to scope QC to one task per PR.
set -euo pipefail
BASE="${1:?base SHA required}"
HEAD="${2:?head SHA required}"

CANDIDATES=$(git diff --name-only "$BASE...$HEAD" \
  | grep '^tasks/' \
  | grep -v '^tasks/_template/' \
  | sed 's|^\(tasks/[^/]*\)/.*|\1|' \
  | sort -u || true)

[ -z "$CANDIDATES" ] && exit 0

BEST_TASK=""
BEST_SCORE=0
for TASK in $CANDIDATES; do
  # Single awk does the filter AND the sum (a piped `grep -v` that excludes
  # every line returns exit 1, which trips `set -e + pipefail`).
  SCORE=$(git diff --numstat "$BASE...$HEAD" -- "$TASK" \
    | awk '
        BEGIN { FS = "\t" }
        $3 ~ /\/(eval|tests\/synth|tests\/synth_v2)\// { next }
        $3 ~ /\/tests\/rubric\.refined\.json$/ { next }
        {
          a = ($1 == "-" ? 0 : $1)
          d = ($2 == "-" ? 0 : $2)
          s += a + d
        }
        END { print s+0 }
      ')
  if [ "$SCORE" -gt "$BEST_SCORE" ]; then
    BEST_TASK="$TASK"
    BEST_SCORE="$SCORE"
  fi
done

if [ -n "$BEST_TASK" ]; then
  echo "selected primary task: $BEST_TASK (score=$BEST_SCORE lines; candidates: $(echo "$CANDIDATES" | tr '\n' ' '))" >&2
  echo "$BEST_TASK"
fi
