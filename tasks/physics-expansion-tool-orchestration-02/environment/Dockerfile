FROM python:3.11-slim

# Common source-reading stack for every agent harness. Codex needs a local PDF
# extractor, Claude Code's Read tool uses pdftoppm, and Gemini can use these as a
# deterministic fallback to its native document path.
RUN apt-get update && apt-get install -y --no-install-recommends \
    lammps \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# anthropic is REQUIRED: the LLM judge (tests/llm_judge.py) runs inside this
# image at grade time. Keep it. The base image must stay on the QC allowlist
# (base_images in qceval's projects/scicode/manifest.toml; currently
# python:3.11-slim only).
RUN pip install --no-cache-dir \
    anthropic \
    numpy==1.24.* \
    pandas==2.0.* \
    scipy==1.11.* \
    networkx==3.2.* \
    freud-analysis==3.4.* \
    matplotlib==3.7.* \
    pypdf \
    pdfplumber

# Add only other packages this task actually needs. Everything solve.py and the
# expected agent workflow import must be installable here; the agent and the
# grader share this image.

# Required: Harbor does not mount task files, so data reaches the agent only
# via the image. Delete only if the task has no input files.
COPY data/ /home/agent/data/
