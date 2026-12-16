import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, MeetingSource

from .ffmpeg import FFmpegError
from .services import finalize, finalize_readiness

logger = logging.getLogger(__name__)

RECHECK_SECONDS = 15


@shared_task(name="recordings.finalize_recording", bind=True, acks_late=True, max_retries=None)
def finalize_recording(self, meeting_pk: int) -> str:
    """
    Wait until every chunk has arrived (or the wait limit passes), then build the
    final WAV. Re-schedules itself instead of blocking a worker while waiting.
    """
    meeting = Meeting.objects.filter(pk=meeting_pk).first()
    if meeting is None:
        return "missing"
    if meeting.audio_status != AudioStatus.FINALIZING:
        return f"skipped ({meeting.audio_status})"
    if meeting.source == MeetingSource.UPLOAD:
        from .upload import process_upload

        Meeting.objects.filter(pk=meeting_pk).update(updated_at=timezone.now())
        return process_upload(meeting)
    if not finalize_readiness(meeting).ready:
        if not settings.CELERY_TASK_ALWAYS_EAGER:  # eager mode ignores countdown; the beat task retries instead
            finalize_recording.apply_async((meeting_pk,), countdown=RECHECK_SECONDS)
        return "waiting"
    # Mark activity so the recovery task does not start a second run while this one works.
    Meeting.objects.filter(pk=meeting_pk).update(updated_at=timezone.now())
    try:
        finalize(meeting)
    except FFmpegError:
        return "failed"
    return meeting.audio_status


@shared_task(name="recordings.recover_stalled_finalizations")
def recover_stalled_finalizations() -> int:
    """Safety net for finalizations lost to a worker or broker restart."""
    cutoff = timezone.now() - timedelta(minutes=30)
    stalled = list(
        Meeting.objects.filter(audio_status=AudioStatus.FINALIZING, updated_at__lt=cutoff).values_list("pk", flat=True)
    )
    for pk in stalled:
        finalize_recording.delay(pk)
    if stalled:
        logger.info("Re-queued finalization for %d meeting(s)", len(stalled))
    return len(stalled)


@shared_task(name="recordings.apply_retention")
def apply_retention_task() -> dict:
    """Daily: delete recordings, meetings and downloads past their retention period."""
    from .retention import apply_retention

    return apply_retention()
