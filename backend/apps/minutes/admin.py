from django.contrib import admin

from .models import MeetingMinutes, MinutesItem


class MinutesItemInline(admin.TabularInline):
    model = MinutesItem
    extra = 0
    fields = ["position", "category", "content", "person", "due_text", "due_at", "raised_at", "is_manually_edited"]


@admin.register(MeetingMinutes)
class MeetingMinutesAdmin(admin.ModelAdmin):
    list_display = ["meeting", "status", "method", "model_name", "generated_at"]
    list_filter = ["status", "method"]
    inlines = [MinutesItemInline]
