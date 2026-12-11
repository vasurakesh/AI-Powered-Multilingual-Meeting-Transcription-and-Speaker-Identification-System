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
            "created_at",
        ]
        read_only_fields = fields
