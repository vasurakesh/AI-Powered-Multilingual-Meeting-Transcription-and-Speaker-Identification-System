from django.db import transaction
from django.db.models import F, Max
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import audit
from apps.recordings.views import get_meeting

from . import services
from .models import MeetingMinutes, MinutesItem, MinutesStatus
from .serializers import MeetingMinutesSerializer, MinutesItemSerializer


def _payload(meeting) -> dict:
    minutes = MeetingMinutes.objects.filter(meeting=meeting).prefetch_related("items").first()
    blocker = services.generation_blocker(meeting)
    data = MeetingMinutesSerializer(minutes).data if minutes else {"status": "none", "items": []}
    data["can_generate"] = blocker is None
    data["blocker"] = blocker or ""
    data["ai_available"] = services.use_ai()
    return data


class MinutesView(APIView):
    """
    GET  /api/meetings/{id}/minutes/ - the Minutes of Meeting (status "none" before the first run).
    POST /api/meetings/{id}/minutes/ - generate them from the final transcript (owner or admin).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, meeting_id):
        return Response(_payload(get_meeting(request, meeting_id, edit=False)))

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        try:
            services.request_generation(meeting, request.user)
        except services.MinutesError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        audit.record(request, "minutes.generate", target=meeting)
        return Response(_payload(meeting), status=status.HTTP_202_ACCEPTED)


def _ready_minutes(meeting) -> MeetingMinutes:
    minutes = MeetingMinutes.objects.filter(meeting=meeting).first()
    if minutes is None or minutes.status == MinutesStatus.GENERATING:
        raise ValidationError({"detail": "Wait until the minutes have been generated."})
    return minutes


class MinutesItemListView(APIView):
    """POST /api/meetings/{id}/minutes/items/ - add a row (owner or admin)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, meeting_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        minutes = _ready_minutes(meeting)
        data = MinutesItemSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        last = minutes.items.aggregate(n=Max("position"))["n"] or 0
        item = data.save(minutes=minutes, position=last + 1, is_manually_edited=True)
        minutes.save(update_fields=["updated_at"])
        return Response(MinutesItemSerializer(item).data, status=status.HTTP_201_CREATED)


class MinutesItemDetailView(APIView):
    """PATCH or DELETE /api/meetings/{id}/minutes/items/{item_id}/ (owner or admin)."""

    permission_classes = [IsAuthenticated]

    def _item(self, request, meeting_id, item_id):
        meeting = get_meeting(request, meeting_id, edit=True)
        minutes = _ready_minutes(meeting)
        return minutes, get_object_or_404(MinutesItem, minutes=minutes, pk=item_id)

    def patch(self, request, meeting_id, item_id):
        minutes, item = self._item(request, meeting_id, item_id)
        data = MinutesItemSerializer(item, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        item = data.save(is_manually_edited=True)
        minutes.save(update_fields=["updated_at"])
        return Response(MinutesItemSerializer(item).data)

    def delete(self, request, meeting_id, item_id):
        minutes, item = self._item(request, meeting_id, item_id)
        with transaction.atomic():
            position = item.position
            item.delete()
            minutes.items.filter(position__gt=position).update(position=F("position") - 1)
            minutes.save(update_fields=["updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)
