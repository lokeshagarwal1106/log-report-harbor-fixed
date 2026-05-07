FROM python:3.11-slim

RUN pip install --no-cache-dir \
    numpy==1.24.4 \
    matplotlib==3.7.3 \
    pytest==7.4.0 \
    anthropic==0.49.0 \
    pymupdf==1.24.0

WORKDIR /home/agent

RUN mkdir -p /home/agent/results/code \
             /home/agent/results/figures \
             /home/agent/results/tests \
             /home/agent/data \
             /logs/verifier

CMD ["bash"]
