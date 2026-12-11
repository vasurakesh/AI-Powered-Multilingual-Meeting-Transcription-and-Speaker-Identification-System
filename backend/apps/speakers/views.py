from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.recordings.views import get_meeting

from . import services
from .models import Speaker
from .serializers import MergeSerializer, ReassignSerializer, SpeakerSerializer


class SpeakerListView(APIView):
    """GET /api/meetings/{id}/speakers/ - detected speakers with speaking statistics."""

    permission_classes = [IsAuthenticated]

    def get(self, request, meeting_id):
        return Response(services.speaker_list(get_meeting(request, meeting_id, edit=False)))


class SpeakerDetailView(APIView):
    """PATCH /api/meetings/{id}/speakers/{speaker_id}/ {"speaker_name": "Chairman"}"""

    permission_classes = [IsAuthenticated]

    def patch(self, request, meeting_id, speaker_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        speaker = get_object_or_404(Speaker, meeting=meeting, pk=speaker_id)
        old = speaker.speaker_name
        serializer = SpeakerSerializer(speaker, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        metadata = {"speaker": speaker.speaker_code, "from": old, "to": speaker.speaker_name}
        audit.record(request, "speaker.rename", target=meeting, metadata=metadata)
        services.broadcast_speakers(meeting)
        return Response(SpeakerSerializer(speaker, context={"turns": services.turn_counts(meeting)}).data)


class SpeakerMergeView(APIView):
    """POST /api/meetings/{id}/speakers/merge/ {"source": 5, "target": 2} - same person detected twice."""

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        data = MergeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        source = get_object_or_404(Speaker, meeting=meeting, pk=data.validated_data["source"])
        target = get_object_or_404(Speaker, meeting=meeting, pk=data.validated_data["target"])
        if source.pk == target.pk:
            raise ValidationError({"target": "Choose two different speakers."})
        codes = {"source": source.speaker_code, "target": target.speaker_code}
        source_pk = source.pk
        target = services.merge_speakers(meeting, source, target)
        audit.record(request, "speaker.merge", target=meeting, metadata=codes)
        services.broadcast_speakers(meeting, merged={"source": source_pk, "target": target.pk})
        return Response(services.speaker_list(meeting), status=status.HTTP_200_OK)


class SegmentSpeakerView(APIView):
    """
    PATCH /api/meetings/{id}/transcript/{segment_id}/speaker/
    {"speaker": 3} moves one segment to another speaker; {"new_speaker": true} gives it a new one.
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, meeting_id, segment_id):
        from apps.transcription.pipeline import serialize_segment

        meeting = get_meeting(request, meeting_id, edit=True)
        segment = get_object_or_404(meeting.segments, pk=segment_id)
        data = ReassignSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        speaker = None
        if not data.validated_data["new_speaker"] and data.validated_data.get("speaker") is not None:
            speaker = get_object_or_404(Speaker, meeting=meeting, pk=data.validated_data["speaker"])
        old = segment.speaker.speaker_code if segment.speaker else None
        segment = services.reassign_segment(segment, speaker, create_new=data.validated_data["new_speaker"])
        new = segment.speaker.speaker_code if segment.speaker else None
        metadata = {"segment": segment.pk, "from": old, "to": new}
        audit.record(request, "segment.reassign_speaker", target=meeting, metadata=metadata)
        payload = serialize_segment(segment)
        services.broadcast_speakers(meeting)
        from apps.recordings.services import broadcast

        broadcast(meeting, "transcript.segment", payload)
        return Response(payload)
