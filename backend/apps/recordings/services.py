"""
Recording lifecycle and chunk handling.

Recording and processing are deliberately independent: storing a chunk only
writes it to disk and appends it to its take's stream file. Nothing here waits
on AI processing, so a processing failure can never stop a recording.
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.meetings.models import AudioStatus, Meeting, MeetingSource, RecordingStatus

from . import storage
from .ffmpeg import FFmpegError, concat_to_wav, decoded_duration, probe_duration
from .models import AudioChunk, AudioUpload, ChunkStatus, RecordingTake

logger = logging.getLogger(__name__)


class TransitionError(ValidationError):
    status_code = 409


# ---------------------------------------------------------------------------
# Real-time notifications
# ---------------------------------------------------------------------------
def meeting_group(meeting) -> str:
    return f"meeting_{meeting.meeting_id.hex}"


def broadcast(meeting, event: str, payload: dict) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(meeting_group(meeting), {"type": "meeting.event", "event": event, **payload})
    except Exception:  # pragma: no cover - notifications must never break recording
        logger.warning("Could not broadcast %s for meeting %s", event, meeting.meeting_id, exc_info=True)


def transcription_progress(meeting: Meeting) -> dict:
    """
    How much of the received audio has been transcribed, in seconds across all takes.
    `behind_seconds` is how far the live transcript trails the audio the server has.
    """
    takes = meeting.takes.annotate(
        joined_end=Max(
            "chunks__end_timestamp",
            filter=Q(chunks__processing_status__in=[ChunkStatus.ASSEMBLED, ChunkStatus.PROCESSED]),
        )
    )
    received = transcribed = 0.0
    for take in takes:
        available = take.duration
        if available is None:
            available = max(0.0, (take.joined_end or 0.0) - take.start_offset)
        received += available
        transcribed += min(take.asr_until, available)
    return {
        "received_seconds": round(received, 2),
        "transcribed_seconds": round(transcribed, 2),
        "behind_seconds": round(max(0.0, received - transcribed), 2),
    }


def recording_summary(meeting: Meeting) -> dict:
    takes = list(meeting.takes.annotate(chunks_received=Count("chunks")).order_by("index"))
    agg = meeting.audio_chunks.aggregate(bytes=Sum("size_bytes"), recorded=Max("end_timestamp"))
    return {
        "meeting_id": str(meeting.meeting_id),
        "recording_status": meeting.recording_status,
        "audio_status": meeting.audio_status,
        "processing_status": meeting.processing_status,
        "start_time": meeting.start_time.isoformat() if meeting.start_time else None,
        "end_time": meeting.end_time.isoformat() if meeting.end_time else None,
        "recorded_seconds": agg["recorded"] or 0.0,
        "audio_duration": meeting.audio_duration,
        "chunks_received": sum(t.chunks_received for t in takes),
        "bytes_received": agg["bytes"] or 0,
        "audio_notes": meeting.audio_notes,
        "transcription": transcription_progress(meeting),
        "transcription_error": next((t.asr_error for t in takes if t.asr_error), ""),
        "refinement": {
            "progress": meeting.refine_progress,
            "refined_at": meeting.refined_at.isoformat() if meeting.refined_at else None,
            "error": meeting.refine_error,
            "summary": meeting.refine_summary or {},
        },
        "source": meeting.source,
        "upload": _upload_summary(meeting),
        "takes": [
            {
                "index": t.index,
                "mime_type": t.mime_type,
                "chunks_received": t.chunks_received,
                "assembled_through": t.next_sequence - 1,
                "final_sequence": t.final_sequence,
                "start_offset": t.start_offset,
                "duration": t.duration,
                "transcribed_seconds": round(t.asr_until, 2),
            }
            for t in takes
        ],
    }


def _upload_summary(meeting: Meeting) -> dict | None:
    if meeting.source != MeetingSource.UPLOAD:
        return None
    from .upload import upload_summary

    upload = AudioUpload.objects.filter(meeting=meeting).first()
    return upload_summary(upload) if upload else None


# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------
def _lock(meeting: Meeting) -> Meeting:
    return Meeting.objects.select_for_update().get(pk=meeting.pk)


@transaction.atomic
def start_recording(meeting: Meeting, *, consent: bool) -> Meeting:
    meeting = _lock(meeting)
    if meeting.recording_status != RecordingStatus.NOT_STARTED:
        raise TransitionError({"detail": "This meeting has already been recorded."})
    if consent and not meeting.recording_consent:
        meeting.recording_consent = True
    if not meeting.recording_consent:
        raise ValidationError({"consent": "Confirm that participants consent to being recorded."})
    meeting.recording_status = RecordingStatus.RECORDING
    meeting.audio_status = AudioStatus.RECEIVING
    meeting.start_time = timezone.now()
    meeting.save()
    transaction.on_commit(lambda: broadcast(meeting, "recording.status", recording_summary(meeting)))
    return meeting


@transaction.atomic
def pause_recording(meeting: Meeting) -> Meeting:
    meeting = _lock(meeting)
    if meeting.recording_status != RecordingStatus.RECORDING:
        raise TransitionError({"detail": "Only an active recording can be paused."})
    meeting.recording_status = RecordingStatus.PAUSED
    meeting.save(update_fields=["recording_status", "updated_at"])
    transaction.on_commit(lambda: broadcast(meeting, "recording.status", recording_summary(meeting)))
    return meeting


@transaction.atomic
def resume_recording(meeting: Meeting) -> Meeting:
    meeting = _lock(meeting)
    if meeting.recording_status != RecordingStatus.PAUSED:
        raise TransitionError({"detail": "Only a paused recording can be resumed."})
    meeting.recording_status = RecordingStatus.RECORDING
    meeting.save(update_fields=["recording_status", "updated_at"])
    transaction.on_commit(lambda: broadcast(meeting, "recording.status", recording_summary(meeting)))
    return meeting


@transaction.atomic
def stop_recording(meeting: Meeting, final_sequences: dict[int, int]) -> Meeting:
    """
    Stop the meeting. `final_sequences` maps take index to the last chunk
    sequence the browser produced, so finalization knows when all chunks are in.
    Chunks still queued in the browser keep uploading after Stop.
    """
    meeting = _lock(meeting)
    if meeting.recording_status not in (RecordingStatus.RECORDING, RecordingStatus.PAUSED):
        raise TransitionError({"detail": "The recording is not running."})
    for index, final in final_sequences.items():
        RecordingTake.objects.filter(meeting=meeting, index=index).update(final_sequence=final)
    now = timezone.now()
    meeting.recording_status = RecordingStatus.STOPPED
    meeting.end_time = now
    meeting.stop_requested_at = now
    meeting.audio_status = AudioStatus.FINALIZING if meeting.takes.exists() else AudioStatus.NONE
    meeting.save()

    from .tasks import finalize_recording

    if meeting.audio_status == AudioStatus.FINALIZING:
        transaction.on_commit(lambda: finalize_recording.delay(meeting.pk))
    transaction.on_commit(lambda: broadcast(meeting, "recording.status", recording_summary(meeting)))
    return meeting


# ---------------------------------------------------------------------------
# Chunks
# ---------------------------------------------------------------------------
@dataclass
class ChunkInput:
    take_index: int
    sequence: int
    start_offset: float
    end_offset: float
    mime_type: str
    data: bytes
    recorded_at: datetime | None = None


@dataclass
class ChunkResult:
    chunk: AudioChunk
    duplicate: bool
    assembled_through: int


# First bytes of a stream, used to reject non-audio uploads at the start of a take.
MAGIC = {"audio/webm": b"\x1a\x45\xdf\xa3", "audio/ogg": b"OggS"}


def _validate(meeting: Meeting, chunk: ChunkInput) -> str:
    mime = storage.base_mime(chunk.mime_type)
    if mime not in settings.AUDIO_ALLOWED_MIME_TYPES:
        raise ValidationError({"mime_type": f"Unsupported audio type '{mime}'."})
    if not chunk.data:
        raise ValidationError({"file": "Empty chunk."})
    if len(chunk.data) > settings.AUDIO_CHUNK_MAX_BYTES:
        raise ValidationError({"file": "Chunk is too large."})
    if chunk.end_offset < chunk.start_offset or chunk.start_offset < 0:
        raise ValidationError({"end_offset": "Invalid chunk timestamps."})
    if chunk.sequence == 0:
        magic = MAGIC.get(mime)
        if magic and not chunk.data.startswith(magic):
            raise ValidationError({"file": "File content does not match its audio type."})
        if mime == "audio/mp4" and chunk.data[4:8] != b"ftyp":
            raise ValidationError({"file": "File content does not match its audio type."})
    if meeting.recording_status == RecordingStatus.NOT_STARTED:
        raise TransitionError({"detail": "Recording has not started."})
    if meeting.audio_status not in (AudioStatus.RECEIVING, AudioStatus.FINALIZING):
        raise TransitionError({"detail": "This recording has already been finalized."})
    return mime


def receive_chunk(meeting: Meeting, chunk: ChunkInput) -> ChunkResult:
    mime = _validate(meeting, chunk)
    digest = hashlib.sha256(chunk.data).hexdigest()

    with transaction.atomic():
        meeting = _lock(meeting)
        if meeting.audio_status not in (AudioStatus.RECEIVING, AudioStatus.FINALIZING):
            raise TransitionError({"detail": "This recording has already been finalized."})
        take, created = RecordingTake.objects.select_for_update().get_or_create(
            meeting=meeting,
            index=chunk.take_index,
            defaults={
                "mime_type": mime,
                "stream_file": storage.take_stream_path(meeting, chunk.take_index, mime),
                "start_offset": chunk.start_offset if chunk.sequence == 0 else 0,
            },
        )
        if not created and take.mime_type != mime:
            raise ValidationError({"mime_type": "Audio type differs from the rest of this take."})

        existing = AudioChunk.objects.filter(take=take, chunk_sequence=chunk.sequence).first()
        if existing:
            if existing.sha256 != digest:
                raise TransitionError({"detail": "A different chunk with this sequence was already received."})
            return ChunkResult(existing, True, take.next_sequence - 1)

        rel = storage.chunk_path(meeting, take.index, chunk.sequence)
        path = storage.absolute(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(chunk.data)
        tmp.replace(path)

        if chunk.sequence == 0 and take.start_offset != chunk.start_offset:
            take.start_offset = chunk.start_offset
        record = AudioChunk.objects.create(
            meeting=meeting,
            take=take,
            chunk_sequence=chunk.sequence,
            audio_file=rel,
            start_timestamp=chunk.start_offset,
            end_timestamp=chunk.end_offset,
            recorded_at=chunk.recorded_at,
            size_bytes=len(chunk.data),
            sha256=digest,
        )
        _assemble(take)
        take.last_chunk_at = timezone.now()
        take.save()
        assembled_through = take.next_sequence - 1

    if assembled_through >= 0:
        from apps.transcription.tasks import request_transcription

        transaction.on_commit(lambda: request_transcription(take))

    payload = {
        "take": take.index,
        "sequence": chunk.sequence,
        "start": chunk.start_offset,
        "end": chunk.end_offset,
        "assembled_through": assembled_through,
    }
    broadcast(meeting, "recording.chunk", payload)
    return ChunkResult(record, False, assembled_through)


def _assemble(take: RecordingTake) -> None:
    """Append every contiguous, not-yet-appended chunk to the take's stream file. Caller holds the take lock."""
    pending = {
        c.chunk_sequence: c
        for c in take.chunks.filter(chunk_sequence__gte=take.next_sequence, processing_status=ChunkStatus.STORED)
    }
    if take.next_sequence not in pending:
        return
    stream = storage.absolute(take.stream_file)
    stream.parent.mkdir(parents=True, exist_ok=True)
    appended = []
    with stream.open("ab") as out:
        while take.next_sequence in pending:
            chunk = pending[take.next_sequence]
            out.write(storage.absolute(chunk.audio_file).read_bytes())
            appended.append(chunk.pk)
            take.next_sequence += 1
        out.flush()
    AudioChunk.objects.filter(pk__in=appended).update(processing_status=ChunkStatus.ASSEMBLED)


