from django.urls import path

from .views import (
    RefineView,
    RetranscribeView,
    SegmentEditView,
    SegmentRevertView,
    TranscriptionModelsView,
    TranscriptView,
)

urlpatterns = [
    path("meetings/<uuid:meeting_id>/transcript/", TranscriptView.as_view(), name="meeting-transcript"),
    path("meetings/<uuid:meeting_id>/transcript/<int:segment_id>/", SegmentEditView.as_view(), name="segment-edit"),
    path(
        "meetings/<uuid:meeting_id>/transcript/<int:segment_id>/revert/",
        SegmentRevertView.as_view(),
        name="segment-revert",
    ),
    path("meetings/<uuid:meeting_id>/refine/", RefineView.as_view(), name="meeting-refine"),
    path("meetings/<uuid:meeting_id>/retranscribe/", RetranscribeView.as_view(), name="meeting-retranscribe"),
    path("transcription/models/", TranscriptionModelsView.as_view(), name="transcription-models"),
]
