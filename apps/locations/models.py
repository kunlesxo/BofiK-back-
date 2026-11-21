
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class OrganizationalLocation(models.Model):

    class LocationType(models.TextChoices):
        HEAD_OFFICE = "HEAD_OFFICE", "Head Office"
        WAREHOUSE = "WAREHOUSE", "Warehouse"
        BRANCH = "BRANCH", "Branch"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        CLOSED = "CLOSED", "Closed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    code = models.CharField(
        max_length=30,
        unique=True,
        db_index=True,
    )

    name = models.CharField(max_length=150)

    location_type = models.CharField(
        max_length=20,
        choices=LocationType.choices,
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="child_locations",
    )

    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    country = models.CharField(
        max_length=100,
        default="Nigeria",
    )

    manager = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_locations",
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_locations",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["location_type", "name"]
        permissions = [
            ("manage_locations", "Can manage organizational locations"),
            ("view_all_locations", "Can view all organizational locations"),
            ("manage_branches", "Can manage branches"),
            ("manage_warehouses", "Can manage warehouses"),
        ]

    def clean(self):
        super().clean()

        if self.parent_id and self.pk == self.parent_id:
            raise ValidationError({
                "parent": "A location cannot be its own parent."
            })

    def __str__(self):
        return f"{self.code} - {self.name}"


class StaffLocationAssignment(models.Model):

    class AssignmentType(models.TextChoices):
        PRIMARY = "PRIMARY", "Primary"
        ADDITIONAL = "ADDITIONAL", "Additional"
        TEMPORARY = "TEMPORARY", "Temporary"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Approval"
        ACTIVE = "ACTIVE", "Active"
        REVOKED = "REVOKED", "Revoked"
        EXPIRED = "EXPIRED", "Expired"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        related_name="location_assignments",
    )

    location = models.ForeignKey(
        OrganizationalLocation,
        on_delete=models.PROTECT,
        related_name="staff_assignments",
    )

    assignment_type = models.CharField(
        max_length=15,
        choices=AssignmentType.choices,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)

    reason = models.TextField(blank=True)

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_location_assignments",
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_location_assignments",
    )

    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_location_assignments",
    )

    approved_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["staff"],
                condition=Q(
                    assignment_type="PRIMARY",
                    status="ACTIVE",
                ),
                name="unique_active_primary_staff_location",
            ),
            models.UniqueConstraint(
                fields=["staff", "location"],
                condition=Q(status="ACTIVE"),
                name="unique_active_staff_location",
            ),
            models.CheckConstraint(
                condition=(
                    Q(end_date__isnull=True)
                    | Q(end_date__gte=F("start_date"))
                ),
                name="location_assignment_valid_date_range",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.start_date
            and self.end_date
            and self.end_date < self.start_date
        ):
            raise ValidationError({
                "end_date": "The end date cannot be earlier than the start date."
            })

    def __str__(self):
        return (
            f"{self.staff.employee_number} - "
            f"{self.location.code} - {self.assignment_type}"
        )


class StaffLocationTransfer(models.Model):

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    reference = models.CharField(
        max_length=40,
        unique=True,
        editable=False,
    )

    staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        related_name="location_transfers",
    )

    previous_location = models.ForeignKey(
        OrganizationalLocation,
        on_delete=models.PROTECT,
        related_name="outgoing_staff_transfers",
    )

    new_location = models.ForeignKey(
        OrganizationalLocation,
        on_delete=models.PROTECT,
        related_name="incoming_staff_transfers",
    )

    effective_date = models.DateField()

    reason = models.TextField()

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.REQUESTED,
    )

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_staff_transfers",
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_staff_transfers",
    )

    reviewed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    review_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(
                    previous_location=F("new_location")
                ),
                name="staff_transfer_different_locations",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.previous_location_id
            and self.new_location_id
            and self.previous_location_id == self.new_location_id
        ):
            raise ValidationError({
                "new_location": "The destination must differ from the current location."
            })

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = (
                f"BF-TRF-{uuid.uuid4().hex[:12].upper()}"
            )

        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class LocationAuditLog(models.Model):

    class Action(models.TextChoices):
        LOCATION_CREATED = "LOCATION_CREATED", "Location Created"
        LOCATION_UPDATED = "LOCATION_UPDATED", "Location Updated"
        LOCATION_DEACTIVATED = "LOCATION_DEACTIVATED", "Location Deactivated"

        ASSIGNMENT_CREATED = "ASSIGNMENT_CREATED", "Assignment Created"
        ASSIGNMENT_APPROVED = "ASSIGNMENT_APPROVED", "Assignment Approved"
        ASSIGNMENT_REVOKED = "ASSIGNMENT_REVOKED", "Assignment Revoked"

        TRANSFER_REQUESTED = "TRANSFER_REQUESTED", "Transfer Requested"
        TRANSFER_APPROVED = "TRANSFER_APPROVED", "Transfer Approved"
        TRANSFER_REJECTED = "TRANSFER_REJECTED", "Transfer Rejected"
        TRANSFER_COMPLETED = "TRANSFER_COMPLETED", "Transfer Completed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    location = models.ForeignKey(
        OrganizationalLocation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_logs",
    )

    staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="location_audit_logs",
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="location_audit_actions",
    )

    action = models.CharField(
        max_length=30,
        choices=Action.choices,
    )

    reference = models.CharField(
        max_length=100,
        blank=True,
    )

    details = models.JSONField(
        default=dict,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} - {self.created_at}"