# ---------------------------------------------------------------------------
# Finalization
# ---------------------------------------------------------------------------
@dataclass
class Readiness:
    ready: bool
    missing: list[str]


def finalize_readiness(meeting: Meeting, now: datetime | None = None) -> Readiness:
    """Decide whether all expected chunks are in, or whether waiting longer is pointless."""
    now = now or timezone.now()
    grace = timedelta(seconds=settings.RECORDING_FINALIZE_GRACE_SECONDS)
    max_wait = timedelta(seconds=settings.RECORDING_FINALIZE_MAX_WAIT_SECONDS)
    missing: list[str] = []
    waiting = False
    for take in meeting.takes.order_by("index"):
        received = set(take.chunks.values_list("chunk_sequence", flat=True))
        if take.final_sequence is not None:
            gaps = sorted(set(range(take.final_sequence + 1)) - received)
            if gaps:
                waiting = True
                missing.append(f"take {take.index}: chunks {_ranges(gaps)} never arrived")
        else:
            # End unknown: wait until no chunk has arrived for the grace period.
            last = take.last_chunk_at or take.created_at
            if now - last < grace:
                waiting = True
            top = max(received) if received else -1
            gaps = sorted(set(range(top + 1)) - received)
            if gaps:
                missing.append(f"take {take.index}: chunks {_ranges(gaps)} never arrived")
    stopped = meeting.stop_requested_at or now
    if waiting and now - stopped < max_wait:
        return Readiness(False, missing)
    return Readiness(True, missing)


