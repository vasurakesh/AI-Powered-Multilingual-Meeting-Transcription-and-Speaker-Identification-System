import re

from django.db.models import Exists, OuterRef, Q
from django.utils.dateparse import parse_date
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from apps.core import audit

from .models import Meeting, MeetingSource
from .permissions import MeetingAccess
from .serializers import MeetingSerializer


class MeetingViewSet(viewsets.ModelViewSet):
    """
    CRUD for meetings, looked up by the public `meeting_id` UUID.
    Users see meetings they own or that are shared with them; administrators see all.
    Query params: `search` (title), `date_from`, `date_to` (YYYY-MM-DD), `status`,
    `source` (recording, upload, dictation or all; dictations are left out unless asked for),
    `transcript` (words said in the meeting, original or English) and `speaker`
    (a speaker's name, or "Person 3").
    """

    serializer_class = MeetingSerializer
    permission_classes = [IsAuthenticated, MeetingAccess]
    lookup_field = "meeting_id"

    def get_queryset(self):
        qs = (
            Meeting.objects.visible_to(self.request.user)
            .select_related("created_by", "upload")
            .prefetch_related("shared_with")
        )
        params = self.request.query_params
        if search := params.get("search"):
            qs = qs.filter(meeting_title__icontains=search)
        if (date_from := parse_date(params.get("date_from") or "")) is not None:
            qs = qs.filter(meeting_date__date__gte=date_from)
        if (date_to := parse_date(params.get("date_to") or "")) is not None:
            qs = qs.filter(meeting_date__date__lte=date_to)
        source = params.get("source")
        if source and source != "all":
            qs = qs.filter(source__in=source.split(","))
        elif not source and self.action == "list":
            # Dictations have their own page; they are not meetings.
            qs = qs.exclude(source=MeetingSource.DICTATION)
        if status := params.get("status"):
            qs = qs.filter(recording_status=status)
        if text := (params.get("transcript") or "").strip():
            from apps.transcription.models import TranscriptSegment

            said = TranscriptSegment.objects.filter(meeting=OuterRef("pk")).filter(
                Q(original_text__icontains=text) | Q(english_text__icontains=text)
            )
            qs = qs.filter(Exists(said))
        if speaker := (params.get("speaker") or "").strip():
            from apps.speakers.models import Speaker

            match = Q(speaker_name__icontains=speaker)
            if numbered := re.fullmatch(r"(?:person|speaker)?\s*(\d{1,3})", speaker, re.IGNORECASE):
                match |= Q(speaker_code=int(numbered.group(1)))
            qs = qs.filter(Exists(Speaker.objects.filter(match, meeting=OuterRef("pk"))))
        return qs

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["transcript_query"] = (self.request.query_params.get("transcript") or "").strip()
        return context

    def perform_create(self, serializer):
        meeting = serializer.save(created_by=self.request.user)
        audit.record(self.request, "meeting.created", target=meeting)

    def perform_update(self, serializer):
        meeting = serializer.save()
        audit.record(self.request, "meeting.updated", target=meeting)

    def perform_destroy(self, instance):
        audit.record(self.request, "meeting.deleted", target=instance, metadata={"title": instance.meeting_title})
        instance.delete()
