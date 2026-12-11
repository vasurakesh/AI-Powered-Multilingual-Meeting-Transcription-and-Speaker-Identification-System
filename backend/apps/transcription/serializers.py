from rest_framework import serializers

from .models import TranscriptSegment


class TranscriptSegmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = TranscriptSegment
        fields = [
            "id",
            "start_timestamp",
            "end_timestamp",
            "original_language",
            "is_mixed_language",
            "language_probability",
            "original_text",
            "english_text",
            "speaker_id",
            "speaker_is_manual",
            "source",
            "is_final",
            "is_manually_edited",
            "auto_original_text",
            "auto_english_text",
            "edited_by_name",
            "edited_at",
            "created_at",
        ]
        read_only_fields = fields

    edited_by_name = serializers.SerializerMethodField()

    def get_edited_by_name(self, obj) -> str | None:
        return obj.edited_by.username if obj.edited_by_id and obj.edited_by else None


class SegmentEditSerializer(serializers.Serializer):
    original_text = serializers.CharField(max_length=10000, required=False, trim_whitespace=True)
    english_text = serializers.CharField(max_length=10000, required=False, trim_whitespace=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Send original_text and/or english_text.")
        return attrs
