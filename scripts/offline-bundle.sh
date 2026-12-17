#!/usr/bin/env bash
# Build an offline installation bundle on a machine WITH internet access.
#
# The bundle holds everything the offline server needs: the Docker images (application,
# PostgreSQL, Redis, nginx), the AI models (Whisper and the speaker-embedding model) and the
# application files (compose files, .env.example, README). Copy the folder to the offline
# server (USB disk, internal file share) and run ./install.sh there.
#
# Usage:  scripts/offline-bundle.sh [output-folder]
# Environment:
#   WHISPER_MODEL=medium          Whisper model for live transcription (default: medium)
#   REFINE_WHISPER_MODEL=         optional second model for the final pass, e.g. large-v3
#   EXTRA_WHISPER_MODELS="small"  more models to include, space separated
#   MINUTES_MODEL=Qwen/Qwen3-4B-Instruct-2507
#                                 language model for Generate MoM (converted for CTranslate2, about
#                                 4 GB; converting it needs about 16 GB of RAM). MINUTES_MODEL=none leaves it out.
#   GPU=1                         build the NVIDIA GPU variant (docker-compose.gpu.yml)
#   GPUS=2                        with GPU=1: the server has two GPUs, one for live transcription
#                                 and one for the final pass
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mkdir -p "${1:-meetscribe-offline}" && cd "${1:-meetscribe-offline}" && pwd)"
WHISPER_MODEL="${WHISPER_MODEL:-medium}"
REFINE_WHISPER_MODEL="${REFINE_WHISPER_MODEL:-}"
EXTRA_WHISPER_MODELS="${EXTRA_WHISPER_MODELS:-}"
MINUTES_MODEL="${MINUTES_MODEL:-Qwen/Qwen3-4B-Instruct-2507}"

cd "$ROOT"
COMPOSE=(docker compose -f docker-compose.yml)
if [ "${GPU:-0}" = "1" ]; then
  COMPOSE+=(-f docker-compose.gpu.yml)
fi

# Compose needs a .env to read the file; the real one is written on the server.
CREATED_ENV=0
if [ ! -f .env ]; then
  cp .env.example .env
  CREATED_ENV=1
fi
cleanup() { if [ "$CREATED_ENV" = "1" ]; then rm -f .env; fi; }
trap cleanup EXIT

echo "==> Building application images"
"${COMPOSE[@]}" build
echo "==> Pulling PostgreSQL and Redis"
"${COMPOSE[@]}" pull db redis

echo "==> Downloading AI models into $OUT/models"
mkdir -p "$OUT/models"
chmod 777 "$OUT/models"  # written by the image's unprivileged user
MODEL_ARGS=(--model "$WHISPER_MODEL")
[ -n "$REFINE_WHISPER_MODEL" ] && MODEL_ARGS+=(--model "$REFINE_WHISPER_MODEL")
for m in $EXTRA_WHISPER_MODELS; do MODEL_ARGS+=(--model "$m"); done
if [ "$MINUTES_MODEL" = "none" ]; then
  MODEL_ARGS+=(--skip-minutes)
else
  MODEL_ARGS+=(--minutes-model "$MINUTES_MODEL")
fi
docker run --rm \
  -e DJANGO_DEBUG=1 -e HF_HUB_OFFLINE=0 -e HF_HOME=/data/models/huggingface -e MODELS_ROOT=/data/models \
  -v "$OUT/models:/data/models" \
  meetscribe-backend:latest python manage.py download_models "${MODEL_ARGS[@]}"
# Hugging Face writes some cache files as private (mode 600). Make the whole folder readable, so
# it can be archived and copied by any user on the server.
docker run --rm --user 0 -v "$OUT/models:/data/models" --entrypoint chmod meetscribe-backend:latest -R a+rX /data/models
# Check the bundle works without the internet, exactly as the server will use it.
docker run --rm --network none \
  -e DJANGO_DEBUG=1 -e HF_HUB_OFFLINE=1 -e HF_HOME=/data/models/huggingface -e MODELS_ROOT=/data/models \
  -v "$OUT/models:/data/models:ro" \
  meetscribe-backend:latest python manage.py download_models "${MODEL_ARGS[@]}"

echo "==> Saving Docker images (this takes a few minutes)"
IMAGES=(meetscribe-backend:latest meetscribe-frontend:latest meetscribe-nginx:latest postgres:16-alpine redis:7-alpine)
if [ "${GPU:-0}" = "1" ]; then
  IMAGES+=(meetscribe-backend:gpu)
fi
docker save "${IMAGES[@]}" | gzip -1 > "$OUT/images.tar.gz"

echo "==> Copying application files"
if git rev-parse --git-dir >/dev/null 2>&1; then
  git archive --format=tar.gz -o "$OUT/meetscribe.tar.gz" HEAD
else
  tar --exclude=node_modules --exclude=.git --exclude=.env -czf "$OUT/meetscribe.tar.gz" .
fi
cp scripts/offline-install.sh "$OUT/install.sh"
chmod +x "$OUT/install.sh"
cat > "$OUT/models.env" <<ENV
WHISPER_MODEL=$WHISPER_MODEL
REFINE_WHISPER_MODEL=$REFINE_WHISPER_MODEL
ENV
if [ "$MINUTES_MODEL" = "none" ]; then
  echo "MINUTES_AI_ENABLED=false" >> "$OUT/models.env"
else
  echo "MINUTES_MODEL=$MINUTES_MODEL" >> "$OUT/models.env"
fi
if [ "${GPU:-0}" = "1" ]; then
  echo "COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml" >> "$OUT/models.env"
  if [ "${GPUS:-1}" -ge 2 ]; then
    printf 'COMPOSE_PROFILES=second-gpu\nREFINE_QUEUE=refine\n' >> "$OUT/models.env"
  fi
fi

echo
echo "Bundle ready in $OUT ($(du -sh "$OUT" | cut -f1))."
echo "Copy the whole folder to the offline server and run ./install.sh there."
