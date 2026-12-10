from django.contrib import admin

from .models import AudioChunk, RecordingTake


@admin.register(RecordingTake)
class RecordingTakeAdmin(admin.ModelAdmin):
    list_display = ("meeting", "index", "mime_type", "next_sequence", "final_sequence", "duration")
    readonly_fields = [f.name for f in RecordingTake._meta.fields]


@admin.register(AudioChunk)
class AudioChunkAdmin(admin.ModelAdmin):
    list_display = ("meeting", "take", "chunk_sequence", "start_timestamp", "end_timestamp", "processing_status")
    list_filter = ("processing_status",)
    readonly_fields = [f.name for f in AudioChunk._meta.fields]
