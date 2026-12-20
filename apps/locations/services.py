
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.models import StaffProfile
from apps.locations.access import user_has_staff_permission
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors
from apps.locations.models import (
    LocationAuditLog,
    OrganizationalLocation,
    StaffLocationAssignment,
)


LOCATION_EDITABLE_FIELDS = {
    "code",
    "name",
    "location_type",
    "address",
    "city",
    "state",
    "country",
}


def _require_location_management_permission(user, location_type):
    """Require general and location-type-specific management permissions."""

    if not user_has_staff_permission(user, "locations.manage_locations"):
        raise PermissionDenied(
            "You do not have permission to manage locations."
        )

    specific_permissions = {
        OrganizationalLocation.LocationType.BRANCH:
            "locations.manage_branches",
        OrganizationalLocation.LocationType.WAREHOUSE:
            "locations.manage_warehouses",
    }

    specific_permission = specific_permissions.get(location_type)

    if specific_permission and not user_has_staff_permission(
        user, specific_permission
    ):
        raise PermissionDenied(
            "You do not have permission to manage this location type."
        )


def _get_active_manager(manager_id):
    """Return an active staff member who can manage a location."""

    if manager_id is None:
        return None

    try:
        manager = StaffProfile.objects.select_for_update().get(
            pk=manager_id
        )
    except StaffProfile.DoesNotExist:
        raise ValidationError({
            "manager": "The selected staff member does not exist."
        })

    if manager.status != StaffProfile.Status.ACTIVE:
        raise ValidationError({
            "manager": "The selected staff member is not active."
        })

    return manager


def _get_active_parent(parent_id):
    """Return an active parent location."""

    if parent_id is None:
        return None

    try:
        parent = OrganizationalLocation.objects.select_for_update().get(
            pk=parent_id
        )
    except OrganizationalLocation.DoesNotExist:
        raise ValidationError({
            "parent": "The selected parent location does not exist."
        })

    if parent.status != OrganizationalLocation.Status.ACTIVE:
        raise ValidationError({
            "parent": "The parent location is not active."
        })

    return parent


def _validate_parent_hierarchy(location, parent):
    """Prevent a location from becoming its own ancestor."""

    if parent is None:
        return

    current_parent = parent
    visited = set()

    while current_parent is not None:
        if location and current_parent.pk == location.pk:
            raise ValidationError({
                "parent": (
                    "A location cannot be placed under itself "
                    "or one of its descendants."
                )
            })

        if current_parent.pk in visited:
            raise ValidationError({
                "parent": "The existing location hierarchy contains a cycle."
            })

        visited.add(current_parent.pk)
        current_parent = current_parent.parent


def _location_snapshot(location):
    """Capture important location values for audit history."""

    return {
        "code": location.code,
        "name": location.name,
        "location_type": location.location_type,
        "parent_id": (
            str(location.parent_id) if location.parent_id else None
        ),
        "manager_id": (
            str(location.manager_id) if location.manager_id else None
        ),
        "address": location.address,
        "city": location.city,
        "state": location.state,
        "country": location.country,
        "status": location.status,
    }


@transaction.atomic
def create_location(
    *,
    user,
    code,
    name,
    location_type,
    address,
    city,
    state,
    country="Nigeria",
    parent_id=None,
    manager_id=None,
):
    """Create a head office, warehouse or branch."""

    valid_types = [
        choice[0]
        for choice in OrganizationalLocation.LocationType.choices
    ]

    if location_type not in valid_types:
        raise ValidationError({
            "location_type": "Select a valid location type."
        })

    _require_location_management_permission(user, location_type)

    parent = _get_active_parent(parent_id)

    if location_type == OrganizationalLocation.LocationType.BRANCH:
        active_head_office_exists = OrganizationalLocation.objects.filter(
            location_type=OrganizationalLocation.LocationType.HEAD_OFFICE,
            status=OrganizationalLocation.Status.ACTIVE,
        ).exists()

        if not active_head_office_exists:
            raise ValidationError({
                "parent": (
                    "A Head Office must be created before a branch can be created."
                )
            })

        if parent is None:
            raise ValidationError({
                "parent": "Select the Head Office this branch belongs to."
            })

        if parent.location_type != OrganizationalLocation.LocationType.HEAD_OFFICE:
            raise ValidationError({
                "parent": "A branch must belong directly to a Head Office."
            })

    manager = _get_active_manager(manager_id)

    location = OrganizationalLocation(
        code=code,
        name=name,
        location_type=location_type,
        parent=parent,
        manager=manager,
        address=address,
        city=city,
        state=state,
        country=country,
        created_by=user,
    )

    _validate_parent_hierarchy(location, parent)
    location.full_clean()
    location.save()

    LocationAuditLog.objects.create(
        location=location,
        performed_by=user,
        action=LocationAuditLog.Action.LOCATION_CREATED,
        reference=location.code,
        details={
            "location": _location_snapshot(location),
        },
    )

    notify_directors(
        event_type="location.created",
        category=Notification.Category.LOCATIONS,
        title=f"New {location.get_location_type_display().lower()}",
        message=(
            f"{actor_label(user)} created the "
            f"{location.get_location_type_display().lower()} "
            f"{location.name} ({location.code})."
        ),
        actor=user,
        object_type="location",
        object_id=location.pk,
        metadata={"code": location.code, "name": location.name},
    )

    return location


