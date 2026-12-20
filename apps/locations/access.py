
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import StaffProfile
from apps.locations.models import (
    OrganizationalLocation,
    StaffLocationAssignment,
)


def get_active_staff(user):
    """Return the active staff profile for an authenticated user."""

    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.is_superuser:
        return None

    try:
        staff = StaffProfile.objects.get(user=user)
    except StaffProfile.DoesNotExist:
        raise PermissionDenied(
            "This account does not have a Bofik staff profile."
        )

    if staff.status != "ACTIVE":
        raise PermissionDenied("Your staff account is not active.")

    return staff


def user_has_staff_permission(user, permission):
    """Check whether the user has a specific staff permission."""

    if not user or not user.is_authenticated:
        return False

    if user.is_superuser:
        return True

    staff = get_active_staff(user)

    if not staff:
        return False

    if "." not in permission:
        permission = f"accounts.{permission}"

    return user.has_perm(permission)


def get_accessible_locations(user):
    """Return all locations accessible to the authenticated user."""

    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if user.is_superuser:
        return OrganizationalLocation.objects.all()

    staff = get_active_staff(user)

    if user.has_perm("locations.view_all_locations"):
        return OrganizationalLocation.objects.all()

    today = timezone.localdate()

    assignments = StaffLocationAssignment.objects.filter(
        staff=staff,
        status=StaffLocationAssignment.Status.ACTIVE,
        start_date__lte=today,
    ).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=today)
    )

    return OrganizationalLocation.objects.filter(
        id__in=assignments.values_list("location_id", flat=True)
    )


def user_can_access_location(user, location, allow_global_view=True):
    """
    Check whether a user can access a particular location.

    Global visibility is allowed for read access by default.
    Operational actions should use allow_global_view=False.
    """

    if not user or not user.is_authenticated:
        return False

    if user.is_superuser:
        return True

    try:
        staff = get_active_staff(user)
    except PermissionDenied:
        return False

    if allow_global_view and user.has_perm(
        "locations.view_all_locations"
    ):
        return True

    today = timezone.localdate()

    return StaffLocationAssignment.objects.filter(
        staff=staff,
        location=location,
        status=StaffLocationAssignment.Status.ACTIVE,
        start_date__lte=today,
    ).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=today)
    ).exists()


def require_location_permission(
    user,
    location,
    permission,
    allow_global_view=False,
):
    """
    Require both a staff permission and location access.

    Global visibility does not automatically grant operational
    authority at every location.
    """

    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if not user_has_staff_permission(user, permission):
        raise PermissionDenied(
            "You do not have the required staff permission."
        )

    if not user_can_access_location(
        user,
        location,
        allow_global_view=allow_global_view,
    ):
        raise PermissionDenied(
            "You are not authorised to access this location."
        )

    if location.status != OrganizationalLocation.Status.ACTIVE:
        raise PermissionDenied("This location is not active.")

    return True
