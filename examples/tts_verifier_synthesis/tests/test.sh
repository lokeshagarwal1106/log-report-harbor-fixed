#!/usr/bin/env bash
# Orchestrator — writes /logs/verifier/reward.txt with the final scalar score.
# Scoring (Literature Synthesis exception, matching task.toml [eval_config]):
#   final_score = 0.15 × programmatic + 0.85 × llm_judge
# Structural checks are folded into the programmatic score (50/50 split).
#
# Fault-tolerance: a 0.0 reward.txt is written upfront and an EXIT trap
# preserves it, so a killed verifier yields a real 0.0 reward instead of
# Harbor's RewardFileNotFoundError.

mkdir -p /tmp/eval /logs/verifier

# Diagnostic: confirm test.sh is actually being invoked and trace its lifecycle.
{
  echo "[test.sh] started $(date -u +%FT%TZ)"
  echo "[test.sh] pwd=$(pwd) uid=$(id -u) gid=$(id -g)"
  echo "[test.sh] /home/agent/results listing:"
  ls -la /home/agent/results/ 2>&1 || echo "  (missing)"
  echo "[test.sh] /tests listing:"
  ls -la /tests/ 2>&1 || echo "  (missing)"
  echo "[test.sh] which python3: $(command -v python3 || echo MISSING)"
  echo "[test.sh] ANTHROPIC_API_KEY set: $([ -n "${ANTHROPIC_API_KEY:-}" ] && echo yes || echo NO)"
} >> /logs/verifier/test-trace.log 2>&1

# Always leave behind a reward.txt even if a later line kills us
echo "0.0" > /logs/verifier/reward.txt
trap 'echo "[test.sh] exited $(date -u +%FT%TZ) rc=$?" >> /logs/verifier/test-trace.log' EXIT

# Helper: capture each substep's stdout+stderr into a per-step trace file so
# setup failures (argparse errors, missing files, import errors) are recoverable
# from artifacts instead of vanishing into Harbor's truncated console buffer.
SETUP_ERRORS=()

run_substep() {
  # $1 = label (used for the per-step trace + setup_errors)
  # $2 = result_file we expect the substep to write
  # $3 = fallback JSON to emit if the substep failed entirely
  # remaining args = the command to run
  local LABEL="$1" RESULT_FILE="$2" FALLBACK="$3"
  shift 3
  local TRACE="/logs/verifier/${LABEL}.log"

  if [ ! -f "$1" ]; then
    local MSG="$LABEL: script not found at $1"
    echo "::error::$MSG"
    echo "$MSG" | tee "$TRACE"
    echo "$FALLBACK" > "$RESULT_FILE"
    SETUP_ERRORS+=("$MSG")
    return 0
  fi

  python3 "$@" >"$TRACE" 2>&1
  local RC=$?
  cat "$TRACE"

  if [ $RC -ne 0 ]; then
    local MSG="$LABEL exited $RC — see $TRACE"
    echo "::error::$MSG"
    echo "$FALLBACK" > "$RESULT_FILE"
    SETUP_ERRORS+=("$MSG")
    return 0
  fi

  if [ ! -s "$RESULT_FILE" ]; then
    local MSG="$LABEL produced no result file at $RESULT_FILE"
    echo "::error::$MSG"
    echo "$FALLBACK" > "$RESULT_FILE"
    SETUP_ERRORS+=("$MSG")
    return 0
  fi
}

# Step 1: Programmatic numerical checks
echo "=== Programmatic checks ==="
run_substep "check_programmatic" /tmp/eval/programmatic.json \
  '{"score": 0.0, "error": "check_programmatic.py failed"}' \
  /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/programmatic.json

# Step 2: Structural checks (folded into programmatic 50/50)
echo "=== Structural checks ==="
run_substep "check_structural" /tmp/eval/structural.json \
  '{"score": 0.0, "error": "check_structural.py failed"}' \
  /tests/check_structural.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/structural.json

# Step 3: LLM-as-judge
echo "=== LLM judge ==="
run_substep "llm_judge" /tmp/eval/llm_judge.json \
  '{"score_fraction": 0.0, "error": "llm_judge.py failed"}' \
  /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json

# Export setup errors as JSON for the aggregation step.
{
  printf '['
  FIRST=1
  for E in ${SETUP_ERRORS[@]+"${SETUP_ERRORS[@]}"}; do
    if [ "$FIRST" -eq 1 ]; then FIRST=0; else printf ','; fi
    printf '%s' "$E" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()), end="")'
  done
  printf ']'
} > /tmp/eval/setup_errors.json

# Step 4: aggregate
# NB: this MUST use `if ! python3 - <<'PY' ... PY then ... fi` shape rather
# than `python3 - <<'PY' 2>&1 || { ... }`. The latter is a bash parse error
# because the heredoc body swallows the `}` of the brace group — the script
# never starts, the upfront 0.0 reward.txt is the only thing Harbor ever sees,
# and every task silently scores 0.000 regardless of agent quality.
echo "=== Computing final reward ==="
if ! python3 - <<'PY' 2>&1
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
struct = json.loads(Path('/tmp/eval/structural.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())
setup_errors = []
se_path = Path('/tmp/eval/setup_errors.json')
if se_path.is_file():
    try:
        setup_errors = json.loads(se_path.read_text() or '[]')
    except Exception:
        setup_errors = []
# If setup_errors.json was missing (e.g., older test.sh on a task that
# hasn't been resynced), fall back to the per-component error keys so
# downstream tooling can still distinguish setup failures from real 0.0s.
if not se_path.is_file():
    for label, blob in (('programmatic', prog), ('structural', struct), ('llm_judge', llm)):
        err = blob.get('error') if isinstance(blob, dict) else None
        if err:
            setup_errors.append(f"{label}: {err}")

prog_score = float(prog.get('score', 0.0))
struct_score = float(struct.get('score', 0.0))
llm_score = float(llm.get('score_fraction', 0.0))

# Structural folds into programmatic per guideline File 04 §8.2.
# Literature Synthesis weights (task.toml [eval_config]): 0.15 / 0.85.
programmatic = 0.5 * prog_score + 0.5 * struct_score
final = 0.15 * programmatic + 0.85 * llm_score

Path('/logs/verifier/reward.txt').write_text(str(round(final, 4)))

details = {
    'final_reward': round(final, 4),
    'setup_errors': setup_errors,
    'components': {
        # Alias the AutoQC bot expects (workflow reads components.programmatic.score).
        'programmatic': {
            'weight': 0.15,
            'score': round(programmatic, 4),
        },
        'programmatic_bundle': {
            'weight': 0.15,
            'combined_score': round(programmatic, 4),
            'numerical_score': prog_score,
            'structural_score': struct_score,
        },
        'llm_judge': {'weight': 0.85, 'score': llm_score},
    },
    'programmatic_details': prog,
    'structural_details': struct,
    'llm_judge_details': llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))
print(f"Final reward: {final:.4f}")
print(f"  programmatic (num+struct): {programmatic:.4f} × 0.15 = {0.15 * programmatic:.4f}")
print(f"  llm_judge:                 {llm_score:.4f} × 0.85 = {0.85 * llm_score:.4f}")
if setup_errors:
    print("\n::warning::Verifier setup errors detected — final reward may not reflect agent quality:")
    for err in setup_errors:
        print(f"  - {err}")
PY
then
  echo "::error::aggregation step failed, leaving reward.txt at 0.0"
fi

echo "=== Verifier complete ==="
echo "Reward file: $(cat /logs/verifier/reward.txt)"
