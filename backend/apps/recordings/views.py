from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.meetings.models import Meeting
from apps.meetings.serializers import MeetingSerializer

from . import services
from .serializers import AudioChunkSerializer, ChunkUploadSerializer, StartSerializer, StopSerializer


def get_meeting(request, meeting_id, *, edit: bool) -> Meeting:
    meeting = get_object_or_404(Meeting.objects.visible_to(request.user), meeting_id=meeting_id)
    if edit and not meeting.can_edit(request.user):
        raise PermissionDenied("Only the meeting owner or an administrator can control the recording.")
    return meeting


class RecordingStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, meeting_id):
        return Response(services.recording_summary(get_meeting(request, meeting_id, edit=False)))


class RecordingControlView(APIView):
    """POST /api/meetings/{id}/recording/{start|pause|resume|stop}/"""

    permission_classes = [IsAuthenticated]
    action = ""

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        if self.action == "start":
            data = StartSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            meeting = services.start_recording(meeting, consent=data.validated_data["consent"])
        elif self.action == "pause":
            meeting = services.pause_recording(meeting)
        elif self.action == "resume":
            meeting = services.resume_recording(meeting)
        elif self.action == "stop":
            data = StopSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            meeting = services.stop_recording(meeting, data.validated_data["final_sequences"])
        audit.record(request, f"recording.{self.action}", target=meeting)
        return Response(
            {
                "meeting": MeetingSerializer(meeting, context={"request": request}).data,
                "recording": services.recording_summary(meeting),
            }
        )


class ChunkListCreateView(generics.ListAPIView):
    """
    GET: chunks received so far. POST (multipart): upload one chunk.
    Uploading the same chunk twice is harmless, so browsers can retry freely.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = AudioChunkSerializer
    parser_classes = [MultiPartParser]

    def get_queryset(self):
        meeting = get_meeting(self.request, self.kwargs["meeting_id"], edit=False)
        return meeting.audio_chunks.select_related("take")

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        data = ChunkUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        upload = v["file"]
        if upload.size > settings.AUDIO_CHUNK_MAX_BYTES:
            return Response({"file": ["Chunk is too large."]}, status=status.HTTP_400_BAD_REQUEST)
        result = services.receive_chunk(
            meeting,
            services.ChunkInput(
                take_index=v["take"],
                sequence=v["sequence"],
                start_offset=v["start_offset"],
                end_offset=v["end_offset"],
                mime_type=v["mime_type"],
                data=upload.read(),
                recorded_at=v.get("recorded_at"),
            ),
        )
        return Response(
            {
                "take": v["take"],
                "sequence": v["sequence"],
                "duplicate": result.duplicate,
                "assembled_through": result.assembled_through,
            },
            status=status.HTTP_200_OK if result.duplicate else status.HTTP_201_CREATED,
        )