@transaction.atomic
def update_location(*, user, location_id, **changes):
    """Update an existing location and record before/after audit history."""

    try:
        location = OrganizationalLocation.objects.select_for_update().get(
            pk=location_id
        )
    except OrganizationalLocation.DoesNotExist:
        raise ValidationError("The requested location does not exist.")

    _require_location_management_permission(
        user, location.location_type
    )

    allowed_fields = LOCATION_EDITABLE_FIELDS | {
        "parent_id",
        "manager_id",
    }

    invalid_fields = set(changes.keys()) - allowed_fields

    if invalid_fields:
        raise ValidationError({
            "fields": (
                "These fields cannot be updated through this service: "
                + ", ".join(sorted(invalid_fields))
            )
        })

    if not changes:
        raise ValidationError("No changes were supplied.")

    new_type = changes.get("location_type", location.location_type)

    valid_types = [
        choice[0]
        for choice in OrganizationalLocation.LocationType.choices
    ]

    if new_type not in valid_types:
        raise ValidationError({
            "location_type": "Select a valid location type."
        })

    if new_type != location.location_type:
        _require_location_management_permission(user, new_type)

    before = _location_snapshot(location)

    new_parent = location.parent

    if "parent_id" in changes:
        new_parent = _get_active_parent(changes.pop("parent_id"))

    new_manager = location.manager

    if "manager_id" in changes:
        new_manager = _get_active_manager(changes.pop("manager_id"))

    location.parent = new_parent
    location.manager = new_manager

    for field, value in changes.items():
        setattr(location, field, value)

    _validate_parent_hierarchy(location, location.parent)

    location.full_clean()
    location.save()

    after = _location_snapshot(location)

    LocationAuditLog.objects.create(
        location=location,
        performed_by=user,
        action=LocationAuditLog.Action.LOCATION_UPDATED,
        reference=location.code,
        details={
            "before": before,
            "after": after,
        },
    )

    changed = sorted(
        key for key in after if before.get(key) != after.get(key)
    )

    if changed:
        notify_directors(
            event_type="location.updated",
            category=Notification.Category.LOCATIONS,
            title=f"Location updated: {location.name}",
            message=(
                f"{actor_label(user)} updated {location.name} "
                f"({location.code}): {', '.join(changed)}."
            ),
            actor=user,
            object_type="location",
            object_id=location.pk,
            metadata={"code": location.code, "changed": changed},
        )

    return location


@transaction.atomic
def deactivate_location(*, user, location_id):
    """Deactivate a location without deleting historical records."""

    try:
        location = OrganizationalLocation.objects.select_for_update().get(
            pk=location_id
        )
    except OrganizationalLocation.DoesNotExist:
        raise ValidationError("The requested location does not exist.")

    _require_location_management_permission(
        user, location.location_type
    )

    if location.status != OrganizationalLocation.Status.ACTIVE:
        raise ValidationError(
            "Only active locations can be deactivated."
        )

    active_children = OrganizationalLocation.objects.filter(
        parent=location,
        status=OrganizationalLocation.Status.ACTIVE,
    )

    if active_children.exists():
        raise ValidationError(
            "Deactivate or relocate active child locations first."
        )

    active_assignments = StaffLocationAssignment.objects.filter(
        location=location,
        status=StaffLocationAssignment.Status.ACTIVE,
    )

    if active_assignments.exists():
        raise ValidationError(
            "Revoke or transfer active staff assignments first."
        )

    before = _location_snapshot(location)

    location.status = OrganizationalLocation.Status.INACTIVE
    location.save(update_fields=["status", "updated_at"])

    LocationAuditLog.objects.create(
        location=location,
        performed_by=user,
        action=LocationAuditLog.Action.LOCATION_DEACTIVATED,
        reference=location.code,
        details={
            "before": before,
            "after": _location_snapshot(location),
        },
    )

    notify_directors(
        event_type="location.deactivated",
        category=Notification.Category.LOCATIONS,
        severity=Notification.Severity.IMPORTANT,
        title=f"Location deactivated: {location.name}",
        message=(
            f"{actor_label(user)} deactivated {location.name} "
            f"({location.code})."
        ),
        actor=user,
        object_type="location",
        object_id=location.pk,
        metadata={"code": location.code, "name": location.name},
    )

    return location
