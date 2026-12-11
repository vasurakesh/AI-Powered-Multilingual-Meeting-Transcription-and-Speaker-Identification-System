from django.contrib import admin

from .models import MeetingExport


@admin.register(MeetingExport)
class MeetingExportAdmin(admin.ModelAdmin):
    list_display = ["meeting", "file_type", "status", "file_name", "size_bytes", "generated_at"]
    list_filter = ["file_type", "status"]
    readonly_fields = [f.name for f in MeetingExport._meta.fields]
