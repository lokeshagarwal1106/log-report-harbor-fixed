#!/usr/bin/env bash
# Local mirror of the rubric-refinement.yml workflow's eval-first loop.
# Runs against a task on disk and writes all artifacts to a working dir.
#
# Usage:
#   ./local_loop.sh <task_dir> [--target-min 0.35] [--target-max 0.55] [--max-iter 3] [--work-dir /tmp/rr-local]
#
# Requires: OPENAI_API_KEY + ANTHROPIC_API_KEY in env (or .env at repo root);
# docker running; harbor on PATH.

set -uo pipefail

TASK_DIR=""
TARGET_MIN="0.35"
TARGET_MAX="0.55"
MAX_ITER="3"
WORK_DIR="/tmp/rr-local"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target-min)  TARGET_MIN="$2"; shift 2 ;;
    --target-max)  TARGET_MAX="$2"; shift 2 ;;
    --max-iter)    MAX_ITER="$2"; shift 2 ;;
    --work-dir)    WORK_DIR="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,12p' "$0"; exit 0 ;;
    *)
      if [ -z "$TASK_DIR" ]; then TASK_DIR="$1"; else
        echo "unknown arg: $1" >&2; exit 2; fi
      shift ;;
  esac
done

if [ -z "$TASK_DIR" ]; then
  echo "usage: $0 <task_dir> [--target-min 0.35] [--target-max 0.55] [--max-iter 3]" >&2
  exit 2
fi
if [ ! -d "$TASK_DIR" ]; then
  echo "task dir not found: $TASK_DIR" >&2; exit 2
fi

REPO_ROOT=$(git -C "$TASK_DIR" rev-parse --show-toplevel 2>/dev/null || pwd)
REFINE_PY="$REPO_ROOT/.github/scripts/rubric_refinement/refine.py"
CANONICAL_TEST_SH="$REPO_ROOT/.github/scripts/test.sh"
PYTHON_BIN="${PYTHON:-python3}"

[ -f "$REFINE_PY" ] || { echo "missing $REFINE_PY" >&2; exit 2; }
[ -f "$CANONICAL_TEST_SH" ] || { echo "missing $CANONICAL_TEST_SH" >&2; exit 2; }

# Load .env if API keys not already set
if [ -z "${OPENAI_API_KEY:-}" ] || [ -z "${ANTHROPIC_API_KEY:-}" ]; then
  if [ -f "$REPO_ROOT/.env" ]; then
    set -a; source "$REPO_ROOT/.env"; set +a
  fi
fi
: "${OPENAI_API_KEY:?OPENAI_API_KEY not set (env or .env)}"
: "${ANTHROPIC_API_KEY:?ANTHROPIC_API_KEY not set (env or .env)}"

command -v harbor >/dev/null || { echo "harbor not on PATH — pip install harbor" >&2; exit 2; }
docker info >/dev/null 2>&1 || { echo "docker not running" >&2; exit 2; }

mkdir -p "$WORK_DIR"
cp "$TASK_DIR/tests/rubric.json" "$WORK_DIR/rubric_original.json"

# Inject canonical test.sh
mkdir -p "$TASK_DIR/tests"
cp "$CANONICAL_TEST_SH" "$TASK_DIR/tests/test.sh"
chmod +x "$TASK_DIR/tests/test.sh"

PREV_RESULTS=""
PREV_DETAILS=""
FINAL_REWARD=""
STOPPED_REASON=""
ITER_HISTORY=()
IN_RANGE_BOOL="false"

