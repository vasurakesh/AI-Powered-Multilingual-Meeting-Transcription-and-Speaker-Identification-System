from rest_framework import serializers

from .models import AudioChunk


class ChunkUploadSerializer(serializers.Serializer):
    take = serializers.IntegerField(min_value=1, max_value=10_000)
    sequence = serializers.IntegerField(min_value=0, max_value=10_000_000)
    start_offset = serializers.FloatField(min_value=0)
    end_offset = serializers.FloatField(min_value=0)
    mime_type = serializers.CharField(max_length=100)
    recorded_at = serializers.DateTimeField(required=False)
    file = serializers.FileField()

    def validate(self, attrs):
        if attrs["end_offset"] < attrs["start_offset"]:
            raise serializers.ValidationError({"end_offset": "Must not be before start_offset."})
        return attrs


class StartSerializer(serializers.Serializer):
    consent = serializers.BooleanField(default=False)


class StopSerializer(serializers.Serializer):
    final_sequences = serializers.DictField(
        child=serializers.IntegerField(min_value=-1),
        required=False,
        default=dict,
        help_text="Take index -> last chunk sequence produced by the browser.",
    )

    def validate_final_sequences(self, value):
        try:
            return {int(k): v for k, v in value.items() if v >= 0}
        except (TypeError, ValueError) as exc:
            raise serializers.ValidationError("Keys must be take numbers.") from exc


class AudioChunkSerializer(serializers.ModelSerializer):
    take = serializers.IntegerField(source="take.index")

    class Meta:
        model = AudioChunk
        fields = [
            "take",
            "chunk_sequence",
            "start_timestamp",
            "end_timestamp",
            "recorded_at",
            "size_bytes",
            "processing_status",
            "created_at",
        ]
