from django.db import models
from django.db.models import F, Q

from apps.meetings.models import Meeting


class RecordingTake(models.Model):
    """
    One continuous MediaRecorder stream. A meeting normally has one take; a new
    take starts if the browser is reloaded or the microphone is reconnected.
    Chunks of a take are only decodable when joined in order, so the server
    appends them to `stream_file` as soon as the sequence is contiguous.
    """

    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="takes")
    index = models.PositiveIntegerField()
    mime_type = models.CharField(max_length=64)
    stream_file = models.CharField(max_length=512, help_text="Relative to RECORDINGS_ROOT.")
    next_sequence = models.PositiveIntegerField(default=0, help_text="All chunks below this are in stream_file.")
    final_sequence = models.PositiveIntegerField(null=True, blank=True, help_text="Last sequence, sent on Stop.")
    start_offset = models.FloatField(default=0, help_text="Meeting-timeline seconds where this take begins.")
    duration = models.FloatField(null=True, blank=True, help_text="Measured when the recording is finalized.")
    final_offset = models.FloatField(
        null=True, blank=True, help_text="Where this take starts inside meeting.wav (measured at finalization)."
    )
    # Live speech recognition progress (Phase 3)
    asr_until = models.FloatField(default=0, help_text="Seconds of this take already transcribed.")
    asr_lock_until = models.DateTimeField(null=True, blank=True)
    asr_error = models.TextField(blank=True)
    refine_until = models.FloatField(default=0, help_text="Seconds of this take reprocessed by refinement.")
    last_chunk_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["meeting", "index"]
        constraints = [
            models.UniqueConstraint(fields=["meeting", "index"], name="take_unique_index_per_meeting"),
        ]

    def __str__(self) -> str:
        return f"{self.meeting_id} take {self.index}"

    @property
    def is_complete(self) -> bool:
        return self.final_sequence is not None and self.next_sequence > self.final_sequence


class ChunkStatus(models.TextChoices):
    STORED = "stored", "Stored"
    ASSEMBLED = "assembled", "Added to stream"
    PROCESSED = "processed", "Processed"
    FAILED = "failed", "Failed"


class AudioChunk(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="audio_chunks")
    take = models.ForeignKey(RecordingTake, on_delete=models.CASCADE, related_name="chunks")
    chunk_sequence = models.PositiveIntegerField(help_text="Position within the take, from 0.")
    audio_file = models.CharField(max_length=512, help_text="Relative to RECORDINGS_ROOT.")
    start_timestamp = models.FloatField(help_text="Seconds on the meeting timeline (pauses excluded).")
    end_timestamp = models.FloatField()
    recorded_at = models.DateTimeField(null=True, blank=True, help_text="Browser wall-clock time of the chunk end.")
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    processing_status = models.CharField(
        max_length=16, choices=ChunkStatus.choices, default=ChunkStatus.STORED, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["meeting", "take__index", "chunk_sequence"]
        constraints = [
            models.UniqueConstraint(fields=["take", "chunk_sequence"], name="chunk_unique_sequence_per_take"),
            models.CheckConstraint(condition=Q(end_timestamp__gte=F("start_timestamp")), name="chunk_end_after_start"),
            models.CheckConstraint(condition=Q(start_timestamp__gte=0), name="chunk_start_non_negative"),
        ]
        indexes = [
            models.Index(fields=["meeting", "start_timestamp"], name="chunk_meeting_time_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.take} chunk {self.chunk_sequence}"


class UploadStatus(models.TextChoices):
    UPLOADING = "uploading", "Uploading"
    CONVERTING = "converting", "Converting"
    READY = "ready", "Converted"
    FAILED = "failed", "Failed"


class AudioUpload(models.Model):
    """
    An audio file uploaded for transcription. The browser sends it in parts that are appended
    to `file` in order; once complete it is converted to the meeting WAV and transcribed by the
    same post-meeting pass as a recorded meeting, with the Whisper model chosen at upload.
    """

    meeting = models.OneToOneField(Meeting, on_delete=models.CASCADE, related_name="upload")
    file_name = models.CharField(max_length=255, help_text="Name of the file on the uploader's computer.")
    file = models.CharField(max_length=512, help_text="Uploaded bytes, relative to RECORDINGS_ROOT.")
    size_bytes = models.PositiveBigIntegerField()
    received_bytes = models.PositiveBigIntegerField(default=0)
    whisper_model = models.CharField(max_length=128)
    status = models.CharField(max_length=16, choices=UploadStatus.choices, default=UploadStatus.UPLOADING)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.file_name} ({self.meeting_id})"

    @property
    def is_complete(self) -> bool:
        return self.received_bytes >= self.size_bytes
