"""
Transcription of uploaded audio files.

An uploaded file becomes a meeting like a recorded one, so the transcript page, speaker
names, search, analytics and PDF / Word downloads all work the same way:

1. `create_upload` makes the meeting and an empty file. The browser then sends the file in
   parts of UPLOAD_PART_BYTES (`append_part`), so a 2 GB file never needs one huge request,
   and an interrupted upload continues from the last part the server has.
2. `complete_upload` queues the conversion. FFmpeg turns any format it can read (MP3, WAV,
   M4A, AAC, OGG, OPUS, FLAC, WMA, WebM, AMR, even the audio of a video file) into the
   meeting WAV, and the file itself is kept as the "original recording".
3. The post-meeting pass (`transcription.refine`) transcribes the whole file with the Whisper
   model chosen at upload and identifies the speakers, exactly as it does after a meeting.

Everything runs on this server; nothing is sent anywhere.
"""

from __future__ import annotations

import logging
import mimetypes
import re
from datetime import timedelta
from pathlib import PurePath

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.meetings.models import AudioStatus, Meeting, MeetingSource, ProcessingStatus, RecordingStatus

from . import storage
from .ffmpeg import FFmpegError, concat_to_wav, probe_duration
from .models import AudioUpload, RecordingTake, UploadStatus
from .services import broadcast, recording_summary

logger = logging.getLogger(__name__)

READ_BYTES = 1024 * 1024


class UploadConflict(Exception):
    """A part that does not fit where the upload stands; `summary` says where to continue."""

    def __init__(self, message: str, summary: dict):
        super().__init__(message)
        self.summary = {"detail": message, **summary}


def _extension(file_name: str) -> str:
    ext = PurePath(file_name).suffix.lstrip(".").lower()
    return ext if re.fullmatch(r"[a-z0-9]{1,8}", ext) else "bin"


def _title(file_name: str) -> str:
    stem = PurePath(file_name).stem.replace("_", " ").strip()
    return (stem or "Uploaded audio")[:255]


def upload_summary(upload: AudioUpload) -> dict:
    return {
        "file_name": upload.file_name,
        "size_bytes": upload.size_bytes,
        "received_bytes": upload.received_bytes,
        "part_bytes": settings.UPLOAD_PART_BYTES,
        "whisper_model": upload.whisper_model,
        "status": upload.status,
        "error": upload.error,
    }


def _check_model(name: str) -> None:
    from apps.transcription import model_check

    allowed = {m["name"]: m["installed"] for m in model_check.installed_whisper_models()}
    if name not in allowed:
        raise ValidationError({"whisper_model": f"'{name}' is not one of the models this server offers."})
    if not allowed[name]:
        raise ValidationError({"whisper_model": model_check.missing_whisper_message(name)})


