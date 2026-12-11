from django.urls import path

from .views import AuditLogListView, LivenessView, ReadinessView, SystemOverviewView

urlpatterns = [
    path("health/live/", LivenessView.as_view(), name="health-live"),
    path("health/ready/", ReadinessView.as_view(), name="health-ready"),
    path("audit-logs/", AuditLogListView.as_view(), name="audit-log-list"),
    path("system/", SystemOverviewView.as_view(), name="system-overview"),
]
