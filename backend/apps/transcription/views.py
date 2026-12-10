from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from apps.recordings.views import get_meeting

from .serializers import TranscriptSegmentSerializer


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
        qs = meeting.segments.order_by("start_timestamp", "id")
        after = self.request.query_params.get("after")
        if after:
            try:
                qs = qs.filter(start_timestamp__gt=float(after))
            except ValueError:
                pass
        return qs
