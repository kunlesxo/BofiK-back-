"""Publishing notifications.

``notify_directors`` is the single entry point other apps call. It runs
inside the caller's transaction, so a notification is saved together with
the change it describes and disappears if that change is rolled back.
A failure here must never break the business operation, so it is
contained in its own savepoint and logged.
"""

import logging
import uuid
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction

from .models import Notification

logger = logging.getLogger(__name__)

DIRECTOR_ROLE_NAME = "Owner / Director"


def actor_label(user):
    if user is None:
        return "The system"

    return (
        user.get_full_name().strip()
        or getattr(user, "email", "")
        or "A user"
    )


def format_naira(value):
    if value is None or value == "":
        return "not set"

    try:
        return f"₦{Decimal(str(value)):,.2f}"
    except (InvalidOperation, ValueError):
        return str(value)


def active_director_users(exclude=None):
    """Directors who can currently sign in, optionally minus one user."""

    User = get_user_model()

    queryset = User.objects.filter(
        is_active=True,
        groups__name=DIRECTOR_ROLE_NAME,
        staff_profile__status="ACTIVE",
    ).distinct()

    if exclude is not None and getattr(exclude, "pk", None):
        queryset = queryset.exclude(pk=exclude.pk)

    return queryset


def notify_directors(
    *,
    event_type,
    category,
    title,
    message,
    severity=Notification.Severity.INFO,
    actor=None,
    object_type="",
    object_id="",
    metadata=None,
):
    """Notify every active Director except the person who acted.

    Returns the number of notifications created (0 on failure).
    """

    try:
        with transaction.atomic():
            recipients = list(active_director_users(exclude=actor))

            if not recipients:
                return 0

            event_id = uuid.uuid4()
            name = actor_label(actor) if actor is not None else ""

            rows = [
                Notification(
                    event_id=event_id,
                    recipient=recipient,
                    event_type=event_type,
                    category=category,
                    severity=severity,
                    title=title,
                    message=message,
                    actor=actor if getattr(actor, "pk", None) else None,
                    actor_name=name,
                    object_type=object_type,
                    object_id=str(object_id) if object_id else "",
                    metadata=metadata or {},
                )
                for recipient in recipients
            ]

            Notification.objects.bulk_create(rows)

            return len(rows)
    except Exception:
        logger.exception(
            "Could not create notifications for event %s", event_type
        )

        return 0


def active_group_users(group_name, exclude=None):
    """Active staff in a role group, optionally minus one user."""

    User = get_user_model()

    queryset = User.objects.filter(
        is_active=True,
        groups__name=group_name,
        staff_profile__status="ACTIVE",
    ).distinct()

    if exclude is not None and getattr(exclude, "pk", None):
        queryset = queryset.exclude(pk=exclude.pk)

    return queryset


def notify_group(
    group_name,
    *,
    event_type,
    category,
    title,
    message,
    severity=Notification.Severity.INFO,
    actor=None,
    object_type="",
    object_id="",
    metadata=None,
):
    """Notify every active member of a role group except the actor.

    Returns the number of notifications created (0 on failure).
    """

    try:
        with transaction.atomic():
            recipients = list(active_group_users(group_name, exclude=actor))

            if not recipients:
                return 0

            event_id = uuid.uuid4()
            name = actor_label(actor) if actor is not None else ""

            rows = [
                Notification(
                    event_id=event_id,
                    recipient=recipient,
                    event_type=event_type,
                    category=category,
                    severity=severity,
                    title=title,
                    message=message,
                    actor=actor if getattr(actor, "pk", None) else None,
                    actor_name=name,
                    object_type=object_type,
                    object_id=str(object_id) if object_id else "",
                    metadata=metadata or {},
                )
                for recipient in recipients
            ]

            Notification.objects.bulk_create(rows)

            return len(rows)
    except Exception:
        logger.exception("Could not create group notifications for event %s", event_type)

        return 0



def notify_location_group(
    location,
    group_name,
    *,
    event_type,
    category,
    title,
    message,
    severity=Notification.Severity.INFO,
    actor=None,
    object_type="",
    object_id="",
    metadata=None,
):
    """Notify members of a role group who are assigned to one location (e.g. the branch's stock keepers).

    Returns the number of notifications created (0 on failure).
    """
    from apps.locations.models import StaffLocationAssignment

    try:
        with transaction.atomic():
            User = get_user_model()
            user_ids = (
                StaffLocationAssignment.objects.filter(
                    location=location,
                    status=StaffLocationAssignment.Status.ACTIVE,
                    staff__status="ACTIVE",
                    staff__user__groups__name=group_name,
                )
                .values_list("staff__user_id", flat=True)
                .distinct()
            )
            recipients = list(User.objects.filter(pk__in=list(user_ids), is_active=True))
            if actor is not None and getattr(actor, "pk", None):
                recipients = [r for r in recipients if r.pk != actor.pk]
            if not recipients:
                return 0

            event_id = uuid.uuid4()
            name = actor_label(actor) if actor is not None else ""
            Notification.objects.bulk_create([
                Notification(
                    event_id=event_id,
                    recipient=recipient,
                    event_type=event_type,
                    category=category,
                    severity=severity,
                    title=title,
                    message=message,
                    actor=actor if getattr(actor, "pk", None) else None,
                    actor_name=name,
                    object_type=object_type,
                    object_id=str(object_id) if object_id else "",
                    metadata=metadata or {},
                )
                for recipient in recipients
            ])
            return len(recipients)
    except Exception:
        logger.exception("Could not create location notifications for event %s", event_type)
        return 0
