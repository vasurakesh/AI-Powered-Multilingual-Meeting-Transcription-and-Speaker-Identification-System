#!/usr/bin/env bash
# Install MeetScribe on a server WITHOUT internet access, from a bundle made by
# scripts/offline-bundle.sh. Run it from inside the bundle folder:
#
#   ./install.sh [install-folder]     (default: ./meetscribe)
#
# It loads the Docker images, unpacks the application, copies the AI models into the
# models volume and prepares .env. Nothing is downloaded. Re-running it upgrades an
# existing installation and keeps its .env, recordings and database.
set -euo pipefail

BUNDLE="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-meetscribe}"

for f in images.tar.gz meetscribe.tar.gz models; do
  [ -e "$BUNDLE/$f" ] || { echo "Missing $f in $BUNDLE: is this an offline bundle?" >&2; exit 1; }
done

echo "==> Loading Docker images"
docker load -i "$BUNDLE/images.tar.gz"

echo "==> Unpacking the application into $TARGET"
mkdir -p "$TARGET"
tar -xzf "$BUNDLE/meetscribe.tar.gz" -C "$TARGET"
cd "$TARGET"

echo "==> Copying AI models into the models volume"
docker volume create meetscribe_models >/dev/null
# Copied as root, then handed to the image's "app" user: some cache files are private (mode 600),
# some folders may be read-only, and owner ids from the online PC do not match this server.
# Root can read and write all of them, whatever an earlier, failed run left in the volume.
docker run --rm --network none --user 0 -v meetscribe_models:/data/models -v "$BUNDLE/models:/import:ro" \
  meetscribe-backend:latest sh -c 'cp -R /import/. /data/models/ && chown -R app:app /data/models && chmod -R u+rwX,go+rX /data/models'

if [ ! -f .env ]; then
  cp .env.example .env
  # Use the models (and, for a GPU bundle, the GPU settings) that are in the bundle.
  while IFS='=' read -r key value; do
    [ -z "$key" ] && continue
    if grep -q "^$key=" .env; then
      sed -i "s|^$key=.*|$key=$value|" .env
    else
      echo "$key=$value" >> .env
    fi
  done < "$BUNDLE/models.env"
  # Fresh random secrets, so the defaults are never used in production.
  secret() { head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 50; }
  sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(secret)|" .env
  sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(secret)|" .env
  sed -i "s|^HF_HUB_OFFLINE=.*|HF_HUB_OFFLINE=1|" .env
  CREATED=1
else
  CREATED=0
fi

echo
if [ "$CREATED" = "1" ]; then
  echo "Installed in $(pwd). Before the first start, edit .env:"
  echo "  - PUBLIC_HOSTNAME: the IP address or name users open (e.g. 192.168.1.20)"
  echo "  - DJANGO_ADMIN_USERNAME / DJANGO_ADMIN_PASSWORD: the first administrator"
else
  echo "Upgraded the installation in $(pwd); your .env was kept."
fi
if grep -q "^COMPOSE_FILE=.*gpu" .env; then
  echo "GPU mode is set in .env (COMPOSE_FILE). Check the GPU is visible to Docker first:"
  echo "  docker run --rm --gpus all --entrypoint nvidia-smi meetscribe-backend:gpu"
fi
echo "Then start it with:"
echo "  cd $(pwd) && docker compose up -d --no-build"
