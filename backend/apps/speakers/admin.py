from django.contrib import admin

from .models import Speaker


@admin.register(Speaker)
class SpeakerAdmin(admin.ModelAdmin):
    list_display = ("meeting", "speaker_code", "speaker_name", "segment_count", "total_speaking_duration")
    search_fields = ("speaker_name",)
    readonly_fields = ("voice_profile_seconds", "total_speaking_duration", "segment_count")
