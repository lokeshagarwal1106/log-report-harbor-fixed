#!/usr/bin/env bash
# Canonical reference-solution runner. Do not hard-code paths to solve.py.
#
# The QC/prod harness invokes this as:  cd /home/agent && bash solution/solve.sh
# with the solution mounted at /home/agent/solution, the agent's input data
# (read-only) at /home/agent/data, and a writable output dir at /home/agent/results.
# `$(dirname "$0")` makes this work regardless of where solution/ is mounted.
#
# solve.py must write every deliverable (answer.json, report.md, any design.md,
# figures/, code/) INTO the results dir passed as $1 — never beside itself.
# Populate the committed solution/ by running:  bash solution/solve.sh solution
set -euo pipefail

# Keep Python bytecode and any numba (@njit(cache=True)) compiled cache out of the
# read-restricted mounted solution dir; write them to a writable temp dir instead.
# Without this, cache writes to solution/__pycache__ fail the determinism runner.
export PYTHONDONTWRITEBYTECODE=1
export NUMBA_CACHE_DIR="${TMPDIR:-/tmp}/numba_cache"

HERE="$(cd "$(dirname "$0")" && pwd)"
RESULTS="${1:-/home/agent/results}"
mkdir -p "$RESULTS"
python3 "$HERE/solve.py" "$RESULTS"
