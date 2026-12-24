
from django.urls import path

from apps.accounts.auth_views import (
    BofikTokenObtainPairView,
    LogoutView,
    StaffMeView,
)

from rest_framework_simplejwt.views import TokenRefreshView

from .director_views import (
    DirectorInvitationAcceptView,
    DirectorInvitationListCreateView,
    DirectorInvitationRevokeView,
    DirectorInvitationVerifyView,
)
from .staff_invitations import (
    StaffInvitationAcceptView,
    StaffInvitationListCreateView,
    StaffInvitationRevokeView,
    StaffInvitationVerifyView,
)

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

from .presence import MyPhotoView, StaffOnlineView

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
    path("staff/online/", StaffOnlineView.as_view(), name="staff-online"),
    path("staff/me/photo/", MyPhotoView.as_view(), name="staff-my-photo"),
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

    # Director invitations
    path(
        "director/invitations/",
        DirectorInvitationListCreateView.as_view(),
        name="director-invitation-list-create",
    ),
    path(
        "director/invitations/verify/",
        DirectorInvitationVerifyView.as_view(),
        name="director-invitation-verify",
    ),
    path(
        "director/invitations/accept/",
        DirectorInvitationAcceptView.as_view(),
        name="director-invitation-accept",
    ),
    path(
        "director/invitations/<uuid:invitation_id>/revoke/",
        DirectorInvitationRevokeView.as_view(),
        name="director-invitation-revoke",
    ),
    # Staff one-time sign-up codes
    path(
        "staff/invitations/",
        StaffInvitationListCreateView.as_view(),
        name="staff-invitation-list-create",
    ),
    path(
        "staff/invitations/verify/",
        StaffInvitationVerifyView.as_view(),
        name="staff-invitation-verify",
    ),
    path(
        "staff/invitations/accept/",
        StaffInvitationAcceptView.as_view(),
        name="staff-invitation-accept",
    ),
    path(
        "staff/invitations/<uuid:invitation_id>/revoke/",
        StaffInvitationRevokeView.as_view(),
        name="staff-invitation-revoke",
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