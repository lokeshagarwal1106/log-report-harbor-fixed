#!/bin/bash
# Orchestrator for DATASCI-CODE-2026-019 — DeepSeek MoE Evolution Synthesis.
#
# Pipeline:
#   1. tests/check_structural.py  — file existence, schema, word count, citation gates.
#   2. tests/check_programmatic.py — answer.json field-by-field tolerance + figure validity.
#   3. tests/llm_judge.py          — multimodal Claude Sonnet 4.6 rubric scoring.
#   4. Final reward = 0.30 * programmatic + 0.70 * llm_judge.
set -e

mkdir -p /tmp/eval

# Step 1 — Structural checks (folded into programmatic in the final combine step,
# matching .github/scripts/test.sh used by CI).
python3 /tests/check_structural.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/structural.json

# Step 2 — Programmatic numeric checks.
python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --tolerance 0.05 \
  --result-file /tmp/eval/programmatic.json

# Step 3 — LLM-as-judge rubric scoring (Claude Sonnet 4.6 multimodal).
python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json

# Step 4 — Combine into final reward.
mkdir -p /logs/verifier
python3 -c "
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())
structural = json.loads(Path('/tmp/eval/structural.json').read_text())

prog_score = 0.5 * prog['score'] + 0.5 * float(structural.get('score', 0.0))
final = 0.30 * prog_score + 0.70 * llm['score_fraction']

# Harbor reads reward.txt first (plain float); reward_details.json is for inspection.
Path('/logs/verifier/reward.txt').write_text(str(round(final, 4)))

details = {
    'final_reward': round(final, 4),
    'components': {
        'programmatic': {
            'weight': 0.30,
            'score': prog_score,
            'raw_numeric': prog['score'],
            'structural_fold': structural.get('score'),
        },
        'llm_judge':    {'weight': 0.70, 'score': llm['score_fraction']},
    },
    'structural_details':   structural,
    'programmatic_details': prog,
    'llm_judge_details':    llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))

print(f'Final reward: {final:.4f}')
print(f'  Structural (folded): {structural[\"score\"]:.2f}')
print(f'  Programmatic:        {prog_score:.2f} x 0.30 = {0.30 * prog_score:.3f}')
print(f'  LLM Judge:           {llm[\"score_fraction\"]:.2f} x 0.70 = {0.70 * llm[\"score_fraction\"]:.3f}')
"
