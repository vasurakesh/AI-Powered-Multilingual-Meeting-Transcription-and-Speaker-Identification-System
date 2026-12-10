from django.urls import path

from .views import ChunkListCreateView, RecordingControlView, RecordingStatusView

urlpatterns = [
    path("meetings/<uuid:meeting_id>/recording/", RecordingStatusView.as_view(), name="recording-status"),
    *[
        path(
            f"meetings/<uuid:meeting_id>/recording/{action}/",
            RecordingControlView.as_view(action=action),
            name=f"recording-{action}",
        )
        for action in ("start", "pause", "resume", "stop")
    ],
    path("meetings/<uuid:meeting_id>/chunks/", ChunkListCreateView.as_view(), name="recording-chunks"),
]
