#!/bin/bash
# Fault-tolerant verifier script: ALWAYS writes reward.txt even if checks fail.
# Harbor will report RewardFileNotFoundError if this file is missing.

mkdir -p /tmp/eval /logs/verifier

PROG_OK=false
LLM_OK=false

# Step 1: Programmatic checks (30% weight)
echo "=== Programmatic checks ==="
if python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --reference /tests/reference/ \
  --tolerance 0.05 \
  --result-file /tmp/eval/programmatic.json 2>&1; then
  PROG_OK=true
  echo "Programmatic checks completed successfully"
else
  echo "WARNING: Programmatic checks failed (exit $?), defaulting to score 0"
  echo '{"score": 0.0, "error": "check_programmatic.py failed"}' > /tmp/eval/programmatic.json
fi

# Step 2: LLM-as-judge using Claude Sonnet 4.6 (70% weight)
echo "=== LLM judge ==="
if python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json 2>&1; then
  LLM_OK=true
  echo "LLM judge completed successfully"
else
  echo "WARNING: LLM judge failed (exit $?), defaulting to score 0"
  echo '{"score_fraction": 0.0, "error": "llm_judge.py failed"}' > /tmp/eval/llm_judge.json
fi

# Step 3: Combine into final reward
# Harbor expects reward.txt (plain float) or reward.json (dict)
echo "=== Computing final reward ==="
python3 -c "
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())

prog_score = float(prog.get('score', 0.0))
llm_score = float(llm.get('score_fraction', 0.0))
final = 0.30 * prog_score + 0.70 * llm_score

# Harbor reads reward.txt first (plain float), reward.json second (must be dict)
Path('/logs/verifier/reward.txt').write_text(str(round(final, 4)))

# Detailed breakdown for inspection
details = {
    'final_reward': round(final, 4),
    'components': {
        'programmatic': {'weight': 0.30, 'score': prog_score},
        'llm_judge': {'weight': 0.70, 'score': llm_score},
    },
    'programmatic_details': prog,
    'llm_judge_details': llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))

print(f'Final reward: {final:.4f}')
print(f'  Programmatic: {prog_score:.2f} x 0.30 = {0.30 * prog_score:.3f}')
print(f'  LLM Judge:    {llm_score:.2f} x 0.70 = {0.70 * llm_score:.3f}')
" 2>&1 || {
  echo "WARNING: Score computation failed, writing 0.0"
  echo "0.0" > /logs/verifier/reward.txt
}

echo "=== Verifier complete ==="
echo "Reward file: $(cat /logs/verifier/reward.txt)"