def _ranges(values: list[int]) -> str:
    parts, start, prev = [], None, None
    for v in values:
        if start is None:
            start = prev = v
        elif v == prev + 1:
            prev = v
        else:
            parts.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = v
    if start is not None:
        parts.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(parts)


def finalize(meeting: Meeting) -> Meeting:
    """Join all takes into the final WAV and record durations. Idempotent."""
    takes = [t for t in meeting.takes.order_by("index") if t.next_sequence > 0]
    readiness = finalize_readiness(meeting, timezone.now())
    notes = list(readiness.missing)

    inputs = []
    offset = 0.0
    for take in takes:
        stream = storage.absolute(take.stream_file)
        try:
            take.duration = decoded_duration(stream)
        except FFmpegError as exc:
            notes.append(f"take {take.index}: could not be decoded ({exc}); excluded")
            continue
        unassembled = take.chunks.filter(processing_status=ChunkStatus.STORED).count()
        if unassembled:
            notes.append(f"take {take.index}: {unassembled} chunk(s) after a gap could not be joined")
        take.final_offset = offset
        take.save(update_fields=["duration", "final_offset"])
        offset += take.duration
        inputs.append(stream)

    if not inputs:
        meeting.audio_status = AudioStatus.FAILED if takes else AudioStatus.NONE
        meeting.audio_notes = "\n".join(notes) or "No audio was received."
        meeting.save(update_fields=["audio_status", "audio_notes", "updated_at"])
        broadcast(meeting, "recording.status", recording_summary(meeting))
        return meeting

    rel = storage.final_audio_path(meeting)
    try:
        concat_to_wav(inputs, storage.absolute(rel), settings.AUDIO_FINAL_SAMPLE_RATE)
        duration = probe_duration(storage.absolute(rel))
    except FFmpegError as exc:
        logger.exception("Finalizing meeting %s failed", meeting.meeting_id)
        meeting.audio_status = AudioStatus.FAILED
        meeting.audio_notes = "\n".join([*notes, f"Assembling the recording failed: {exc}"])
        meeting.save(update_fields=["audio_status", "audio_notes", "updated_at"])
        broadcast(meeting, "recording.status", recording_summary(meeting))
        raise

    meeting.audio_file = rel
    meeting.audio_duration = duration
    meeting.duration = timedelta(seconds=round(duration, 3))
    meeting.audio_status = AudioStatus.INCOMPLETE if notes else AudioStatus.READY
    meeting.audio_notes = "\n".join(notes)
    meeting.save(
        update_fields=["audio_file", "audio_duration", "duration", "audio_status", "audio_notes", "updated_at"]
    )
    broadcast(meeting, "recording.status", recording_summary(meeting))
    if meeting.audio_status == AudioStatus.READY and not settings.KEEP_CHUNK_FILES:
        from .retention import remove_chunk_files

        remove_chunk_files(meeting)  # every chunk is in the take streams; nothing else reads them
    if settings.ASR_ENABLED:
        from apps.transcription.tasks import transcribe_meeting_task

        transcribe_meeting_task.delay(meeting.pk)
    logger.info("Meeting %s finalized: %.1fs of audio from %d take(s)", meeting.meeting_id, duration, len(inputs))
    return meeting
