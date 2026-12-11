from rest_framework import serializers

from .models import Speaker


class SpeakerSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source="default_label", read_only=True)
    display_name = serializers.CharField(read_only=True)
    turn_count = serializers.SerializerMethodField()

    class Meta:
        model = Speaker
        fields = [
            "id",
            "speaker_code",
            "label",
            "speaker_name",
            "display_name",
            "total_speaking_duration",
            "segment_count",
            "turn_count",
            "created_at",
        ]
        read_only_fields = [f for f in fields if f != "speaker_name"]

    def get_turn_count(self, obj) -> int:
        turns = self.context.get("turns")
        if turns is None:
            return obj.segment_count
        return turns.get(obj.pk, 0)

    def validate_speaker_name(self, value: str) -> str:
        return value.strip()


class MergeSerializer(serializers.Serializer):
    source = serializers.IntegerField(help_text="Speaker to merge away.")
    target = serializers.IntegerField(help_text="Speaker that remains.")


class ReassignSerializer(serializers.Serializer):
    speaker = serializers.IntegerField(required=False, allow_null=True)
    new_speaker = serializers.BooleanField(default=False)

    def validate(self, attrs):
        if not attrs.get("new_speaker") and "speaker" not in attrs:
            raise serializers.ValidationError("Give a speaker, or new_speaker=true.")
        return attrs
