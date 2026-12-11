#!/bin/bash
# Copy the recordings (and optionally the generated downloads) out of their Docker volume
# into ./backups, as a tar file. The database is backed up separately by the db-backup service.
#   scripts/backup-files.sh            # recordings only
#   scripts/backup-files.sh --exports  # recordings and generated downloads
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
stamp=$(date +%Y%m%d-%H%M%S)
folders=(recordings)
[ "${1:-}" = "--exports" ] && folders+=(exports)
docker compose run --rm --no-deps --user root --entrypoint tar \
  -v "$PWD/backups:/backups" backend -C /data -cf "/backups/files-$stamp.tar" "${folders[@]}"
echo "Written backups/files-$stamp.tar ($(du -h "backups/files-$stamp.tar" | cut -f1))"
echo "Restore: docker compose run --rm --no-deps --user root --entrypoint tar -v \"\$PWD/backups:/backups\" backend -C /data -xf /backups/files-$stamp.tar"
