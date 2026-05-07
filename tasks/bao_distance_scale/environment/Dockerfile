FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    curl \
    wget \
    tmux \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    numpy==1.24.4 \
    pandas==2.0.3 \
    scipy==1.11.4 \
    matplotlib==3.7.3 \
    scikit-learn==1.3.2 \
    anthropic==0.49.0

WORKDIR /home/agent
COPY data/ /home/agent/data/
RUN mkdir -p /home/agent/results/code /home/agent/results/figures
CMD ["bash"]
