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
    transcript_match = serializers.SerializerMethodField()
    upload = serializers.SerializerMethodField()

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
            "source",
            "upload",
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
            "transcript_match",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "meeting_id",
            "source",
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

    def get_upload(self, obj) -> dict | None:
        """For an uploaded audio file: its name and the Whisper model chosen for it."""
        if obj.source != "upload":
            return None
        upload = getattr(obj, "upload", None)
        if upload is None:
            return None
        return {"file_name": upload.file_name, "whisper_model": upload.whisper_model, "status": upload.status}

    def get_transcript_match(self, obj) -> dict | None:
        """With `?transcript=`: the first place the words were said, for the meeting list."""
        query = self.context.get("transcript_query")
        if not query:
            return None
        from django.db.models import Q

        segment = (
            obj.segments.filter(Q(original_text__icontains=query) | Q(english_text__icontains=query))
            .select_related("speaker")
            .order_by("start_timestamp", "id")
            .first()
        )
        if segment is None:
            return None
        text = segment.original_text if query.lower() in segment.original_text.lower() else segment.english_text
        return {
            "segment_id": segment.pk,
            "start": segment.start_timestamp,
            "speaker": segment.speaker.display_name if segment.speaker else None,
            "text": text,
        }

    def validate_max_speakers(self, value):
        limit = settings.MEETING_MAX_SPEAKERS_LIMIT
        if value > limit:
            raise serializers.ValidationError(f"Maximum speakers cannot exceed {limit}.")
        return value

    def create(self, validated_data):
        validated_data.setdefault("max_speakers", settings.MEETING_DEFAULT_MAX_SPEAKERS)
        return super().create(validated_data)
