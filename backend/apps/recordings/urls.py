from django.urls import path

from .views import (
    ChunkListCreateView,
    DictationCreateView,
    RecordingControlView,
    RecordingStatusView,
    UploadCompleteView,
    UploadCreateView,
    UploadPartView,
)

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
    path("dictations/", DictationCreateView.as_view(), name="dictation-create"),
    path("uploads/", UploadCreateView.as_view(), name="upload-create"),
    path("uploads/<uuid:meeting_id>/", UploadPartView.as_view(), name="upload-part"),
    path("uploads/<uuid:meeting_id>/complete/", UploadCompleteView.as_view(), name="upload-complete"),
]
