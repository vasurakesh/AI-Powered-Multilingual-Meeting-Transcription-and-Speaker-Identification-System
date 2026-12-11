from django.urls import path

from .views import DownloadView, ExportDetailView, ExportListView

urlpatterns = [
    path("meetings/<uuid:meeting_id>/exports/", ExportListView.as_view(), name="meeting-exports"),
    path("meetings/<uuid:meeting_id>/exports/<int:export_id>/", ExportDetailView.as_view(), name="meeting-export"),
    path("downloads/<str:token>/", DownloadView.as_view(), name="export-download"),
]
