import logging

import redis
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)


def check_database() -> tuple[bool, str]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True, "ok"
    except Exception as exc:  # pragma: no cover - depends on infra
        logger.warning("Database health check failed: %s", exc)
        return False, "unavailable"


def check_redis() -> tuple[bool, str]:
    if not settings.REDIS_URL:
        return True, "not configured"
    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return True, "ok"
    except Exception as exc:  # pragma: no cover - depends on infra
        logger.warning("Redis health check failed: %s", exc)
        return False, "unavailable"
