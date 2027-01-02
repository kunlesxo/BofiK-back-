"""
Staff-to-location assignments.

Rules enforced here:
- Operations requests an assignment; a different person must approve it
  (maker and checker are never the same staff member).
- Future-dated assignments wait in APPROVED and become ACTIVE on their
  start date through activate_due_assignments (run daily).
- A staff member has at most one primary location, and a change of primary
  location closes the old one on the day before the new one starts.
- Rows are never deleted. Rejected, revoked and expired rows are the history.
"""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import StaffProfile
from apps.locations.access import get_active_staff, user_has_staff_permission
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment as SLA
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors, notify_group

PERM_MANAGE = "locations.manage_staff_assignments"
PERM_APPROVE = "locations.approve_staff_assignments"
GENERAL_MANAGER_GROUP = "General Manager"

OPEN_STATUSES = (SLA.Status.PENDING, SLA.Status.APPROVED, SLA.Status.ACTIVE)
AWAITING_STATUSES = (SLA.Status.PENDING, SLA.Status.APPROVED)


def _require(user, permission):
    if not user_has_staff_permission(user, permission):
        raise PermissionDenied("You do not have permission for this action.")


def _actor_staff(user):
    staff = get_active_staff(user)
    if staff is None:
        raise ValidationError("A staff profile is needed to act on assignments.")
    return staff


def _notify(*, user, title, message, event_type, severity, assignment):
    # Owners/Directors and the General Manager both approve assignments,
    # so both groups are told about every request and decision.
    kwargs = dict(
        event_type=event_type,
        category=Notification.Category.LOCATIONS,
        title=title,
        message=message,
        severity=severity,
        actor=user,
        object_type="staff_assignment",
        object_id=str(assignment.id),
        metadata={
            "staff": assignment.staff.employee_number,
            "location": assignment.location.code,
            "type": assignment.assignment_type,
            "status": assignment.status,
        },
    )
    notify_directors(**kwargs)
    notify_group(GENERAL_MANAGER_GROUP, **kwargs)


def _activate(assignment):
    """Make an approved assignment live, closing the old primary if needed."""
    if assignment.assignment_type == SLA.AssignmentType.PRIMARY:
        current = (
            SLA.objects.select_for_update()
            .filter(
                staff=assignment.staff,
                assignment_type=SLA.AssignmentType.PRIMARY,
                status=SLA.Status.ACTIVE,
            )
            .exclude(pk=assignment.pk)
            .first()
        )
        if current:
            day_before = assignment.start_date - timedelta(days=1)
            current.end_date = max(current.start_date, day_before)
            current.status = SLA.Status.EXPIRED
            current.save()

    assignment.status = SLA.Status.ACTIVE
    assignment.save()


def request_assignment(
    *,
    user,
    staff_id,
    location_id,
    assignment_type,
    start_date,
    end_date=None,
    reason="",
):
    _require(user, PERM_MANAGE)
    actor = _actor_staff(user)
    today = timezone.localdate()

    if start_date < today:
        raise ValidationError(
            {"start_date": "The effective date cannot be in the past."}
        )
    if end_date and end_date < start_date:
        raise ValidationError(
            {"end_date": "The end date cannot be earlier than the start date."}
        )

    with transaction.atomic():
        try:
            staff = StaffProfile.objects.select_for_update().get(pk=staff_id)
        except StaffProfile.DoesNotExist:
            raise ValidationError({"staff_id": "Staff member not found."})
        if staff.status != StaffProfile.Status.ACTIVE:
            raise ValidationError({"staff_id": "This staff account is not active."})
        if staff.user_id == user.pk:
            raise PermissionDenied(
                "You cannot request a location assignment for yourself."
            )

        try:
            location = OrganizationalLocation.objects.get(pk=location_id)
        except OrganizationalLocation.DoesNotExist:
            raise ValidationError({"location_id": "Location not found."})
        if location.status != OrganizationalLocation.Status.ACTIVE:
            raise ValidationError({"location_id": "This location is not active."})

        if SLA.objects.filter(
            staff=staff, location=location, status__in=OPEN_STATUSES
        ).exists():
            raise ValidationError(
                "This staff member already has an open assignment at this location."
            )

        if assignment_type == SLA.AssignmentType.PRIMARY and SLA.objects.filter(
            staff=staff,
            assignment_type=SLA.AssignmentType.PRIMARY,
            status__in=AWAITING_STATUSES,
        ).exists():
            raise ValidationError(
                "A primary location change for this staff member is already awaiting decision."
            )

        assignment = SLA.objects.create(
            staff=staff,
            location=location,
            assignment_type=assignment_type,
            status=SLA.Status.PENDING,
            start_date=start_date,
            end_date=end_date,
            reason=reason,
            assigned_by=user,
        )

        _notify(
            user=user,
            title="Staff assignment requested",
            message=(
                f"{actor_label(user)} requested {assignment.get_assignment_type_display()} "
                f"assignment of {staff.employee_number} to {location.code} from {start_date}."
            ),
            event_type="staff_assignment_requested",
            severity=Notification.Severity.INFO,
            assignment=assignment,
        )

        # Someone who may both request and approve assigns directly. Everyone
        # else's request waits for a second person.
        if user_has_staff_permission(user, PERM_APPROVE):
            _approve(assignment, user=user, notes="Assigned directly.")

    return assignment


