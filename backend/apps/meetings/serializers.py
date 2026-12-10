from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Meeting

User = get_user_model()


class MeetingSerializer(serializers.ModelSerializer):
    created_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    shared_with = serializers.SlugRelatedField(
        slug_field="username", many=True, queryset=User.objects.filter(is_active=True), required=False
    )
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Meeting
        fields = [
            "meeting_id",
            "meeting_title",
            "description",
            "meeting_date",
            "expected_participants",
            "max_speakers",
            "transcription_mode",
            "recording_consent",
            "start_time",
            "end_time",
            "duration",
            "recording_status",
            "processing_status",
            "audio_status",
            "audio_duration",
            "audio_notes",
            "created_by",
            "shared_with",
            "can_edit",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "meeting_id",
            "start_time",
            "end_time",
            "duration",
            "recording_status",
            "processing_status",
            "audio_status",
            "audio_duration",
            "audio_notes",
            "created_by",
            "can_edit",
            "created_at",
            "updated_at",
        ]
        extra_kwargs = {"max_speakers": {"required": False}}

    def get_can_edit(self, obj) -> bool:
        request = self.context.get("request")
        return bool(request and obj.can_edit(request.user))

    def validate_max_speakers(self, value):
        limit = settings.MEETING_MAX_SPEAKERS_LIMIT
        if value > limit:
            raise serializers.ValidationError(f"Maximum speakers cannot exceed {limit}.")
        return value

    def create(self, validated_data):
        validated_data.setdefault("max_speakers", settings.MEETING_DEFAULT_MAX_SPEAKERS)
        return super().create(validated_data)
