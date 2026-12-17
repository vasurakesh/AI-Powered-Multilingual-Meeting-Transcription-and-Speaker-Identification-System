from rest_framework import serializers

from . import services
from .models import ItemCategory, MeetingMinutes, MinutesItem, MinutesStatus


class MinutesItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = MinutesItem
        fields = [
            "id",
            "position",
            "category",
            "content",
            "person",
            "due_text",
            "due_at",
            "due_has_time",
            "raised_at",
            "source_start",
            "speaker_label",
            "is_manually_edited",
        ]
        read_only_fields = ["id", "raised_at", "source_start", "speaker_label", "is_manually_edited"]

    def validate_content(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Write what the point is.")
        return value

    def validate(self, attrs):
        # A deadline picked by hand replaces the words it was worked out from.
        if "due_at" in attrs:
            attrs.setdefault("due_text", "")
            if attrs["due_at"] is None:
                attrs["due_has_time"] = False
        return attrs


class MinutesStatusSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    error = serializers.SerializerMethodField()

    class Meta:
        model = MeetingMinutes
        fields = ["status", "progress", "method", "model_name", "error", "requested_at", "generated_at"]

    def get_status(self, obj) -> str:
        return MinutesStatus.FAILED if services.is_interrupted(obj) else obj.status

    def get_error(self, obj) -> str:
        if services.is_interrupted(obj):
            return "Generating the minutes was interrupted (the worker restarted). Generate them again."
        return obj.error


class MeetingMinutesSerializer(MinutesStatusSerializer):
    items = MinutesItemSerializer(many=True, read_only=True)
    transcript_changed = serializers.SerializerMethodField()
    counts = serializers.SerializerMethodField()

    class Meta(MinutesStatusSerializer.Meta):
        fields = [*MinutesStatusSerializer.Meta.fields, "transcript_changed", "counts", "items"]

    def get_transcript_changed(self, obj) -> bool:
        if obj.status != MinutesStatus.READY or not obj.transcript_version:
            return False
        return obj.transcript_version != services.transcript_version(obj.meeting)

    def get_counts(self, obj) -> dict:
        items = list(obj.items.all())
        return {
            "action": sum(1 for i in items if i.category == ItemCategory.ACTION),
            "info": sum(1 for i in items if i.category == ItemCategory.INFO),
        }
