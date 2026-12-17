import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class RecordingStatus(models.TextChoices):
    NOT_STARTED = "not_started", "Not started"
    RECORDING = "recording", "Recording"
    PAUSED = "paused", "Paused"
    STOPPED = "stopped", "Stopped"


class ProcessingStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    LIVE = "live", "Live processing"
    POST_PROCESSING = "post_processing", "Post-processing"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"


class AudioStatus(models.TextChoices):
    NONE = "none", "No audio"
    RECEIVING = "receiving", "Receiving chunks"
    FINALIZING = "finalizing", "Finalizing"
    READY = "ready", "Ready"
    INCOMPLETE = "incomplete", "Ready, with gaps"
    FAILED = "failed", "Failed"
    DELETED = "deleted", "Deleted by the retention policy"


class TranscriptionMode(models.TextChoices):
    ENGLISH = "english", "English transcription"
    ORIGINAL_AND_ENGLISH = "original_and_english", "Original language + English"


class MeetingSource(models.TextChoices):
    RECORDING = "recording", "Recorded in the browser"
    UPLOAD = "upload", "Uploaded audio file"
    DICTATION = "dictation", "Dictation (one speaker)"


class MeetingQuerySet(models.QuerySet):
    def visible_to(self, user):
        if user.is_admin_role:
            return self
        return self.filter(Q(created_by=user) | Q(shared_with=user)).distinct()


class Meeting(models.Model):
    """
    A recorded meeting. Phase 1 covers details, ownership and access; audio,
    speakers and transcript segments are added in later phases.
    """

    meeting_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    meeting_title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    meeting_date = models.DateTimeField(help_text="Scheduled date and time of the meeting.")
    expected_participants = models.PositiveSmallIntegerField(
        default=2, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    max_speakers = models.PositiveSmallIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(20)],
        help_text="Upper bound passed to speaker diarization.",
    )
    transcription_mode = models.CharField(
        max_length=32, choices=TranscriptionMode.choices, default=TranscriptionMode.ORIGINAL_AND_ENGLISH
    )
    source = models.CharField(
        max_length=16, choices=MeetingSource.choices, default=MeetingSource.RECORDING, db_index=True
    )
    recording_consent = models.BooleanField(
        default=False, help_text="Organiser confirmed participants consented to being recorded."
    )

    start_time = models.DateTimeField(null=True, blank=True)
    end_time = models.DateTimeField(null=True, blank=True)
    duration = models.DurationField(null=True, blank=True)
    recording_status = models.CharField(
        max_length=16, choices=RecordingStatus.choices, default=RecordingStatus.NOT_STARTED, db_index=True
    )
    processing_status = models.CharField(
        max_length=16, choices=ProcessingStatus.choices, default=ProcessingStatus.PENDING, db_index=True
    )
    audio_status = models.CharField(max_length=16, choices=AudioStatus.choices, default=AudioStatus.NONE, db_index=True)
    audio_file = models.CharField(
        max_length=512, blank=True, help_text="Final meeting WAV, relative to RECORDINGS_ROOT. Never served directly."
    )
    audio_duration = models.FloatField(null=True, blank=True, help_text="Seconds of recorded audio (pauses excluded).")
    audio_notes = models.TextField(blank=True, help_text="Problems found while assembling the recording.")
    stop_requested_at = models.DateTimeField(null=True, blank=True)
    # Post-meeting refinement (Phase 6)
    refine_progress = models.FloatField(default=0.0, help_text="Share of the recording refined so far, 0-1.")
    refine_lock_until = models.DateTimeField(null=True, blank=True)
    refined_at = models.DateTimeField(null=True, blank=True, help_text="When the final transcript was produced.")
    refine_summary = models.JSONField(default=dict, blank=True, help_text="What the last refinement changed.")
    refine_error = models.TextField(blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="meetings_created")
    shared_with = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="meetings_shared",
        help_text="Users other than the owner who may view this meeting.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = MeetingQuerySet.as_manager()

    class Meta:
        ordering = ["-meeting_date", "-created_at"]
        indexes = [
            models.Index(fields=["created_by", "-meeting_date"], name="meeting_owner_date_idx"),
            models.Index(fields=["-meeting_date"], name="meeting_date_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(expected_participants__gte=1), name="meeting_participants_gte_1"),
            models.CheckConstraint(
                condition=Q(max_speakers__gte=1) & Q(max_speakers__lte=20), name="meeting_max_speakers_range"
            ),
            models.CheckConstraint(
                condition=Q(end_time__isnull=True) | Q(start_time__isnull=True) | Q(end_time__gte=F("start_time")),
                name="meeting_end_after_start",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.meeting_title} ({self.meeting_id})"

    def can_view(self, user) -> bool:
        return user.is_admin_role or self.created_by_id == user.pk or self.shared_with.filter(pk=user.pk).exists()

    def can_edit(self, user) -> bool:
        return user.is_admin_role or self.created_by_id == user.pk
