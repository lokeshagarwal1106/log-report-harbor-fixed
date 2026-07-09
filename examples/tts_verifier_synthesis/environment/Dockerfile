FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends     build-essential git wget curl poppler-utils     && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir     numpy==1.24.4     pandas==2.0.3     scipy==1.11.4     matplotlib==3.7.3     scikit-learn==1.3.2     jupyter==1.0.0     anthropic==0.49.0

WORKDIR /home/agent
RUN mkdir -p /home/agent/data /home/agent/results/figures
COPY data/ /home/agent/data/
CMD ["bash"]
