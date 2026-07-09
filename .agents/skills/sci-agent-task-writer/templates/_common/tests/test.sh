#!/bin/bash
# Fault-tolerant verifier: ALWAYS writes reward.txt, even when a grader
# crashes (a crash scores 0, it does not abort grading).
# Weights: 0.30 programmatic + 0.70 judge.
# Literature Synthesis: use W_PROG=0.15 W_JUDGE=0.85 (structural-only programmatic).

W_PROG=0.30
W_JUDGE=0.70

mkdir -p /tmp/eval /logs/verifier

echo "=== Structural checks ==="
python3 /tests/check_structural.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/structural.json 2>&1 \
  || echo '{"score": 0.0, "error": "check_structural.py failed"}' > /tmp/eval/structural.json

echo "=== Programmatic checks ==="
python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --result-file /tmp/eval/programmatic.json 2>&1 \
  || echo '{"score": 0.0, "error": "check_programmatic.py failed"}' > /tmp/eval/programmatic.json

echo "=== LLM judge ==="
python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --result-file /tmp/eval/llm_judge.json 2>&1 \
  || echo '{"score_fraction": 0.0, "error": "llm_judge.py failed"}' > /tmp/eval/llm_judge.json

echo "=== Combine ==="
W_PROG=$W_PROG W_JUDGE=$W_JUDGE python3 - <<'EOF' || echo "0.0" > /logs/verifier/reward.txt
import json
import os
from pathlib import Path

w_prog = float(os.environ["W_PROG"])
w_judge = float(os.environ["W_JUDGE"])

structural = json.loads(Path("/tmp/eval/structural.json").read_text())
programmatic = json.loads(Path("/tmp/eval/programmatic.json").read_text())
judge = json.loads(Path("/tmp/eval/llm_judge.json").read_text())

# Programmatic component is gated by structural: an output that fails shape
# checks cannot earn value credit for keys that happen to match.
prog_score = float(structural.get("score", 0.0)) * float(programmatic.get("score", 0.0))
judge_score = float(judge.get("score_fraction", 0.0))
final = w_prog * prog_score + w_judge * judge_score

Path("/logs/verifier/reward.txt").write_text(str(round(final, 4)))
Path("/logs/verifier/reward_details.json").write_text(json.dumps({
    "final_reward": round(final, 4),
    "components": {
        "structural": structural,
        "programmatic": programmatic,
        "llm_judge": judge,
    },
    "weights": {"programmatic": w_prog, "llm_judge": w_judge},
}, indent=2))
print(f"Final reward: {final:.4f}")
EOF

echo "Reward: $(cat /logs/verifier/reward.txt)"
