FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    anthropic \
    numpy==2.2.* \
    scipy==1.15.* \
    pymatgen==2026.5.4 \
    pymatgen-core==2026.4.16 \
    pypdf \
    pdfplumber

COPY data/ /home/agent/data/
