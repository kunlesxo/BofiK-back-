"""Protection rules for Owner / Director accounts.

Bofik has two Directors with equal power. A Director account may only be
changed by another Director or by a superuser. Staff managers (for example a
General Manager, who holds ``manage_staff``) must not be able to suspend,
terminate, edit or re-role a Director.
"""

from rest_framework import status
from rest_framework.response import Response

from .models import StaffProfile

DIRECTOR_ROLE_NAME = "Owner / Director"


def has_director_role(user):
    """True when the user belongs to the Owner / Director role."""

    return user.groups.filter(name=DIRECTOR_ROLE_NAME).exists()


def count_active_directors():
    """Number of Directors who can currently log in."""

    return (
        StaffProfile.objects.filter(
            status=StaffProfile.Status.ACTIVE,
            user__is_active=True,
            user__groups__name=DIRECTOR_ROLE_NAME,
        )
        .distinct()
        .count()
    )


def director_protection_response(actor, target, *, removing=False):
    """Return an error ``Response`` if ``actor`` may not act on ``target``.

    Returns ``None`` when the action is allowed.

    ``target`` is the StaffProfile being changed. ``removing`` is True for
    actions that take a Director out of service (suspend or terminate).
    """

    if not has_director_role(target.user):
        return None

    if not (actor.is_superuser or has_director_role(actor)):
        # Imported here: notifications depends on this module.
        from apps.notifications.models import Notification
        from apps.notifications.services import (
            actor_label,
            notify_directors,
        )

        notify_directors(
            event_type="security.director_change_blocked",
            category=Notification.Category.SECURITY,
            severity=Notification.Severity.CRITICAL,
            title="Blocked attempt to change a Director account",
            message=(
                f"{actor_label(actor)} tried to change the Director "
                f"account of {actor_label(target.user)}. "
                "The attempt was blocked."
            ),
            actor=actor,
            object_type="staff",
            object_id=target.pk,
        )

        return Response(
            {
                "detail": (
                    "Only a Director or a superuser can change "
                    "a Director account."
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    if removing:
        if target.user_id == actor.id:
            return Response(
                {
                    "detail": (
                        "You cannot suspend or terminate your "
                        "own Director account."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            target.status == StaffProfile.Status.ACTIVE
            and count_active_directors() <= 1
        ):
            return Response(
                {
                    "detail": (
                        "The last active Director cannot be "
                        "suspended or terminated."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    return None
