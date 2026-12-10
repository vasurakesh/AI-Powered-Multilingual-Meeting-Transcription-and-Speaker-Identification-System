from django.urls import path

from apps.core.consumers import PingConsumer
from apps.recordings.consumers import MeetingConsumer

websocket_urlpatterns = [
    path("ws/ping/", PingConsumer.as_asgi()),
    path("ws/meetings/<uuid:meeting_id>/", MeetingConsumer.as_asgi()),
]
