from django.urls import path

from .views import AnalyticsOverviewView, MeetingAnalyticsView

urlpatterns = [
    path("analytics/", AnalyticsOverviewView.as_view(), name="analytics"),
    path("analytics/meetings/<uuid:meeting_id>/", MeetingAnalyticsView.as_view(), name="meeting-analytics"),
]
