
from django.urls import path

from .views import (
    CustomerListView,
    CustomerDetailView,
    CustomerNotesView,
    CustomerRestrictionView,
    CustomerRestrictionRevokeView,
)

urlpatterns = [
    path("", CustomerListView.as_view(), name="customer-list"),
    path("<uuid:pk>/", CustomerDetailView.as_view(), name="customer-detail"),
    path(
        "<uuid:customer_id>/notes/",
        CustomerNotesView.as_view(),
        name="customer-notes",
    ),
    path(
        "<uuid:customer_id>/restrictions/",
        CustomerRestrictionView.as_view(),
        name="customer-restrictions",
    ),
    path(
        "restrictions/<uuid:restriction_id>/revoke/",
        CustomerRestrictionRevokeView.as_view(),
        name="customer-restriction-revoke",
    ),
]
