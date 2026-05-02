#!/bin/bash
set -e

# Create temp directory for intermediate results
mkdir -p /tmp/eval

# Step 1: Programmatic checks (30% weight)
python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --reference /tests/reference/ \
  --tolerance 0.05 \
  --result-file /tmp/eval/programmatic.json

# Step 2: LLM-as-judge using Claude Sonnet 4.6 (70% weight)
python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json

# Step 3: Combine into final reward.json
# Harbor expects reward.json to contain a single float (or {"reward": float}).
# Details go to a separate file for human inspection.
mkdir -p /logs/verifier
python3 -c "
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())

final = 0.30 * prog['score'] + 0.70 * llm['score_fraction']

# Harbor reads reward.txt first (plain float), reward.json second (must be dict)
Path('/logs/verifier/reward.txt').write_text(str(round(final, 4)))

# Detailed breakdown for inspection
details = {
    'final_reward': round(final, 4),
    'components': {
        'programmatic': {'weight': 0.30, 'score': prog['score']},
        'llm_judge': {'weight': 0.70, 'score': llm['score_fraction']},
    },
    'programmatic_details': prog,
    'llm_judge_details': llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))

print(f'Final reward: {final:.4f}')
print(f'  Programmatic: {prog["score"]:.2f} x 0.30 = {0.30 * prog["score"]:.3f}')
print(f'  LLM Judge:    {llm["score_fraction"]:.2f} x 0.70 = {0.70 * llm["score_fraction"]:.3f}')
"
