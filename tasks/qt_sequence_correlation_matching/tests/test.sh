#!/usr/bin/env bash
# Orchestrator — writes /logs/verifier/reward.txt with the final scalar score.
# Scoring (per scicode-agentic guideline File 04 §8.4 + File 06 §3):
#   final_score = 0.30 × programmatic + 0.70 × llm_judge
# Structural checks are folded into the programmatic score (50/50 split).

set -e

mkdir -p /tmp/eval /logs/verifier

python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/programmatic.json

python3 /tests/check_structural.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/structural.json

python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json

python3 - <<'PY'
import json
from pathlib import Path

prog = json.loads(Path('/tmp/eval/programmatic.json').read_text())
struct = json.loads(Path('/tmp/eval/structural.json').read_text())
llm = json.loads(Path('/tmp/eval/llm_judge.json').read_text())

# Structural folds into programmatic per guideline File 04 §8.2.
programmatic = 0.5 * prog['score'] + 0.5 * struct['score']
final = 0.30 * programmatic + 0.70 * llm['score_fraction']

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
            'numerical_score': prog['score'],
            'structural_score': struct['score'],
        },
        'llm_judge': {'weight': 0.70, 'score': llm['score_fraction']},
    },
    'programmatic_details': prog,
    'structural_details': struct,
    'llm_judge_details': llm,
}
Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2))
print(f"Final reward: {final:.4f}")
print(f"  programmatic (num+struct): {programmatic:.4f} × 0.30 = {0.30 * programmatic:.4f}")
print(f"  llm_judge:                 {llm['score_fraction']:.4f} × 0.70 = {0.70 * llm['score_fraction']:.4f}")
PY
