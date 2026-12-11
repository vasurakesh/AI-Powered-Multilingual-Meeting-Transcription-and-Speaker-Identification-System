#!/bin/sh
# Container entrypoint. The first argument selects the role:
#   web     - run migrations, collect static files, create the first admin, serve ASGI
#   worker  - Celery worker
#   beat    - Celery beat scheduler
#   *       - run the given command as-is (e.g. "python manage.py shell")
set -e

case "$1" in
  web)
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput --verbosity 0
    python manage.py ensure_admin
    exec uvicorn config.asgi:application \
      --host 0.0.0.0 --port 8000 \
      --workers "${WEB_CONCURRENCY:-2}" \
      --proxy-headers --forwarded-allow-ips '*' \
      --ws-ping-interval 20 --ws-ping-timeout 20
    ;;
  worker)
    case "${CELERY_QUEUES:-default}" in
      *asr*)
        # Fetch the Whisper and speaker models into the models volume on first start (skipped if already there).
        if [ "${ASR_ENABLED:-true}" != "false" ]; then
          python manage.py download_models || echo "Model download failed; transcription will retry when a task runs."
        fi
        ;;
    esac
    exec celery -A config worker \
      --loglevel "${LOG_LEVEL:-INFO}" \
      --concurrency "${CELERY_CONCURRENCY:-2}" \
      --queues "${CELERY_QUEUES:-default}"
    ;;
  beat)
    exec celery -A config beat --loglevel "${LOG_LEVEL:-INFO}" --schedule /tmp/celerybeat-schedule
    ;;
  *)
    exec "$@"
    ;;
esac
