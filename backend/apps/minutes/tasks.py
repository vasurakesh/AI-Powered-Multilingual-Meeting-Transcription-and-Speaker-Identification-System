import logging

from celery import shared_task
from django.conf import settings

from apps.recordings.services import broadcast

from . import llm, services
from .models import MeetingMinutes, MinutesStatus

logger = logging.getLogger(__name__)


def _push(minutes: MeetingMinutes) -> None:
    from .serializers import MinutesStatusSerializer

    broadcast(minutes.meeting, "minutes.updated", {"minutes": MinutesStatusSerializer(minutes).data})


@shared_task(name="minutes.generate_minutes", acks_late=True)
def generate_minutes_task(minutes_id: int) -> str:
    """
    Make the Minutes of Meeting with the local language model. Routed to MINUTES_QUEUE (by default
    the queue of the post-meeting pass, so it runs on the GPU worker that does final transcription).
    """
    minutes = MeetingMinutes.objects.select_related("meeting").filter(pk=minutes_id).first()
    if minutes is None or minutes.status != MinutesStatus.GENERATING:
        return "skipped"
    try:
        services.generate(minutes, on_progress=_push)
    except Exception as exc:  # report, never crash the worker
        logger.exception("Minutes for meeting %s failed", minutes.meeting.meeting_id)
        services.fail(minutes, exc)
    finally:
        if not settings.MINUTES_KEEP_MODEL:
            llm.unload()
    _push(minutes)
    return minutes.status
