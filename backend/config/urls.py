from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.core.urls")),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/", include("apps.meetings.urls")),
    path("api/", include("apps.recordings.urls")),
    path("api/", include("apps.transcription.urls")),
    path("api/", include("apps.speakers.urls")),
    path("api/", include("apps.exports.urls")),
    path("api/", include("apps.analytics.urls")),
    path("api/", include("apps.minutes.urls")),
]
