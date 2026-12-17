from django.conf import settings
from django.db import models

from apps.meetings.models import Meeting


class ExportKind(models.TextChoices):
    # Transcripts
    PDF = "pdf", "PDF document"
    DOCX = "docx", "Word document"
    TXT = "txt", "Plain text"
    SRT = "srt", "Subtitles (SRT)"
    JSON = "json", "Structured data (JSON)"
    # Audio
    WAV = "wav", "Recording (WAV)"
    MP3 = "mp3", "Recording (MP3)"
    ORIGINAL = "original", "Original browser recording"
    # Minutes of Meeting (apps.minutes)
    MOM_XLSX = "mom_xlsx", "Minutes of Meeting (Excel)"
    MOM_DOCX = "mom_docx", "Minutes of Meeting (Word)"


TRANSCRIPT_KINDS = {ExportKind.PDF, ExportKind.DOCX, ExportKind.TXT, ExportKind.SRT, ExportKind.JSON}
AUDIO_KINDS = {ExportKind.WAV, ExportKind.MP3, ExportKind.ORIGINAL}
MINUTES_KINDS = {ExportKind.MOM_XLSX, ExportKind.MOM_DOCX}


class ExportStatus(models.TextChoices):
    PENDING = "pending", "Being prepared"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class MeetingExport(models.Model):
    """
    A downloadable file made from a meeting: a transcript document or an audio file.
    Files live under EXPORTS_ROOT and are reused while the meeting has not changed
    (`fingerprint`); a changed transcript or speaker name produces a new file.
    """

    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="exports")
    file_type = models.CharField(max_length=16, choices=ExportKind.choices)
    options = models.JSONField(default=dict, blank=True, help_text="Display mode, timestamps and time zone.")
    fingerprint = models.CharField(max_length=64, help_text="Hash of the content the file was made from.")
    status = models.CharField(max_length=16, choices=ExportStatus.choices, default=ExportStatus.PENDING)
    file_path = models.CharField(max_length=512, blank=True, help_text="Relative to EXPORTS_ROOT or RECORDINGS_ROOT.")
    in_recordings = models.BooleanField(default=False, help_text="file_path points into RECORDINGS_ROOT.")
    file_name = models.CharField(max_length=255, blank=True, help_text="Name offered to the browser.")
    size_bytes = models.BigIntegerField(null=True, blank=True)
    error = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    generated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["meeting", "file_type", "fingerprint"], name="export_lookup_idx")]

    def __str__(self) -> str:
        return f"{self.meeting_id} {self.file_type} ({self.status})"
