from django.urls import path

from .views import SegmentSpeakerView, SpeakerDetailView, SpeakerListView, SpeakerMergeView

urlpatterns = [
    path("meetings/<uuid:meeting_id>/speakers/", SpeakerListView.as_view(), name="meeting-speakers"),
    path("meetings/<uuid:meeting_id>/speakers/merge/", SpeakerMergeView.as_view(), name="meeting-speakers-merge"),
    path("meetings/<uuid:meeting_id>/speakers/<int:speaker_id>/", SpeakerDetailView.as_view(), name="meeting-speaker"),
    path(
        "meetings/<uuid:meeting_id>/transcript/<int:segment_id>/speaker/",
        SegmentSpeakerView.as_view(),
        name="segment-speaker",
    ),
]
