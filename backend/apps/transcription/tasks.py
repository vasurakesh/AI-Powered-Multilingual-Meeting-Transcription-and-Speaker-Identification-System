import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.meetings.models import AudioStatus, Meeting, ProcessingStatus, RecordingStatus
from apps.recordings.models import RecordingTake
from apps.recordings.services import broadcast, recording_summary

from .pipeline import available_seconds, take_is_final, transcribe_take

logger = logging.getLogger(__name__)

LOCK_SECONDS = 600


def _claim(take_id: int) -> bool:
    now = timezone.now()
    return bool(
        RecordingTake.objects.filter(pk=take_id)
        .filter(Q(asr_lock_until__isnull=True) | Q(asr_lock_until__lt=now))
        .update(asr_lock_until=now + timedelta(seconds=LOCK_SECONDS))
    )


def _release(take_id: int) -> None:
    RecordingTake.objects.filter(pk=take_id).update(asr_lock_until=None)


def request_transcription(take: RecordingTake) -> None:
    """Queue live transcription for a take unless a worker is already on it (it re-checks when done)."""
    if not settings.ASR_ENABLED:
        return
    if take.asr_lock_until and take.asr_lock_until > timezone.now():
        return
    transcribe_take_task.delay(take.pk)


@shared_task(name="transcription.transcribe_take", queue="asr", acks_late=True)
def transcribe_take_task(take_id: int) -> str:
    if not _claim(take_id):
        return "busy"
    take = RecordingTake.objects.select_related("meeting").get(pk=take_id)
    meeting = take.meeting
    try:
        if meeting.processing_status == ProcessingStatus.PENDING:
            _update_meeting_status(meeting.pk)  # pending -> live, pushed to viewers
        audio_before = available_seconds(take)
        created = transcribe_take(take)
    except Exception as exc:  # transcription problems must never affect recording
        logger.exception("Transcription of %s failed", take)
        RecordingTake.objects.filter(pk=take_id).update(asr_error=str(exc)[:2000])
        _release(take_id)
        _update_meeting_status(meeting.pk, failed=True)
        return "failed"
    _release(take_id)

    take.refresh_from_db()
    # Chunks that arrived while this pass held the lock did not queue a task, so check for them now.
    # (Re-queuing only on new audio avoids spinning while waiting for a speaker to pause.)
    if available_seconds(take) > audio_before + 0.5 or (
        take_is_final(take) and take.asr_until < available_seconds(take) - 0.1
    ):
        transcribe_take_task.delay(take_id)
    _update_meeting_status(meeting.pk)
    return f"{created} segment(s)"


def _update_meeting_status(meeting_pk: int, failed: bool = False) -> None:
    meeting = Meeting.objects.get(pk=meeting_pk)
    finished = meeting.recording_status == RecordingStatus.STOPPED and meeting.audio_status in (
        AudioStatus.READY,
        AudioStatus.INCOMPLETE,
        AudioStatus.FAILED,
        AudioStatus.NONE,
    )
    if failed:
        status = ProcessingStatus.FAILED
    elif finished and all(t.asr_until >= (t.duration or 0) - 0.1 for t in meeting.takes.all() if t.next_sequence > 0):
        status = ProcessingStatus.COMPLETED
    else:
        status = ProcessingStatus.LIVE
    if meeting.processing_status != status:
        meeting.processing_status = status
        meeting.save(update_fields=["processing_status", "updated_at"])
        broadcast(meeting, "recording.status", recording_summary(meeting))


@shared_task(name="transcription.transcribe_meeting", queue="asr")
def transcribe_meeting_task(meeting_pk: int) -> int:
    """After the recording is finalized: transcribe whatever each take still has left."""
    takes = list(RecordingTake.objects.filter(meeting_id=meeting_pk, next_sequence__gt=0).values_list("pk", flat=True))
    for pk in takes:
        transcribe_take_task.delay(pk)
    if not takes:
        _update_meeting_status(meeting_pk)
    return len(takes)
