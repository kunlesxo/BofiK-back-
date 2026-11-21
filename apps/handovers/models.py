
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models import F, Q


QUANTITY_FIELD = {
    "max_digits": 20,
    "decimal_places": 3,
}


class StaffHandover(models.Model):

    class HandoverType(models.TextChoices):
        BRANCH_TRANSFER = "BRANCH_TRANSFER", "Branch Transfer"
        STAFF_REPLACEMENT = "STAFF_REPLACEMENT", "Staff Replacement"
        ROLE_CHANGE = "ROLE_CHANGE", "Role Change"
        RESIGNATION = "RESIGNATION", "Resignation"
        TERMINATION = "TERMINATION", "Termination"
        TEMPORARY_HANDOVER = "TEMPORARY_HANDOVER", "Temporary Handover"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        COUNTING = "COUNTING", "Counting"
        AWAITING_ACCEPTANCE = "AWAITING_ACCEPTANCE", "Awaiting Acceptance"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        DISPUTED = "DISPUTED", "Disputed"
        APPROVED = "APPROVED", "Approved"
        COMPLETED = "COMPLETED", "Completed"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"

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

    handover_type = models.CharField(
        max_length=25,
        choices=HandoverType.choices,
    )

    status = models.CharField(
        max_length=25,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        related_name="staff_handovers",
    )

    outgoing_staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        related_name="outgoing_handovers",
    )

    incoming_staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        related_name="incoming_handovers",
    )

    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="initiated_staff_handovers",
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_staff_handovers",
    )

    reason = models.TextField()

    inventory_cutoff_at = models.DateTimeField()

    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    review_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "location"]),
            models.Index(fields=["outgoing_staff", "status"]),
            models.Index(fields=["incoming_staff", "status"]),
        ]
    constraints = [
    models.CheckConstraint(
        condition=~Q(outgoing_staff=F("incoming_staff")),
        name="handover_different_staff_members",
    ),
]  

    def clean(self):
        super().clean()

        if (
            self.outgoing_staff_id
            and self.incoming_staff_id
            and self.outgoing_staff_id == self.incoming_staff_id
        ):
            raise ValidationError(
                "Outgoing and incoming staff members must be different."
            )

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"BF-HO-{uuid.uuid4().hex[:12].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class StaffHandoverItem(models.Model):

    class Condition(models.TextChoices):
        GOOD = "GOOD", "Good"
        DAMAGED = "DAMAGED", "Damaged"
        EXPIRED = "EXPIRED", "Expired"
        QUARANTINED = "QUARANTINED", "Quarantined"
        OTHER = "OTHER", "Other"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    handover = models.ForeignKey(
        StaffHandover,
        on_delete=models.PROTECT,
        related_name="items",
    )

    product = models.ForeignKey(
        "products.Product",
        on_delete=models.PROTECT,
        related_name="handover_items",
    )

    inventory_balance = models.ForeignKey(
        "inventory.InventoryBalance",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="handover_items",
    )

    system_quantity = models.DecimalField(
        **QUANTITY_FIELD,
    )

    physical_quantity = models.DecimalField(
        **QUANTITY_FIELD,
        null=True,
        blank=True,
    )

    accepted_quantity = models.DecimalField(
        **QUANTITY_FIELD,
        null=True,
        blank=True,
    )

    condition = models.CharField(
        max_length=15,
        choices=Condition.choices,
        default=Condition.GOOD,
    )

    notes = models.TextField(blank=True)

    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="counted_handover_items",
    )

    counted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["handover", "product"],
                name="unique_product_per_staff_handover",
            ),
            models.CheckConstraint(
                condition=Q(system_quantity__gte=0),
                name="handover_system_quantity_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(physical_quantity__isnull=True)
                    | Q(physical_quantity__gte=0)
                ),
                name="handover_physical_quantity_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(accepted_quantity__isnull=True)
                    | Q(accepted_quantity__gte=0)
                ),
                name="handover_accepted_quantity_nonnegative",
            ),
        ]

    @property
    def variance(self):
        if self.physical_quantity is None:
            return None
        return self.physical_quantity - self.system_quantity

    def clean(self):
        super().clean()

        if (
            self.accepted_quantity is not None
            and self.physical_quantity is not None
            and self.accepted_quantity > self.physical_quantity
        ):
            raise ValidationError({
                "accepted_quantity": (
                    "Accepted quantity cannot exceed the physically counted quantity."
                )
            })

        if self.inventory_balance_id:
            if self.inventory_balance.product_id != self.product_id:
                raise ValidationError(
                    "The inventory balance product must match the handover product."
                )

            if self.inventory_balance.location_id != self.handover.location_id:
                raise ValidationError(
                    "The inventory balance must belong to the handover location."
                )

    def __str__(self):
        return f"{self.handover.reference} - {self.product.sku}"


