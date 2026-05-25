#!/usr/bin/env bash
set -euo pipefail

# Run the reference solution (generates report.md, answer.json, figures, code copy).
python "$(dirname "$0")/solve.py"