def create_upload(
    user,
    *,
    file_name: str,
    size_bytes: int,
    whisper_model: str,
    title: str = "",
    description: str = "",
    max_speakers: int | None = None,
    transcription_mode: str | None = None,
) -> AudioUpload:
    if not settings.ASR_ENABLED:
        raise ValidationError({"detail": "Speech recognition is disabled on this server."})
    if size_bytes <= 0:
        raise ValidationError({"size_bytes": "The file is empty."})
    if size_bytes > settings.UPLOAD_MAX_BYTES:
        limit = settings.UPLOAD_MAX_BYTES / 1024**3
        raise ValidationError({"size_bytes": f"The file is larger than the {limit:g} GB limit."})
    _check_model(whisper_model)

    now = timezone.now()
    with transaction.atomic():
        meeting = Meeting.objects.create(
            meeting_title=(title or "").strip()[:255] or _title(file_name),
            description=description,
            meeting_date=now,
            source=MeetingSource.UPLOAD,
            max_speakers=max_speakers or settings.MEETING_DEFAULT_MAX_SPEAKERS,
            transcription_mode=transcription_mode or Meeting._meta.get_field("transcription_mode").default,
            expected_participants=1,
            recording_consent=True,
            recording_status=RecordingStatus.STOPPED,
            audio_status=AudioStatus.RECEIVING,
            processing_status=ProcessingStatus.PENDING,
            created_by=user,
        )
        rel = f"{storage.meeting_dir(meeting)}/upload.{_extension(file_name)}"
        path = storage.absolute(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        upload = AudioUpload.objects.create(
            meeting=meeting,
            file_name=PurePath(file_name).name[:255] or "audio",
            file=rel,
            size_bytes=size_bytes,
            whisper_model=whisper_model,
        )
    logger.info(
        "Meeting %s: upload of %s (%d bytes, %s) started", meeting.meeting_id, file_name, size_bytes, whisper_model
    )
    return upload


def append_part(upload: AudioUpload, offset: int, stream) -> AudioUpload:
    """
    Write one part at `offset`. Sending a part again (after a lost response) is harmless: the
    file is cut back to `offset` first. A part beyond what the server has is refused (409) and
    the response says where to continue.
    """
    upload.refresh_from_db()
    if upload.status != UploadStatus.UPLOADING:
        raise UploadConflict("This file has already been uploaded.", upload_summary(upload))
    if offset < 0 or offset > upload.received_bytes:
        raise UploadConflict("Parts must be sent in order.", upload_summary(upload))
    limit = min(settings.UPLOAD_PART_BYTES, upload.size_bytes - offset)
    path = storage.absolute(upload.file)
    written = 0
    with path.open("r+b") as out:
        out.truncate(offset)
        out.seek(offset)
        while stream is not None:
            data = stream.read(min(READ_BYTES, limit - written + 1))
            if not data:
                break
            written += len(data)
            if written > limit:
                out.truncate(offset)
                raise ValidationError(
                    {"detail": f"A part may hold at most {limit} bytes here.", **upload_summary(upload)}
                )
            out.write(data)
    AudioUpload.objects.filter(pk=upload.pk).update(received_bytes=offset + written, updated_at=timezone.now())
    upload.refresh_from_db()
    return upload


def complete_upload(upload: AudioUpload) -> AudioUpload:
    """All parts are in: queue conversion and transcription."""
    with transaction.atomic():
        upload = AudioUpload.objects.select_for_update().get(pk=upload.pk)
        if upload.status != UploadStatus.UPLOADING:
            return upload  # already queued: completing twice is harmless
        if upload.received_bytes != upload.size_bytes:
            raise ValidationError(
                {"detail": "The upload is not complete yet.", **upload_summary(upload)},
            )
        upload.status = UploadStatus.CONVERTING
        upload.save(update_fields=["status", "updated_at"])
        Meeting.objects.filter(pk=upload.meeting_id).update(
            audio_status=AudioStatus.FINALIZING, stop_requested_at=timezone.now(), updated_at=timezone.now()
        )

        def queue():
            from .tasks import finalize_recording

            finalize_recording.delay(upload.meeting_id)

        transaction.on_commit(queue)
    meeting = Meeting.objects.get(pk=upload.meeting_id)
    broadcast(meeting, "recording.status", recording_summary(meeting))
    return upload


def _fail(meeting: Meeting, upload: AudioUpload, message: str) -> None:
    AudioUpload.objects.filter(pk=upload.pk).update(status=UploadStatus.FAILED, error=message)
    Meeting.objects.filter(pk=meeting.pk).update(
        audio_status=AudioStatus.FAILED,
        processing_status=ProcessingStatus.FAILED,
        audio_notes=message,
        updated_at=timezone.now(),
    )
    meeting.refresh_from_db()
    broadcast(meeting, "recording.status", recording_summary(meeting))


def process_upload(meeting: Meeting) -> str:
    """Convert the uploaded file to the meeting WAV, then start transcription. Runs on the default worker."""
    upload = AudioUpload.objects.get(meeting=meeting)
    if upload.status != UploadStatus.CONVERTING:
        return f"skipped ({upload.status})"
    source = storage.absolute(upload.file)
    rel = storage.final_audio_path(meeting)
    try:
        concat_to_wav([source], storage.absolute(rel), settings.AUDIO_FINAL_SAMPLE_RATE)
        duration = probe_duration(storage.absolute(rel))
    except FFmpegError as exc:
        logger.warning("Meeting %s: could not convert %s: %s", meeting.meeting_id, upload.file_name, exc)
        _fail(meeting, upload, f"The file could not be read as audio ({exc}). Check that it is an audio file.")
        return "failed"
    if duration < 0.5:
        _fail(meeting, upload, "The file contains no audio (or less than half a second).")
        return "failed"

    mime = mimetypes.guess_type(upload.file_name)[0] or "application/octet-stream"
    RecordingTake.objects.update_or_create(
        meeting=meeting,
        index=1,
        defaults={
            "mime_type": mime[:64],
            "stream_file": upload.file,
            "next_sequence": 1,
            "final_sequence": 0,
            "start_offset": 0.0,
            "duration": duration,
            "final_offset": 0.0,
            "refine_until": 0.0,
        },
    )
    meeting.audio_file = rel
    meeting.audio_duration = duration
    meeting.duration = timedelta(seconds=round(duration, 3))
    meeting.audio_status = AudioStatus.READY
    meeting.audio_notes = ""
    meeting.save(
        update_fields=["audio_file", "audio_duration", "duration", "audio_status", "audio_notes", "updated_at"]
    )
    AudioUpload.objects.filter(pk=upload.pk).update(status=UploadStatus.READY, error="")
    logger.info("Meeting %s: %s converted (%.1fs)", meeting.meeting_id, upload.file_name, duration)

    from apps.transcription import refine

    if not refine.start_refinement(meeting, upload.whisper_model, force_transcribe=True):
        meeting.refresh_from_db()
        broadcast(meeting, "recording.status", recording_summary(meeting))
    return AudioStatus.READY


def remove_abandoned_uploads(now=None) -> int:
    """Delete uploads that stopped receiving data UPLOAD_ABANDON_HOURS ago (the browser was closed)."""
    hours = settings.UPLOAD_ABANDON_HOURS
    if hours <= 0:
        return 0
    cutoff = (now or timezone.now()) - timedelta(hours=hours)
    removed = 0
    for upload in AudioUpload.objects.filter(status=UploadStatus.UPLOADING, updated_at__lt=cutoff).select_related(
        "meeting"
    ):
        upload.meeting.delete()  # files go with it (retention.on_meeting_deleted)
        removed += 1
    return removed
