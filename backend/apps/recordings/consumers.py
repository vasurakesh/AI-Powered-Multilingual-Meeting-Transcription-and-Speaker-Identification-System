from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.meetings.models import Meeting

from .services import meeting_group, recording_summary


class MeetingConsumer(AsyncJsonWebsocketConsumer):
    """
    /ws/meetings/<meeting_id>/ - live events for one meeting (recording status and
    chunk arrivals now; transcript segments from Phase 5). Read-only for clients.
    """

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        self.meeting = await self._get_meeting(user, self.scope["url_route"]["kwargs"]["meeting_id"])
        if self.meeting is None:
            await self.close(code=4404)
            return
        self.group = meeting_group(self.meeting)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json({"event": "recording.status", **(await self._summary())})

    async def disconnect(self, code):
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"event": "pong"})

    async def meeting_event(self, message):
        await self.send_json({k: v for k, v in message.items() if k != "type"})

    @database_sync_to_async
    def _get_meeting(self, user, meeting_id):
        return Meeting.objects.visible_to(user).filter(meeting_id=meeting_id).first()

    @database_sync_to_async
    def _summary(self):
        self.meeting.refresh_from_db()
        return recording_summary(self.meeting)
