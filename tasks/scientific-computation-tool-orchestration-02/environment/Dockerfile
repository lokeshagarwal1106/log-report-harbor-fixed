FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglu1-mesa \
    libxrender1 \
    libxcursor1 \
    libxinerama1 \
    libxft2 \
    libxi6 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    anthropic==0.49.0 \
    numpy==1.26.4 \
    scipy==1.11.4 \
    gmsh==4.13.1 \
    meshio==5.3.5 \
    scikit-fem==11.0.0 \
    h5py==3.11.0

COPY data/ /home/agent/data/
WORKDIR /home/agent
CMD ["bash"]
