FROM python:3.11-slim

# Core scientific stack used by solve.py (matplotlib for the two required PNGs,
# numpy for any deterministic RNG / array work) and the test harness
# (anthropic SDK for the LLM judge, pytest for sanity). PyMuPDF is included
# so agents without native PDF input (e.g. the OpenAI Codex CLI agent) can
# extract text/tables from the three anchor papers mounted under data/ —
# without it, those agents have no path to the source content the task
# requires and abandon the deliverable.
RUN pip install --no-cache-dir \
    numpy==1.24.0 \
    scipy==1.11.0 \
    matplotlib==3.7.0 \
    pytest==7.4.0 \
    anthropic==0.49.0 \
    requests==2.31.0 \
    pymupdf==1.24.0

WORKDIR /home/agent

# The three anchor PDFs are mounted by harbor at /home/agent/data/ at run time.
# Pre-create the canonical results layout the prompt's Deliverables block expects.
RUN mkdir -p /home/agent/results/code /home/agent/results/figures
