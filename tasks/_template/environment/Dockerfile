FROM python:3.11-slim

RUN pip install --no-cache-dir \
    numpy==1.24.0 \
    scipy==1.11.0 \
    matplotlib==3.7.0 \
    pytest==7.4.0 \
    anthropic==0.49.0 \
    requests==2.31.0

WORKDIR /home/agent

# No starter code or data files — agent must fetch everything from the internet
RUN mkdir -p /home/agent/results/code /home/agent/results/figures
