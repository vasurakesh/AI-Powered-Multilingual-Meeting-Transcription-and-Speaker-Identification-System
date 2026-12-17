from django.urls import path

from .views import MinutesItemDetailView, MinutesItemListView, MinutesView

urlpatterns = [
    path("meetings/<uuid:meeting_id>/minutes/", MinutesView.as_view(), name="meeting-minutes"),
    path("meetings/<uuid:meeting_id>/minutes/items/", MinutesItemListView.as_view(), name="meeting-minutes-items"),
    path(
        "meetings/<uuid:meeting_id>/minutes/items/<int:item_id>/",
        MinutesItemDetailView.as_view(),
        name="meeting-minutes-item",
    ),
]
