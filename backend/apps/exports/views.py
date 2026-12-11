from django.contrib.auth import get_user_model
from django.core import signing
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.recordings.views import get_meeting

from . import services
from .models import ExportStatus, MeetingExport
from .serializers import ExportRequestSerializer, MeetingExportSerializer

User = get_user_model()


def export_payload(request, export: MeetingExport) -> dict:
    data = MeetingExportSerializer(export).data
    if export.status == ExportStatus.READY:
        token = services.download_token(export, request.user)
        # Relative, so it follows whatever host and scheme the browser used (HTTPS behind nginx).
        data["download_url"] = reverse("export-download", args=[token])
    return data


class ExportListView(APIView):
    """
    POST /api/meetings/{id}/exports/ {"file_type": "pdf", "mode": "english", "timestamps": "clock",
    "tz": "Asia/Kolkata"} - prepare a download (reused while the meeting is unchanged).
    Anyone who may view the meeting may download it.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=False)
        data = ExportRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        options = {k: v for k, v in data.validated_data.items() if k != "file_type" and v}
        try:
            export = services.request_export(meeting, data.validated_data["file_type"], options, request.user)
        except services.ExportError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        code = status.HTTP_200_OK if export.status == ExportStatus.READY else status.HTTP_202_ACCEPTED
        return Response(export_payload(request, export), status=code)


class ExportDetailView(APIView):
    """GET /api/meetings/{id}/exports/{export_id}/ - status, and a fresh download link once ready."""

    permission_classes = [IsAuthenticated]

    def get(self, request, meeting_id, export_id):
        meeting = get_meeting(request, meeting_id, edit=False)
        export = get_object_or_404(MeetingExport, meeting=meeting, pk=export_id)
        return Response(export_payload(request, export))


class DownloadView(APIView):
    """
    GET /api/downloads/{token}/ - the file itself. The signed token names the export and the
    user and expires after EXPORT_LINK_SECONDS, so a plain link works for multi-hour recordings
    (the browser streams it to disk) without putting the login token in the URL.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, token):
        try:
            export_id, user_id = services.read_download_token(token)
        except signing.SignatureExpired as exc:
            raise Http404("This download link has expired. Start the download again.") from exc
        except signing.BadSignature as exc:
            raise Http404 from exc
        user = User.objects.filter(pk=user_id, is_active=True).first()
        export = MeetingExport.objects.select_related("meeting").filter(pk=export_id).first()
        if user is None or export is None or export.status != ExportStatus.READY or not export.meeting.can_view(user):
            raise Http404
        path = services.file_absolute(export)
        if not path.exists():
            raise Http404
        audit.record(
            request,
            "export.download",
            user=user,
            target=export.meeting,
            metadata={"file_type": export.file_type, "file": export.file_name, "bytes": export.size_bytes},
        )
        response = FileResponse(
            path.open("rb"), as_attachment=True, filename=export.file_name, content_type=services.content_type(export)
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
