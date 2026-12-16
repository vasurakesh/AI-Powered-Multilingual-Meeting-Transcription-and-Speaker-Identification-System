"""Read-only system overview for administrators (spec page 12, "System Configuration")."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from django.conf import settings

from .health import check_database, check_redis

logger = logging.getLogger(__name__)


def _disk(path: Path) -> dict | None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {
        "path": str(path),
        "total_gb": round(usage.total / 1e9, 1),
        "free_gb": round(usage.free / 1e9, 1),
        "used_percent": round(100 * usage.used / usage.total, 1) if usage.total else None,
    }


def _workers() -> list[dict]:
    """Celery workers that answer within a second, with the queues they serve."""
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return []
    from config.celery import app

    try:
        queues = app.control.inspect(timeout=1.0).active_queues() or {}
    except Exception as exc:  # broker down: reported as no workers
        logger.warning("Could not reach Celery workers: %s", exc)
        return []
    return [{"name": name, "queues": sorted(q["name"] for q in qs)} for name, qs in sorted(queues.items())]


def _waiting_tasks() -> dict[str, int] | None:
    if not settings.REDIS_URL or not settings.CELERY_BROKER_URL.startswith("redis"):
        return None
    import redis

    try:
        client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2)
        queues = dict.fromkeys(["default", "asr", settings.REFINE_QUEUE])
        return {queue: int(client.llen(queue)) for queue in queues}
    except Exception:
        return None


def _models() -> list[dict]:
    from apps.transcription import model_check

    try:
        return model_check.status()
    except Exception as exc:  # the page must load even if the check itself breaks
        logger.warning("Model check failed: %s", exc)
        return []


def overview() -> dict:
    db_ok, _ = check_database()
    redis_ok, _ = check_redis()
    return {
        "services": {
            "database": db_ok,
            "redis": redis_ok,
            "workers": _workers(),
            "waiting_tasks": _waiting_tasks(),
        },
        "speech": {
            "enabled": settings.ASR_ENABLED,
            "live_model": settings.WHISPER_MODEL,
            "final_model": settings.REFINE_WHISPER_MODEL or settings.WHISPER_MODEL,
            "final_queue": settings.REFINE_QUEUE,
            "compute_type": settings.WHISPER_COMPUTE_TYPE
            or ("automatic (float16; int8_float32 on Pascal GPUs)" if settings.AI_DEVICE == "cuda" else "int8"),
            "device": settings.AI_DEVICE,
            "languages": list(settings.ASR_LANGUAGES),
            "beam_size": settings.WHISPER_BEAM_SIZE,
            "offline": os.environ.get("HF_HUB_OFFLINE", "0") == "1",
        },
        "speakers": {
            "enabled": settings.DIARIZATION_ENABLED,
            "embedding_model": settings.DIARIZATION_EMBEDDING_MODEL,
            "default_max_speakers": settings.MEETING_DEFAULT_MAX_SPEAKERS,
        },
        "refinement": {
            "enabled": settings.REFINE_ENABLED,
            "retranscribe": settings.REFINE_TRANSCRIBE,
            "remove_fillers": settings.TRANSCRIPT_REMOVE_FILLERS,
        },
        "retention": {
            "recordings_days": settings.RETENTION_AUDIO_DAYS,
            "meetings_days": settings.RETENTION_MEETING_DAYS,
            "downloads_days": settings.RETENTION_EXPORT_DAYS,
            "download_link_seconds": settings.EXPORT_LINK_SECONDS,
        },
        "models": _models(),
        "storage": {
            "recordings": _disk(Path(settings.RECORDINGS_ROOT)),
            "exports": _disk(Path(settings.EXPORTS_ROOT)),
            "models": _disk(Path(settings.MODELS_ROOT)),
        },
    }