class HandoverDiscrepancy(models.Model):

    class DiscrepancyType(models.TextChoices):
        SHORTAGE = "SHORTAGE", "Shortage"
        EXCESS = "EXCESS", "Excess"
        DAMAGE = "DAMAGE", "Damaged Stock"
        EXPIRED = "EXPIRED", "Expired Stock"
        CONDITION = "CONDITION", "Condition Difference"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        UNDER_INVESTIGATION = "UNDER_INVESTIGATION", "Under Investigation"
        EXPLAINED = "EXPLAINED", "Explained"
        APPROVED_FOR_ADJUSTMENT = (
            "APPROVED_FOR_ADJUSTMENT",
            "Approved for Adjustment",
        )
        RESOLVED = "RESOLVED", "Resolved"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    handover = models.ForeignKey(
        StaffHandover,
        on_delete=models.PROTECT,
        related_name="discrepancies",
    )

    handover_item = models.ForeignKey(
        StaffHandoverItem,
        on_delete=models.PROTECT,
        related_name="discrepancies",
    )

    discrepancy_type = models.CharField(
        max_length=30,
        choices=DiscrepancyType.choices,
    )

    quantity_difference = models.DecimalField(
        **QUANTITY_FIELD,
    )

    explanation = models.TextField(blank=True)
    investigation_notes = models.TextField(blank=True)

    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.OPEN,
    )

    investigated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="investigated_handover_discrepancies",
    )

    investigated_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(quantity_difference=0),
                name="handover_discrepancy_nonzero",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.handover_item_id
            and self.handover_id
            and self.handover_item.handover_id != self.handover_id
        ):
            raise ValidationError(
                "The discrepancy item must belong to the same handover."
            )

    def __str__(self):
        return f"{self.handover.reference} - {self.discrepancy_type}"


class HandoverAcceptance(models.Model):

    class AcceptanceType(models.TextChoices):
        OUTGOING = "OUTGOING", "Outgoing Staff Confirmation"
        INCOMING = "INCOMING", "Incoming Staff Acceptance"

    class Decision(models.TextChoices):
        ACCEPTED = "ACCEPTED", "Accepted"
        PARTIALLY_ACCEPTED = "PARTIALLY_ACCEPTED", "Partially Accepted"
        DISPUTED = "DISPUTED", "Disputed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    handover = models.ForeignKey(
        StaffHandover,
        on_delete=models.PROTECT,
        related_name="acceptances",
    )

    acceptance_type = models.CharField(
        max_length=12,
        choices=AcceptanceType.choices,
    )

    staff = models.ForeignKey(
        "accounts.StaffProfile",
        on_delete=models.PROTECT,
        related_name="handover_acceptances",
    )

    decision = models.CharField(
        max_length=20,
        choices=Decision.choices,
    )

    comments = models.TextField(blank=True)

    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="confirmed_handover_acceptances",
    )

    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["confirmed_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["handover", "acceptance_type"],
                name="unique_handover_acceptance_type",
            ),
        ]

    def clean(self):
        super().clean()

        if self.handover_id and self.staff_id:
            expected_staff_id = (
                self.handover.outgoing_staff_id
                if self.acceptance_type == self.AcceptanceType.OUTGOING
                else self.handover.incoming_staff_id
            )

            if self.staff_id != expected_staff_id:
                raise ValidationError(
                    "The confirming staff member does not match this acceptance role."
                )

            if self.confirmed_by_id:
                if self.confirmed_by_id != self.staff.user_id:
                    raise ValidationError(
                        "The confirmation must be performed by the assigned staff member."
                    )

    def __str__(self):
        return f"{self.handover.reference} - {self.acceptance_type}"


class HandoverAuditLog(models.Model):

    class Action(models.TextChoices):
        CREATED = "CREATED", "Handover Created"
        UPDATED = "UPDATED", "Handover Updated"
        COUNT_STARTED = "COUNT_STARTED", "Stock Count Started"
        ITEM_COUNTED = "ITEM_COUNTED", "Item Counted"
        DISCREPANCY_RECORDED = (
            "DISCREPANCY_RECORDED",
            "Discrepancy Recorded",
        )
        OUTGOING_CONFIRMED = (
            "OUTGOING_CONFIRMED",
            "Outgoing Staff Confirmed",
        )
        INCOMING_ACCEPTED = (
            "INCOMING_ACCEPTED",
            "Incoming Staff Accepted",
        )
        DISPUTED = "DISPUTED", "Handover Disputed"
        APPROVED = "APPROVED", "Handover Approved"
        COMPLETED = "COMPLETED", "Handover Completed"
        REJECTED = "REJECTED", "Handover Rejected"
        CANCELLED = "CANCELLED", "Handover Cancelled"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    handover = models.ForeignKey(
        StaffHandover,
        on_delete=models.PROTECT,
        related_name="audit_logs",
    )

    action = models.CharField(
        max_length=30,
        choices=Action.choices,
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="handover_audit_actions",
    )

    details = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk and HandoverAuditLog.objects.filter(pk=self.pk).exists():
            raise ValidationError("Handover audit records cannot be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Handover audit records cannot be deleted.")

    def __str__(self):
        return f"{self.handover.reference} - {self.action}"
