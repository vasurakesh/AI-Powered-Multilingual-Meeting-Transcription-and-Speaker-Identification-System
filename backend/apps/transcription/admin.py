from django.contrib import admin

from .models import TranscriptSegment


@admin.register(TranscriptSegment)
class TranscriptSegmentAdmin(admin.ModelAdmin):
    list_display = ("meeting", "start_timestamp", "original_language", "original_text", "source")
    list_filter = ("original_language", "source", "is_mixed_language")
    search_fields = ("original_text", "english_text")
