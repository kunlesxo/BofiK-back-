from django.urls import path

from .views import (
    LocationListCreateView,
    LocationDetailView,
    LocationDeactivateView,
)
from .assignment_views import (
    AssignmentApproveView,
    AssignmentListCreateView,
    AssignmentOptionsView,
    AssignmentRejectView,
    AssignmentRevokeView,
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
    path(
        "assignments/",
        AssignmentListCreateView.as_view(),
        name="assignment-list-create",
    ),
    path(
        "assignments/options/",
        AssignmentOptionsView.as_view(),
        name="assignment-options",
    ),
    path(
        "assignments/<uuid:pk>/approve/",
        AssignmentApproveView.as_view(),
        name="assignment-approve",
    ),
    path(
        "assignments/<uuid:pk>/reject/",
        AssignmentRejectView.as_view(),
        name="assignment-reject",
    ),
    path(
        "assignments/<uuid:pk>/revoke/",
        AssignmentRevokeView.as_view(),
        name="assignment-revoke",
    ),
]
