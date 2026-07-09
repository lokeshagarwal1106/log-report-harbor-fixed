#!/usr/bin/env bash
# Thin wrapper for the deterministic oracle.
# Self-locating: cd into this script's own directory so `python solve.py`
# resolves correctly no matter what working directory the caller uses.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
cd "$HERE"
python solve.py