def _approve(assignment, *, user, notes):
    assignment.approved_by = user
    assignment.approved_at = timezone.now()
    assignment.decision_notes = notes
    assignment.status = SLA.Status.APPROVED
    assignment.save()

    if assignment.start_date <= timezone.localdate():
        _activate(assignment)

    _notify(
        user=user,
        title="Staff assignment approved",
        message=(
            f"{actor_label(user)} approved the assignment of "
            f"{assignment.staff.employee_number} to {assignment.location.code}."
        ),
        event_type="staff_assignment_approved",
        severity=Notification.Severity.INFO,
        assignment=assignment,
    )


def approve_assignment(*, user, assignment_id, notes=""):
    _require(user, PERM_APPROVE)
    actor = _actor_staff(user)

    with transaction.atomic():
        assignment = (
            SLA.objects.select_for_update()
            .select_related("staff", "location")
            .get(pk=assignment_id)
        )
        if assignment.status != SLA.Status.PENDING:
            raise ValidationError("Only pending requests can be approved.")
        if assignment.assigned_by_id == user.pk:
            raise PermissionDenied(
                "The person who requested an assignment cannot approve it."
            )

        _approve(assignment, user=user, notes=notes)

    return assignment


def reject_assignment(*, user, assignment_id, reason):
    actor = _actor_staff(user)

    with transaction.atomic():
        assignment = (
            SLA.objects.select_for_update()
            .select_related("staff", "location")
            .get(pk=assignment_id)
        )
        is_requester = assignment.assigned_by_id == user.pk
        if not (is_requester or user_has_staff_permission(user, PERM_APPROVE)):
            raise PermissionDenied("You do not have permission for this action.")
        if assignment.status not in AWAITING_STATUSES:
            raise ValidationError(
                "Only pending or approved-but-not-started assignments can be rejected."
            )

        assignment.status = SLA.Status.REJECTED
        assignment.rejected_by = user
        assignment.rejected_at = timezone.now()
        assignment.decision_notes = reason
        assignment.save()

        _notify(
            user=user,
            title="Staff assignment rejected",
            message=(
                f"{actor_label(user)} rejected the assignment of "
                f"{assignment.staff.employee_number} to {assignment.location.code}."
            ),
            event_type="staff_assignment_rejected",
            severity=Notification.Severity.IMPORTANT,
            assignment=assignment,
        )

    return assignment


def revoke_assignment(*, user, assignment_id, reason):
    _require(user, PERM_MANAGE)
    actor = _actor_staff(user)
    today = timezone.localdate()

    with transaction.atomic():
        assignment = (
            SLA.objects.select_for_update()
            .select_related("staff", "location")
            .get(pk=assignment_id)
        )
        if assignment.status not in (SLA.Status.ACTIVE, SLA.Status.APPROVED):
            raise ValidationError(
                "Only active or approved assignments can be revoked."
            )

        if assignment.status == SLA.Status.ACTIVE:
            assignment.end_date = max(assignment.start_date, today)
        assignment.status = SLA.Status.REVOKED
        assignment.revoked_by = user
        assignment.revoked_at = timezone.now()
        assignment.decision_notes = reason
        assignment.save()

        _notify(
            user=user,
            title="Staff assignment revoked",
            message=(
                f"{actor_label(user)} revoked the assignment of "
                f"{assignment.staff.employee_number} to {assignment.location.code}."
            ),
            event_type="staff_assignment_revoked",
            severity=Notification.Severity.IMPORTANT,
            assignment=assignment,
        )

    return assignment


def activate_due_assignments(today=None):
    """
    Run daily. Activates approved assignments whose start date has arrived
    and expires active assignments whose end date has passed.
    Returns the number of assignments activated.
    """
    today = today or timezone.localdate()

    SLA.objects.filter(
        status=SLA.Status.ACTIVE, end_date__lt=today
    ).update(status=SLA.Status.EXPIRED)

    due_ids = list(
        SLA.objects.filter(
            status=SLA.Status.APPROVED, start_date__lte=today
        )
        .order_by("start_date", "created_at")
        .values_list("pk", flat=True)
    )

    activated = 0
    for pk in due_ids:
        with transaction.atomic():
            assignment = SLA.objects.select_for_update().get(pk=pk)
            if assignment.status == SLA.Status.APPROVED:
                _activate(assignment)
                activated += 1
    return activated
