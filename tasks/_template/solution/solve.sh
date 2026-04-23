#!/bin/bash
set -e

cd /home/agent

# Run the reference solution (fetches matrix, generates all outputs)
python3 /solution/solve.py
