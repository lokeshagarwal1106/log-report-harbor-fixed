FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git curl poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# llm_judge.py grades the rubric through the Anthropic SDK, so the anthropic
# package must be present in the verifier image.
RUN pip install --no-cache-dir \
    anthropic==0.49.0 \
    numpy==1.24.4 \
    scipy==1.11.4 \
    pytest==8.0.0

COPY data/ /home/agent/data/

WORKDIR /home/agent

CMD ["bash"]
