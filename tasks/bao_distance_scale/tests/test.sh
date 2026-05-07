#!/usr/bin/env bash
set -uo pipefail

TASK_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RESULTS_DIR="${SCI_RESULTS_DIR:-/home/agent/results}"
LOG_ROOT="${LOG_ROOT:-/logs/verifier}"
TMP_DIR="${TMPDIR:-/tmp}/bao_verifier"
PYTHON_BIN="${PYTHON_BIN:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi
mkdir -p "$TMP_DIR"

run_checker() {
  local name="$1"
  shift
  local out="$TMP_DIR/${name}.json"
  local err="$TMP_DIR/${name}.stderr"
  if "$@" > "$out" 2> "$err"; then
    return 0
  fi
  "$PYTHON_BIN" - "$name" "$err" > "$out" <<'PY'
import json
import sys
from pathlib import Path

name = sys.argv[1]
err_path = Path(sys.argv[2])
error = err_path.read_text(errors="ignore") if err_path.exists() else ""
print(json.dumps({"score": 0.0, "mode": f"{name}_error", "error": error[-4000:]}, indent=2))
PY
  return 0
}

run_checker programmatic "$PYTHON_BIN" "$TASK_DIR/tests/check_programmatic.py" --results-dir "$RESULTS_DIR"
run_checker structural "$PYTHON_BIN" "$TASK_DIR/tests/check_structural.py" --results-dir "$RESULTS_DIR"
LLM_ARGS=(--results-dir "$RESULTS_DIR")
if [[ -n "${SCI_TRAJECTORY_PATH:-}" ]]; then
  LLM_ARGS+=(--trajectory-path "$SCI_TRAJECTORY_PATH")
fi
run_checker llm_judge "$PYTHON_BIN" "$TASK_DIR/tests/llm_judge.py" "${LLM_ARGS[@]}"

"$PYTHON_BIN" - "$TMP_DIR" "$LOG_ROOT" <<'PY'
import json
import sys
from pathlib import Path

tmp_dir = Path(sys.argv[1])
log_root = Path(sys.argv[2])

def load(name):
    path = tmp_dir / f"{name}.json"
    try:
        return json.loads(path.read_text())
    except Exception as exc:
        return {"score": 0.0, "mode": f"{name}_parse_error", "error": str(exc)}

programmatic = load("programmatic")
structural = load("structural")
llm = load("llm_judge")

programmatic_combined = 0.75 * float(programmatic["score"]) + 0.25 * float(structural["score"])
final_score = 0.30 * programmatic_combined + 0.70 * float(llm["score"])

details = {
    "programmatic": programmatic,
    "structural": structural,
    "llm_judge": llm,
    "programmatic_combined": programmatic_combined,
    "final_score": final_score,
}

reward_text = f"{final_score:.6f}\n"
details_text = json.dumps(details, indent=2, sort_keys=True) + "\n"

Path("reward.txt").write_text(reward_text)
Path("reward_details.json").write_text(details_text)

for verifier_dir in [log_root, Path("/logs/verifier")]:
    try:
        verifier_dir.mkdir(parents=True, exist_ok=True)
        (verifier_dir / "reward.txt").write_text(reward_text)
        (verifier_dir / "reward_details.json").write_text(details_text)
    except OSError:
        # Local smoke tests may not have permission to create /logs.
        pass

print(json.dumps(details, indent=2, sort_keys=True))
PY
