FROM python:3.12-slim-bookworm

# MODELS_ROOT: the models volume (also where `download_models` puts the Minutes of Meeting model).
ENV PYTHONDONTWRITEBYTECODE=1 \
    MODELS_ROOT=/data/models \
    PYANNOTE_METRICS_ENABLED=0 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ffmpeg is used for audio conversion from Phase 2 onward; libpq for PostgreSQL tools.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system app && useradd --system --gid app --home /app app

WORKDIR /app
# PyTorch for Pyannote: CPU wheels by default (about 1/10 the size of the CUDA build).
# docker-compose.gpu.yml points TORCH_INDEX at the CUDA 12.6 wheels instead (they still support
# Pascal GPUs such as the Quadro P6000; PyTorch 2.15 and later have no CUDA 12.6 wheels).
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --index-url "$TORCH_INDEX" "torch>=2.8,<3" "torchaudio>=2.8,<3"

COPY requirements.txt .
RUN pip install -r requirements.txt

# GPU build (docker-compose.gpu.yml sets GPU=true): CUDA 12 libraries for CTranslate2 / Faster-Whisper.
ARG GPU=false
RUN if [ "$GPU" = "true" ]; then pip install "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*"; fi
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib

COPY . .
RUN chmod +x docker/entrypoint.sh \
    && mkdir -p /data/recordings /data/exports /data/models /app/staticfiles \
    && chown -R app:app /data /app

USER app
EXPOSE 8000
ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["web"]