run_eval() {
  local LABEL="$1"
  local LOG="$WORK_DIR/harbor_${LABEL}.log"
  echo ""
  echo "--- Harbor eval [iter=$LABEL] (this can take up to 2 hours) ---"
  rm -rf jobs/

  set +e
  harbor run -p "$TASK_DIR" -a claude-code -m claude-sonnet-4-6 \
    --env docker -y --debug 2>&1 | tee "$LOG"
  local HARBOR_EXIT=${PIPESTATUS[0]}
  set -e

  local REWARD
  REWARD=$(sed -nE 's/.*Mean: ([0-9.]+).*/\1/p' "$LOG" | tail -1 || echo "")

  local DETAILS
  DETAILS=$(find jobs/ -name 'reward_details.json' 2>/dev/null | sort | tail -1)
  if [ -n "$DETAILS" ] && [ -f "$DETAILS" ]; then
    cp "$DETAILS" "$WORK_DIR/reward_details_${LABEL}.json"
    PREV_DETAILS="$WORK_DIR/reward_details_${LABEL}.json"
  fi

  # Preserve verifier dirs so failed iterations don't lose their stdout/trace.
  local VDIR
  for VDIR in $(find jobs/ -type d -name 'verifier' 2>/dev/null | sort); do
    rm -rf "$WORK_DIR/verifier_${LABEL}"
    cp -r "$VDIR" "$WORK_DIR/verifier_${LABEL}"
  done

  local RESULTS=""
  local D
  for D in $(find jobs/ -type d -name 'results' 2>/dev/null | sort); do
    if [ -f "$D/report.md" ] || [ -d "$D/code" ] || [ -d "$D/figures" ]; then
      RESULTS="$D"
    fi
  done
  if [ -n "$RESULTS" ] && [ -d "$RESULTS" ]; then
    rm -rf "$WORK_DIR/results_${LABEL}"
    cp -r "$RESULTS" "$WORK_DIR/results_${LABEL}"
    PREV_RESULTS="$WORK_DIR/results_${LABEL}"
  fi

  FINAL_REWARD="$REWARD"
  IN_RANGE_BOOL="false"
  if [ -n "$REWARD" ]; then
    local IN_RANGE
    IN_RANGE=$("$PYTHON_BIN" -c "r=float('$REWARD'); print('1' if $TARGET_MIN <= r <= $TARGET_MAX else '0')" 2>/dev/null || echo "0")
    [ "$IN_RANGE" = "1" ] && IN_RANGE_BOOL="true"
  fi

  ITER_HISTORY+=("iter=$LABEL reward=${REWARD:-N/A} in_range=$IN_RANGE_BOOL harbor_exit=$HARBOR_EXIT")
  echo "iter=$LABEL → reward=${REWARD:-N/A} in_range=$IN_RANGE_BOOL"
}

echo "================ Baseline eval ================"
run_eval 0

if [ "$IN_RANGE_BOOL" = "true" ]; then
  STOPPED_REASON="baseline_in_band"
else
  for ITER in $(seq 1 "$MAX_ITER"); do
    echo ""
    echo "================ Iteration $ITER / $MAX_ITER ================"
    echo "--- Edit ---"
    REFINE_ARGS=("$TASK_DIR" --iteration "$ITER" --target-min "$TARGET_MIN" --target-max "$TARGET_MAX" --log "$WORK_DIR/refine_log.jsonl")
    [ -n "$PREV_RESULTS" ] && REFINE_ARGS+=(--prev-agent-output-dir "$PREV_RESULTS")
    [ -n "$PREV_DETAILS" ] && REFINE_ARGS+=(--prev-eval-json "$PREV_DETAILS")

    set +e
    "$PYTHON_BIN" "$REFINE_PY" "${REFINE_ARGS[@]}" \
      > "$WORK_DIR/edit_${ITER}.json" 2> "$WORK_DIR/edit_${ITER}.stderr"
    EDIT_EXIT=$?
    set -e
    if [ $EDIT_EXIT -ne 0 ]; then
      echo "refine.py failed:" >&2
      cat "$WORK_DIR/edit_${ITER}.stderr" >&2
      STOPPED_REASON="refine_failure_iter_${ITER}"
      break
    fi
    cp "$TASK_DIR/tests/rubric.json" "$WORK_DIR/rubric_after_iter_${ITER}.json"

    run_eval "$ITER"

    if [ "$IN_RANGE_BOOL" = "true" ]; then
      STOPPED_REASON="converged"
      break
    fi
  done
fi

[ -z "$STOPPED_REASON" ] && STOPPED_REASON="max_iter_reached"

echo ""
echo "================ Summary ================"
echo "task:           $TASK_DIR"
echo "stopped_reason: $STOPPED_REASON"
echo "final_reward:   ${FINAL_REWARD:-N/A}"
echo "target_band:    [$TARGET_MIN, $TARGET_MAX]"
echo "iter_history:"
for H in "${ITER_HISTORY[@]}"; do echo "  $H"; done
echo ""
echo "artifacts in $WORK_DIR"
diff -u "$WORK_DIR/rubric_original.json" "$TASK_DIR/tests/rubric.json" > "$WORK_DIR/final_diff.patch" || true
echo "final diff: $WORK_DIR/final_diff.patch ($(wc -l < "$WORK_DIR/final_diff.patch") lines)"
