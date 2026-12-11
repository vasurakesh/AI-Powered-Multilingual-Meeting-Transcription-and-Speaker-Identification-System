from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.meetings.models import Meeting

from . import services


class AnalyticsOverviewView(APIView):
    """GET /api/analytics/?date_from=&date_to= — totals, monthly trend and recent meetings the user can see."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        params = request.query_params
        return Response(
            services.overview(
                request.user,
                parse_date(params.get("date_from") or ""),
                parse_date(params.get("date_to") or ""),
            )
        )


class MeetingAnalyticsView(APIView):
    """GET /api/analytics/meetings/{id}/ — speaker-wise statistics for one meeting."""

    permission_classes = [IsAuthenticated]

    def get(self, request, meeting_id):
        meeting = get_object_or_404(Meeting.objects.visible_to(request.user), meeting_id=meeting_id)
        return Response(services.meeting_speakers(meeting))
