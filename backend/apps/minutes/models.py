from django.conf import settings
from django.db import models

from apps.meetings.models import Meeting


class MinutesStatus(models.TextChoices):
    GENERATING = "generating", "Generating"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class MinutesMethod(models.TextChoices):
    AI = "ai", "Local AI model"
    RULES = "rules", "Keyword rules (AI model not installed)"


class ItemCategory(models.TextChoices):
    ACTION = "action", "Action Point"
    INFO = "info", "Info Point"


class MeetingMinutes(models.Model):
    """Minutes of Meeting (MoM): the action and information points found in the final transcript."""

    meeting = models.OneToOneField(Meeting, on_delete=models.CASCADE, related_name="minutes")
    status = models.CharField(max_length=16, choices=MinutesStatus.choices, default=MinutesStatus.GENERATING)
    progress = models.FloatField(default=0.0, help_text="Share of the transcript read so far, 0-1.")
    method = models.CharField(max_length=16, choices=MinutesMethod.choices, blank=True)
    model_name = models.CharField(max_length=255, blank=True)
    error = models.TextField(blank=True)
    transcript_version = models.CharField(
        max_length=64, blank=True, help_text="Fingerprint of the transcript the minutes were made from."
    )
    lock_until = models.DateTimeField(null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "minutes of meeting"
        verbose_name_plural = "minutes of meetings"

    def __str__(self) -> str:
        return f"MoM {self.meeting_id} ({self.status})"


class MinutesItem(models.Model):
    """One row of the MoM table."""

    minutes = models.ForeignKey(MeetingMinutes, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveIntegerField(default=0)
    category = models.CharField(max_length=16, choices=ItemCategory.choices)
    content = models.TextField()
    person = models.CharField(max_length=255, blank=True)
    due_text = models.CharField(max_length=255, blank=True, help_text="The deadline as it was said.")
    due_at = models.DateTimeField(null=True, blank=True, help_text="The deadline, if it could be worked out.")
    due_has_time = models.BooleanField(default=False)
    raised_at = models.DateTimeField(null=True, blank=True, help_text="When the point was said in the meeting.")
    source_start = models.FloatField(null=True, blank=True, help_text="Seconds into the meeting.")
    speaker_label = models.CharField(max_length=255, blank=True, help_text="Who said it.")
    is_manually_edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self) -> str:
        return f"{self.get_category_display()}: {self.content[:60]}"
