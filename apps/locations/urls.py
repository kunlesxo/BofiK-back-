from django.urls import path

from .views import (
    LocationListCreateView,
    LocationDetailView,
    LocationDeactivateView,
)

urlpatterns = [
    path(
        "",
        LocationListCreateView.as_view(),
        name="location-list-create",
    ),
    path(
        "<uuid:pk>/",
        LocationDetailView.as_view(),
        name="location-detail",
    ),
    path(
        "<uuid:pk>/deactivate/",
        LocationDeactivateView.as_view(),
        name="location-deactivate",
    ),
]
