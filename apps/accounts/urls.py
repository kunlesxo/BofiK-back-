
from django.urls import path

from apps.accounts.auth_views import (
    BofikTokenObtainPairView,
    LogoutView,
    StaffMeView,
)

from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    CustomerRegistrationView,
    CustomerProfileView,
    StaffListCreateView,
    StaffDetailView,
    StaffRoleListView,
    StaffRoleAssignmentView,
    StaffStatusView,
    StaffAuditHistoryView,
)

urlpatterns = [
    # Customer account
    path(
        "register/",
        CustomerRegistrationView.as_view(),
        name="customer-register",
    ),
    path(
        "me/",
        CustomerProfileView.as_view(),
        name="customer-profile",
    ),

    # Authenticated staff profile
    path(
        "staff/me/",
        StaffMeView.as_view(),
        name="staff-me",
    ),

    # Staff management
    path(
        "staff/",
        StaffListCreateView.as_view(),
        name="staff-list-create",
    ),
    path(
        "staff/roles/",
        StaffRoleListView.as_view(),
        name="staff-role-list",
    ),
    path(
        "staff/<uuid:staff_id>/",
        StaffDetailView.as_view(),
        name="staff-detail",
    ),
    path(
        "staff/<uuid:staff_id>/roles/",
        StaffRoleAssignmentView.as_view(),
        name="staff-role-assignment",
    ),
    path(
        "staff/<uuid:staff_id>/status/",
        StaffStatusView.as_view(),
        name="staff-status",
    ),
    path(
        "staff/<uuid:staff_id>/audit/",
        StaffAuditHistoryView.as_view(),
        name="staff-audit-history",
    ),

    # Authentication
    path(
        "token/",
        BofikTokenObtainPairView.as_view(),
        name="token_obtain_pair",
    ),
    path(
        "token/refresh/",
        TokenRefreshView.as_view(),
        name="token_refresh",
    ),
    path(
        "logout/",
        LogoutView.as_view(),
        name="logout",
    ),
]