FROM python:3.11-slim

# Scientific stack used by solve.py (matplotlib for the two PNGs, numpy) and the
# test harness (anthropic SDK for the LLM judge; Pillow for the figure-legibility
# check). PyMuPDF lets agents whose runtime lacks native PDF input extract text
# and tables from the three source papers mounted under /home/agent/data/.
RUN pip install --no-cache-dir \
    numpy==1.24.0 \
    scipy==1.11.0 \
    matplotlib==3.7.0 \
    pillow==10.2.0 \
    pytest==7.4.0 \
    anthropic==0.49.0 \
    requests==2.31.0 \
    pymupdf==1.24.0

WORKDIR /home/agent
COPY data/ /home/agent/data/

# The three bundled source PDFs are mounted by harbor at /home/agent/data/ at run time.
RUN mkdir -p /home/agent/results/code /home/agent/results/figures
