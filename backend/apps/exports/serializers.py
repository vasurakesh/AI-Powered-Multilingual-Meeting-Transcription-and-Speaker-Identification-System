from rest_framework import serializers

from .models import ExportKind, MeetingExport


class MeetingExportSerializer(serializers.ModelSerializer):
    class Meta:
        model = MeetingExport
        fields = ["id", "file_type", "options", "status", "file_name", "size_bytes", "error", "generated_at"]
        read_only_fields = fields


class ExportRequestSerializer(serializers.Serializer):
    file_type = serializers.ChoiceField(choices=ExportKind.choices)
    mode = serializers.CharField(required=False, allow_blank=True)
    timestamps = serializers.CharField(required=False, allow_blank=True)
    tz = serializers.CharField(required=False, allow_blank=True, max_length=64)
