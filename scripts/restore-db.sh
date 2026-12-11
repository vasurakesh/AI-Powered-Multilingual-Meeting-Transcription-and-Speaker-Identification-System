#!/bin/bash
# Restore the database from a backup made by the db-backup service.
#   scripts/restore-db.sh backups/meetscribe-20261211-020000.dump
# The application is stopped during the restore and started again afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."
dump="${1:?Usage: scripts/restore-db.sh <backup .dump file>}"
[ -f "$dump" ] || { echo "No such file: $dump" >&2; exit 1; }
set -a; . ./.env; set +a

read -r -p "This replaces ALL data in database '$POSTGRES_DB' with $dump. Type RESTORE to continue: " answer
[ "$answer" = "RESTORE" ] || { echo "Cancelled."; exit 1; }

docker compose stop backend worker asr-worker beat nginx frontend
docker compose up -d db
until docker compose exec -T db pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; do sleep 2; done
docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner < "$dump"
docker compose up -d
echo "Restored $dump."
