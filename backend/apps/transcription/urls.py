from django.urls import path

from .views import TranscriptView

urlpatterns = [
    path("meetings/<uuid:meeting_id>/transcript/", TranscriptView.as_view(), name="meeting-transcript"),
]
