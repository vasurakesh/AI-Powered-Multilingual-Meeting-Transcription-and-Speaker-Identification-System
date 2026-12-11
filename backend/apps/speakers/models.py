import numpy as np
from django.db import models
from django.db.models import Q

from apps.meetings.models import Meeting

EMBEDDING_DTYPE = np.float32


class Speaker(models.Model):
    """
    A voice detected in one meeting. Speakers are numbered in the order they first
    speak ("Person 1", "Person 2", ...). The voice profile is the running mean of
    the speaker's voice embeddings and is what keeps the ID stable across the meeting.

    A speaker is a voice cluster, not a verified identity: names given here are labels.
    """

    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="speakers")
    speaker_code = models.PositiveSmallIntegerField(help_text="1 for Person 1, 2 for Person 2, ...")
    speaker_name = models.CharField(max_length=120, blank=True, help_text="Optional label, e.g. 'Chairman'.")
    # L2-normalised float32 embedding (the voice profile) and how many seconds of speech it averages.
    voice_profile = models.BinaryField(null=True, blank=True, editable=False)
    voice_profile_seconds = models.FloatField(default=0.0)
    total_speaking_duration = models.FloatField(default=0.0, help_text="Seconds of transcribed speech.")
    segment_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["meeting", "speaker_code"]
        constraints = [
            models.UniqueConstraint(fields=["meeting", "speaker_code"], name="speaker_unique_code_per_meeting"),
            models.CheckConstraint(condition=Q(speaker_code__gte=1), name="speaker_code_positive"),
        ]

    def __str__(self) -> str:
        return self.display_name

    @property
    def default_label(self) -> str:
        return f"Person {self.speaker_code}"

    @property
    def display_name(self) -> str:
        return self.speaker_name or self.default_label

    def get_profile(self) -> np.ndarray | None:
        if not self.voice_profile:
            return None
        return np.frombuffer(bytes(self.voice_profile), dtype=EMBEDDING_DTYPE)

    def set_profile(self, vector: np.ndarray, seconds: float) -> None:
        self.voice_profile = np.asarray(vector, dtype=EMBEDDING_DTYPE).tobytes()
        self.voice_profile_seconds = seconds
