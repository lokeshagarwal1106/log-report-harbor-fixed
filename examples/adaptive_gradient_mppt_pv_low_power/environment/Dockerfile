FROM python:3.11-slim

# poppler-utils provides pdftotext for reading the mounted anchor paper.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git curl poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# llm_judge.py grades the rubric through the Anthropic SDK, so the anthropic
# package must be present in the verifier image. The scientific stack covers
# everything solution/solve.py and the expected agent workflow import.
RUN pip install --no-cache-dir \
    anthropic==0.49.0 \
    numpy==1.26.4 \
    pandas==2.2.2 \
    scipy==1.13.1 \
    matplotlib==3.8.4 \
    pytest==8.0.0

COPY data/ /home/agent/data/

WORKDIR /home/agent

CMD ["bash"]
