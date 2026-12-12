#!/bin/sh
# Runs inside the `db-backup` service (postgres image): a pg_dump of the database every
# BACKUP_INTERVAL_HOURS, kept for BACKUP_KEEP_DAYS, written to ./backups on the host.
# Restore with: scripts/restore-db.sh backups/meetscribe-YYYYMMDD-HHMMSS.dump
set -eu
: "${BACKUP_INTERVAL_HOURS:=24}"
: "${BACKUP_KEEP_DAYS:=14}"
export PGPASSWORD="$POSTGRES_PASSWORD"
mkdir -p /backups

until pg_isready -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; do sleep 5; done
while true; do
  stamp=$(date +%Y%m%d-%H%M%S)
  target="/backups/meetscribe-$stamp.dump"
  if pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --file="$target.part"; then
    mv "$target.part" "$target"
    echo "$(date -Iseconds) backup written: $(basename "$target") ($(du -h "$target" | cut -f1))"
  else
    rm -f "$target.part"
    echo "$(date -Iseconds) BACKUP FAILED" >&2
  fi
  find /backups -name 'meetscribe-*.dump' -mtime +"$BACKUP_KEEP_DAYS" -print -delete
  sleep $((BACKUP_INTERVAL_HOURS * 3600))
done
