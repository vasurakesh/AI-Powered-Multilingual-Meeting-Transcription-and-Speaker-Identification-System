from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.meetings.models import Meeting, MeetingSource
from apps.meetings.serializers import MeetingSerializer

from . import services
from . import upload as upload_service
from .models import AudioUpload
from .serializers import (
    AudioChunkSerializer,
    ChunkUploadSerializer,
    DictationCreateSerializer,
    StartSerializer,
    StopSerializer,
    UploadCreateSerializer,
)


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


class UploadCreateView(APIView):
    """
    POST /api/uploads/ {"file_name", "size_bytes", "whisper_model", "title"?, "max_speakers"?}
    Starts the transcription of an audio file: creates its meeting and returns where to send the file.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = UploadCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        upload = upload_service.create_upload(request.user, **data.validated_data)
        audit.record(
            request,
            "upload.created",
            target=upload.meeting,
            metadata={"file": upload.file_name, "bytes": upload.size_bytes, "model": upload.whisper_model},
        )
        return Response(
            {
                "meeting": MeetingSerializer(upload.meeting, context={"request": request}).data,
                "upload": upload_service.upload_summary(upload),
            },
            status=status.HTTP_201_CREATED,
        )


class UploadPartView(APIView):
    """
    GET /api/uploads/{id}/ - how much of the file the server has (to continue an upload).
    PUT /api/uploads/{id}/?offset=N - the next part of the file as the raw request body.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = []  # the body is read as a stream, never parsed or held in memory

    def _upload(self, request, meeting_id, *, edit: bool) -> AudioUpload:
        meeting = get_meeting(request, meeting_id, edit=edit)
        return get_object_or_404(AudioUpload, meeting=meeting)

    def get(self, request, meeting_id):
        return Response(upload_service.upload_summary(self._upload(request, meeting_id, edit=False)))

    def put(self, request, meeting_id):
        upload = self._upload(request, meeting_id, edit=True)
        try:
            offset = int(request.query_params.get("offset", ""))
        except ValueError:
            return Response({"offset": ["Give the byte offset of this part."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            upload = upload_service.append_part(upload, offset, request.stream)
        except upload_service.UploadConflict as exc:
            return Response(exc.summary, status=status.HTTP_409_CONFLICT)
        return Response(upload_service.upload_summary(upload))


class UploadCompleteView(APIView):
    """POST /api/uploads/{id}/complete/ - every part is in: convert and transcribe the file."""

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        upload = upload_service.complete_upload(get_object_or_404(AudioUpload, meeting=meeting))
        audit.record(request, "upload.completed", target=meeting, metadata={"file": upload.file_name})
        meeting.refresh_from_db()
        return Response(services.recording_summary(meeting), status=status.HTTP_202_ACCEPTED)


class DictationCreateView(APIView):
    """
    POST /api/dictations/ {"title"?, "transcription_mode"?}
    A dictation is a one-person recording with no meeting details to fill in. It is stored as a
    meeting (source=dictation, one speaker), so live transcription, refinement and downloads are
    the meeting ones. Record it with the usual /api/meetings/{id}/recording/ and chunk endpoints.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = DictationCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        now = timezone.now()
        title = data.validated_data["title"].strip() or f"Dictation {timezone.localtime(now):%d %b %Y %H:%M}"
        meeting = Meeting.objects.create(
            meeting_title=title[:255],
            meeting_date=now,
            expected_participants=1,
            max_speakers=1,
            transcription_mode=data.validated_data["transcription_mode"],
            source=MeetingSource.DICTATION,
            recording_consent=True,  # the person recording is the only speaker
            created_by=request.user,
        )
        audit.record(request, "dictation.created", target=meeting)
        return Response(MeetingSerializer(meeting, context={"request": request}).data, status=status.HTTP_201_CREATED)
