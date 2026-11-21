
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import StaffAuditLog
from apps.accounts.role_catalog import ROLE_CONFIG


def get_bofik_role(role_id):
    try:
        return Group.objects.get(
            pk=role_id,
            name__in=ROLE_CONFIG.keys(),
        )
    except (Group.DoesNotExist, ValueError, TypeError):
        raise ValidationError("Select a valid Bofik staff role.")


@transaction.atomic
def assign_primary_role(staff, group, performed_by):
    """
    Assign one primary Bofik role to a staff member.

    Existing Bofik roles are replaced.
    Unrelated Django groups are preserved.
    Role assignment and its audit record are committed together.
    """

    if not isinstance(group, Group) or group.name not in ROLE_CONFIG:
        raise ValidationError("Select a valid Bofik staff role.")

    staff = (
        staff.__class__.objects
        .select_for_update()
        .select_related("user")
        .get(pk=staff.pk)
    )

    previous_roles = list(
        staff.user.groups.filter(
            name__in=ROLE_CONFIG.keys()
        ).values_list("name", flat=True)
    )

    bofik_groups = Group.objects.filter(
        name__in=ROLE_CONFIG.keys()
    )

    # Remove previous Bofik roles only.
    staff.user.groups.remove(*bofik_groups)

    # Assign the new primary role.
    staff.user.groups.add(group)

    config = ROLE_CONFIG[group.name]

    staff.department = config["department"]
    staff.job_title = config["job_title"]

    staff.save(
        update_fields=[
            "department",
            "job_title",
            "updated_at",
        ]
    )

    StaffAuditLog.objects.create(
        staff=staff,
        performed_by=performed_by,
        action="ROLE_ASSIGNED",
        details={
            "previous_roles": previous_roles,
            "new_role": group.name,
        },
    )

    return staff
