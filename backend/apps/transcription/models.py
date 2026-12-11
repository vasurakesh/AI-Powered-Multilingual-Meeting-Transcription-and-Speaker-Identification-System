from django.db import models
from django.db.models import F, Q

from apps.meetings.models import Meeting
from apps.recordings.models import RecordingTake


class SegmentSource(models.TextChoices):
    LIVE = "live", "Live"
    FINAL = "final", "Post-processing"


class TranscriptSegment(models.Model):
    """
    One recognised utterance. Timestamps are seconds on the meeting timeline
    (pauses excluded), so segments from every take sort into one chronology.
    """

    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="segments")
    take = models.ForeignKey(RecordingTake, on_delete=models.SET_NULL, null=True, blank=True, related_name="segments")
    speaker = models.ForeignKey(
        "speakers.Speaker", on_delete=models.SET_NULL, null=True, blank=True, related_name="segments"
    )
    speaker_is_manual = models.BooleanField(
        default=False, help_text="Speaker was assigned by a person; automatic refinement keeps it."
    )
    start_timestamp = models.FloatField()
    end_timestamp = models.FloatField()
    original_language = models.CharField(max_length=16, help_text="ISO 639-1 code detected for this audio.")
    is_mixed_language = models.BooleanField(default=False, help_text="Another supported language was also likely.")
    language_probability = models.FloatField(null=True, blank=True)
    original_text = models.TextField()
    english_text = models.TextField(blank=True)
    words = models.JSONField(default=list, blank=True, help_text="Word-level timestamps: [[start, end, word, prob]].")
    avg_logprob = models.FloatField(null=True, blank=True)
    no_speech_prob = models.FloatField(null=True, blank=True)
    source = models.CharField(max_length=8, choices=SegmentSource.choices, default=SegmentSource.LIVE)
    is_final = models.BooleanField(default=False, help_text="Produced by post-meeting refinement.")
    is_manually_edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["meeting", "start_timestamp", "id"]
        indexes = [
            models.Index(fields=["meeting", "start_timestamp"], name="segment_meeting_time_idx"),
            models.Index(fields=["meeting", "source"], name="segment_meeting_source_idx"),
            models.Index(fields=["meeting", "speaker"], name="segment_meeting_speaker_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_timestamp__gte=F("start_timestamp")), name="segment_end_after_start"
            ),
            models.CheckConstraint(condition=Q(start_timestamp__gte=0), name="segment_start_non_negative"),
        ]

    def __str__(self) -> str:
        return f"[{self.start_timestamp:.1f}] {self.original_text[:40]}"
