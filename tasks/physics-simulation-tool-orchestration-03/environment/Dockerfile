FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    anthropic==0.49.0 \
    numpy==1.26.4 \
    scipy==1.11.4 \
    librosa==0.10.2.post1 \
    networkx==3.2.1 \
    pandas==2.2.2 \
    soundfile==0.12.1

COPY data/ /home/agent/data/
WORKDIR /home/agent
CMD ["bash"]
