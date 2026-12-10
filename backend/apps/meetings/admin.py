from django.contrib import admin

from .models import Meeting


@admin.register(Meeting)
class MeetingAdmin(admin.ModelAdmin):
    list_display = ("meeting_title", "meeting_date", "created_by", "recording_status", "processing_status")
    list_filter = ("recording_status", "processing_status")
    search_fields = ("meeting_title", "meeting_id")
    readonly_fields = ("meeting_id", "created_at", "updated_at")
    filter_horizontal = ("shared_with",)
