#!/usr/bin/env bash
set -euo pipefail

if [[ -f /solution/solve.py ]]; then
  cd /home/agent
  python3 /solution/solve.py
else
  cd "$(dirname "$0")"
  python3 solve.py
fi
