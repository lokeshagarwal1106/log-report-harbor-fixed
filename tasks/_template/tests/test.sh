#!/usr/bin/env bash
# Orchestrator — writes /logs/verifier/reward.txt with the final scalar score.
# Scoring (per scicode-agentic guideline File 04 §8.4 + File 06 §3):
#   final_score = 0.30 × programmatic + 0.70 × llm_judge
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

# Step 1: Programmatic numerical checks
echo "=== Programmatic checks ==="
if python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/programmatic.json; then
  echo "Programmatic checks completed"
else
  echo "WARNING: check_programmatic.py failed (exit $?), defaulting to 0"
  echo '{"score": 0.0, "error": "check_programmatic.py failed"}' > /tmp/eval/programmatic.json
fi

# Step 2: Structural checks (folded into programmatic 50/50)
echo "=== Structural checks ==="
if python3 /tests/check_structural.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/structural.json; then
  echo "Structural checks completed"
else
  echo "WARNING: check_structural.py failed (exit $?), defaulting to 0"
  echo '{"score": 0.0, "error": "check_structural.py failed"}' > /tmp/eval/structural.json
fi

# Step 3: LLM-as-judge
echo "=== LLM judge ==="
if python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json; then
  echo "LLM judge completed"
else
  echo "WARNING: llm_judge.py failed (exit $?), defaulting to 0"
  echo '{"score_fraction": 0.0, "error": "llm_judge.py failed"}' > /tmp/eval/llm_judge.json
fi

# Step 4: aggregate
echo "=== Computing final reward ==="
python3 - <<'PY' 2>&1 || {
  echo "WARNING: aggregation failed, leaving reward.txt at 0.0"
  exit 0
}
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
struct = json.loads(Path('/tmp/eval/structural.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())

prog_score = float(prog.get('score', 0.0))
struct_score = float(struct.get('score', 0.0))
llm_score = float(llm.get('score_fraction', 0.0))

# Structural folds into programmatic per guideline File 04 §8.2.
programmatic = 0.5 * prog_score + 0.5 * struct_score
final = 0.30 * programmatic + 0.70 * llm_score

Path('/logs/verifier/reward.txt').write_text(str(round(final, 4)))

details = {
    'final_reward': round(final, 4),
    'components': {
        # Alias the AutoQC bot expects (workflow reads components.programmatic.score).
        'programmatic': {
            'weight': 0.30,
            'score': round(programmatic, 4),
        },
        'programmatic_bundle': {
            'weight': 0.30,
            'combined_score': round(programmatic, 4),
            'numerical_score': prog_score,
            'structural_score': struct_score,
        },
        'llm_judge': {'weight': 0.70, 'score': llm_score},
    },
    'programmatic_details': prog,
    'structural_details': struct,
    'llm_judge_details': llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))
print(f"Final reward: {final:.4f}")
print(f"  programmatic (num+struct): {programmatic:.4f} × 0.30 = {0.30 * programmatic:.4f}")
print(f"  llm_judge:                 {llm_score:.4f} × 0.70 = {0.70 * llm_score:.4f}")
PY

echo "=== Verifier complete ==="
echo "Reward file: $(cat /logs/verifier/reward.txt)"
