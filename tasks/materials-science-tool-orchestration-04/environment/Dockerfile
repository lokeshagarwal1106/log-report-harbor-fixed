FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    anthropic \
    numpy==1.24.* \
    pandas==2.0.* \
    scipy==1.11.* \
    matplotlib==3.7.* \
    pypdf \
    pdfplumber \
    ase==3.26.0 \
    spglib==2.6.0 \
    networkx==3.5

COPY data/ /home/agent/data/
