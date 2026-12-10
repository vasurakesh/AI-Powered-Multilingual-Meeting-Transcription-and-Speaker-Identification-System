import logging
from typing import Any

from .models import AuditLog

logger = logging.getLogger("audit")


def client_ip(request) -> str | None:
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record(
    request,
    action: str,
    *,
    user=None,
    target: Any = None,
    metadata: dict | None = None,
) -> AuditLog:
    """Write an audit entry. Never raises: auditing must not break the request."""
    actor = user if user is not None else getattr(request, "user", None)
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None
    target_type = target._meta.label_lower if target is not None else ""
    target_id = str(getattr(target, "pk", "")) if target is not None else ""
    try:
        entry = AuditLog.objects.create(
            user=actor,
            username=getattr(actor, "username", "") if actor else (metadata or {}).get("username", ""),
            action=action,
            target_type=target_type,
            target_id=target_id,
            ip_address=client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT", "")[:512] if request is not None else ""),
            metadata=metadata or {},
        )
    except Exception:  # pragma: no cover - defensive
        logger.exception("Failed to write audit log for action %s", action)
        return AuditLog(action=action)
    logger.info("action=%s user=%s target=%s:%s", action, entry.username or "-", target_type, target_id)
    return entry
