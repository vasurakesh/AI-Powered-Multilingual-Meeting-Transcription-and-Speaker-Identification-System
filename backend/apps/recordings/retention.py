"""
Retention policy and file clean-up.

- Deleting a meeting removes its recordings and generated downloads from disk.
- Chunk files are removed once a recording is finalized without gaps (the take streams
  hold the same bytes, and the original recording download uses those).
- A daily task (Celery Beat) applies the configurable policy:
    RETENTION_AUDIO_DAYS     delete recordings older than this, keep the transcript (0 = keep)
    RETENTION_MEETING_DAYS   delete whole meetings older than this (0 = keep)
    RETENTION_EXPORT_DAYS    delete generated download files older than this (they are rebuilt on request)
  Ages are counted from the end of the recording (or the meeting date if never recorded).
"""

from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core import audit
from apps.meetings.models import AudioStatus, Meeting, RecordingStatus

from . import storage
from .models import AudioChunk

logger = logging.getLogger(__name__)


def _remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def remove_meeting_files(meeting_id: str) -> None:
    """Delete everything stored on disk for a meeting (recordings and downloads)."""
    _remove_tree(Path(settings.RECORDINGS_ROOT) / meeting_id)
    _remove_tree(Path(settings.EXPORTS_ROOT) / meeting_id)


def on_meeting_deleted(sender, instance: Meeting, **kwargs) -> None:
    meeting_id = str(instance.meeting_id)
    transaction.on_commit(lambda: remove_meeting_files(meeting_id))


def remove_chunk_files(meeting: Meeting) -> int:
    """After a gap-free finalization the individual chunk files are no longer needed."""
    removed = 0
    for take in meeting.takes.all():
        folder = storage.absolute(storage.chunk_path(meeting, take.index, 0)).parent
        if folder.exists():
            removed += sum(1 for _ in folder.iterdir())
            _remove_tree(folder)
    return removed


def _age_cutoff(days: int):
    return timezone.now() - timedelta(days=days)


def _aged(days: int):
    """Meetings whose recording ended (or that were scheduled) more than `days` ago."""
    return Meeting.objects.annotate(ended=Coalesce("end_time", "meeting_date")).filter(ended__lt=_age_cutoff(days))


def delete_audio(meeting: Meeting, reason: str) -> None:
    """Remove a meeting's recordings but keep its transcript, speakers and history."""
    _remove_tree(Path(settings.RECORDINGS_ROOT) / str(meeting.meeting_id))
    from apps.exports.models import AUDIO_KINDS, MeetingExport
    from apps.exports.services import export_absolute

    for export in MeetingExport.objects.filter(meeting=meeting, file_type__in=AUDIO_KINDS):
        if export.file_path and not export.in_recordings:
            export_absolute(export.file_path).unlink(missing_ok=True)
        export.delete()
    AudioChunk.objects.filter(meeting=meeting).update(audio_file="")
    notes = (meeting.audio_notes + "\n" if meeting.audio_notes else "") + reason
    Meeting.objects.filter(pk=meeting.pk).update(
        audio_status=AudioStatus.DELETED, audio_file="", audio_notes=notes, updated_at=timezone.now()
    )


def apply_retention(now=None) -> dict:
    counts = {"meetings_deleted": 0, "recordings_deleted": 0, "exports_deleted": 0}
    from .upload import remove_abandoned_uploads

    counts["abandoned_uploads_deleted"] = remove_abandoned_uploads(now)
    finished = Q(recording_status=RecordingStatus.STOPPED) | Q(recording_status=RecordingStatus.NOT_STARTED)

    if (days := settings.RETENTION_MEETING_DAYS) > 0:
        for meeting in _aged(days).filter(finished):
            audit.record(
                None,
                "retention.meeting_deleted",
                target=meeting,
                metadata={"title": meeting.meeting_title, "days": days},
            )
            meeting.delete()
            counts["meetings_deleted"] += 1

    if (days := settings.RETENTION_AUDIO_DAYS) > 0:
        aged = (
            _aged(days)
            .filter(recording_status=RecordingStatus.STOPPED)
            .filter(audio_status__in=[AudioStatus.READY, AudioStatus.INCOMPLETE, AudioStatus.FAILED])
        )
        for meeting in aged:
            delete_audio(meeting, f"Recording deleted after {days} days (retention policy).")
            audit.record(None, "retention.recording_deleted", target=meeting, metadata={"days": days})
            counts["recordings_deleted"] += 1

    if (days := settings.RETENTION_EXPORT_DAYS) > 0:
        from apps.exports.models import MeetingExport
        from apps.exports.services import export_absolute

        old = MeetingExport.objects.filter(created_at__lt=_age_cutoff(days))
        for export in old:
            if export.file_path and not export.in_recordings:
                export_absolute(export.file_path).unlink(missing_ok=True)
            export.delete()
            counts["exports_deleted"] += 1

    if any(counts.values()):
        logger.info("Retention policy applied: %s", counts)
    return counts
