from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.recordings.services import broadcast, recording_summary
from apps.recordings.views import get_meeting

from . import refine
from .pipeline import serialize_segment
from .serializers import SegmentEditSerializer, TranscriptSegmentSerializer


class TranscriptView(generics.ListAPIView):
    """
    Chronological transcript of a meeting. `?after=<seconds>` returns only later
    segments, so a reconnecting client can catch up without reloading everything.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = TranscriptSegmentSerializer
    pagination_class = None

    def get_queryset(self):
        meeting = get_meeting(self.request, self.kwargs["meeting_id"], edit=False)
        qs = meeting.segments.select_related("edited_by").order_by("start_timestamp", "id")
        after = self.request.query_params.get("after")
        if after:
            try:
                qs = qs.filter(start_timestamp__gt=float(after))
            except ValueError:
                pass
        return qs


class SegmentEditView(APIView):
    """
    PATCH /api/meetings/{id}/transcript/{segment_id}/ {"original_text": "...", "english_text": "..."}
    Corrects a segment's text. The automatic text is kept, so the edit can be reverted, and
    refinement never overwrites an edited segment.
    """

    permission_classes = [IsAuthenticated]

    def patch(self, request, meeting_id, segment_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        segment = get_object_or_404(meeting.segments, pk=segment_id)
        data = SegmentEditSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        original = data.validated_data.get("original_text")
        english = data.validated_data.get("english_text")
        if segment.original_language == "en":  # one text in English: keep both fields identical
            original = english = english if english is not None else original
        if not segment.is_manually_edited:
            segment.auto_original_text = segment.original_text
            segment.auto_english_text = segment.english_text
        if original is not None:
            segment.original_text = original
        if english is not None:
            segment.english_text = english
        segment.is_manually_edited = True
        segment.edited_by = request.user
        segment.edited_at = timezone.now()
        segment.save()
        audit.record(request, "segment.edit", target=meeting, metadata={"segment": segment.pk})
        payload = serialize_segment(segment)
        broadcast(meeting, "transcript.segment", payload)
        return Response(payload)


class SegmentRevertView(APIView):
    """POST /api/meetings/{id}/transcript/{segment_id}/revert/ - back to the automatic text."""

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id, segment_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        segment = get_object_or_404(meeting.segments, pk=segment_id)
        if not segment.is_manually_edited:
            raise ValidationError({"detail": "This segment has not been edited."})
        segment.original_text = segment.auto_original_text
        segment.english_text = segment.auto_english_text
        segment.auto_original_text = segment.auto_english_text = ""
        segment.is_manually_edited = False
        segment.edited_by = None
        segment.edited_at = None
        segment.save()
        audit.record(request, "segment.revert", target=meeting, metadata={"segment": segment.pk})
        payload = serialize_segment(segment)
        broadcast(meeting, "transcript.segment", payload)
        return Response(payload)


class RefineView(APIView):
    """
    POST /api/meetings/{id}/refine/ - run post-meeting refinement again (it also runs
    automatically once the live transcript is complete). Manual edits are kept.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        reason = refine.can_start(meeting)
        if reason or not refine.start_refinement(meeting):
            raise ValidationError({"detail": reason or "Refinement could not be started."})
        audit.record(request, "transcript.refine", target=meeting)
        meeting.refresh_from_db()
        return Response(recording_summary(meeting), status=status.HTTP_202_ACCEPTED)
