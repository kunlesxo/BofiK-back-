"""
Shared rules for who may use Bofik, who may refresh a session, and who may
change a Director's account.

Login, token refresh and staff management all read these rules here, so
they cannot drift apart.
"""

from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from apps.accounts.models import StaffProfile
from apps.accounts.role_catalog import ROLE_CONFIG

DIRECTOR_ROLE = "Owner / Director"
EXECUTIVE_PORTAL = "executive"
STAFF_PORTAL = "staff"


def get_staff_profile(user):
    return StaffProfile.objects.filter(user=user).first()


def bofik_role_names(user):
    return list(
        user.groups
        .filter(name__in=ROLE_CONFIG.keys())
        .values_list("name", flat=True)
    )


def portal_for_role(role_name):
    return EXECUTIVE_PORTAL if role_name == DIRECTOR_ROLE else STAFF_PORTAL


def staff_access_problem(user):
    """
    Return the reason this user may not use Bofik right now, or None.

    Accounts without a staff profile (customers and merchants) are not
    checked here. Staff must be active and hold exactly one Bofik role.
    """
    profile = get_staff_profile(user)

    if profile is None:
        return None

    if profile.status != StaffProfile.Status.ACTIVE:
        return "This staff account is not active."

    if len(bofik_role_names(user)) != 1:
        return "Your account must have exactly one assigned Bofik staff role."

    return None


def revoke_refresh_tokens(user):
    """Blacklist every refresh token that has been issued to this user."""
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def is_director(user):
    return user.groups.filter(name=DIRECTOR_ROLE).exists()


def may_change_directors(actor):
    """Only a superuser or an active Director may change a Director."""
    if actor.is_superuser:
        return True

    profile = get_staff_profile(actor)

    return (
        profile is not None
        and profile.status == StaffProfile.Status.ACTIVE
        and is_director(actor)
    )


def active_director_ids():
    """
    Lock and return the IDs of active Directors.

    Locking means two Directors cannot remove each other at the same time
    and leave no active Director. Call this inside a transaction.
    """
    return list(
        StaffProfile.objects
        .select_for_update(of=("self",))
        .filter(
            status=StaffProfile.Status.ACTIVE,
            user__groups__name=DIRECTOR_ROLE,
        )
        .values_list("pk", flat=True)
    )


def director_change_problem(actor, profile, change, new_role=None):
    """
    Return (http_status, message) if `actor` may not make this change to a
    Director, or None if the change is allowed or the target is not a Director.

    `change` is one of "suspend", "terminate", "reactivate" or "role".
    `new_role` is the role name being assigned, for "role" changes.
    """
    if not is_director(profile.user):
        return None

    if not may_change_directors(actor):
        return (
            403,
            "Only a Director or a superuser can suspend, terminate, "
            "reactivate or change the role of a Director.",
        )

    removes_director = (
        change in ("suspend", "terminate")
        or (change == "role" and new_role != DIRECTOR_ROLE)
    )

    if (
        removes_director
        and profile.status == StaffProfile.Status.ACTIVE
        and len(active_director_ids()) <= 1
    ):
        return (400, "The last active Director cannot be removed.")

    return None
