
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class InventoryTransfer(models.Model):
    """An internal movement of stock between Bofik locations."""

    class Route(models.TextChoices):
        WAREHOUSE_TO_BRANCH = (
            "WAREHOUSE_TO_BRANCH",
            "Warehouse to Branch",
        )
        BRANCH_TO_BRANCH = (
            "BRANCH_TO_BRANCH",
            "Branch to Branch",
        )

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        DISPATCHED = "DISPATCHED", "Dispatched"
        PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED", "Partially Received"
        RECEIVED = "RECEIVED", "Received"
        EXCEPTION = "EXCEPTION", "Exception"
        CANCELLED = "CANCELLED", "Cancelled"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    transaction = models.OneToOneField(
        "inventory.InventoryTransaction",
        on_delete=models.PROTECT,
        related_name="transfer",
    )

    route = models.CharField(
        max_length=30,
        choices=Route.choices,
    )

    status = models.CharField(
        max_length=25,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def source_location(self):
        return self.transaction.source_location

    @property
    def destination_location(self):
        return self.transaction.destination_location

    def clean(self):
        super().clean()

        if not self.transaction_id:
            return

        source = self.transaction.source_location
        destination = self.transaction.destination_location

        if not source or not destination:
            raise ValidationError(
                "A transfer requires a source and destination."
            )

        if source.status != "ACTIVE" or destination.status != "ACTIVE":
            raise ValidationError(
                "Both transfer locations must be active."
            )

        if self.route == self.Route.WAREHOUSE_TO_BRANCH:
            if source.location_type != "WAREHOUSE":
                raise ValidationError(
                    "The source must be a warehouse."
                )
            if destination.location_type != "BRANCH":
                raise ValidationError(
                    "The destination must be a branch."
                )

        elif self.route == self.Route.BRANCH_TO_BRANCH:
            if source.location_type != "BRANCH":
                raise ValidationError(
                    "The source must be a branch."
                )
            if destination.location_type != "BRANCH":
                raise ValidationError(
                    "The destination must be a branch."
                )

        if source.pk == destination.pk:
            raise ValidationError(
                "Source and destination must be different."
            )

    def __str__(self):
        return self.transaction.reference


class InventoryTransferDispatch(models.Model):
    """
    A physical dispatch against a transfer.

    Multiple dispatches can be made against one transfer.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    transfer = models.ForeignKey(
        InventoryTransfer,
        on_delete=models.PROTECT,
        related_name="dispatches",
    )

    reference = models.CharField(
        max_length=40,
        unique=True,
        editable=False,
    )

    dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_dispatches",
    )

    dispatched_at = models.DateTimeField(auto_now_add=True)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-dispatched_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = (
                f"BF-DSP-{uuid.uuid4().hex[:12].upper()}"
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class InventoryTransferDispatchLine(models.Model):
    """Product quantity physically dispatched."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    dispatch = models.ForeignKey(
        InventoryTransferDispatch,
        on_delete=models.PROTECT,
        related_name="lines",
    )

    transaction_line = models.ForeignKey(
        "inventory.InventoryTransactionLine",
        on_delete=models.PROTECT,
        related_name="dispatch_lines",
    )

    quantity_dispatched = models.DecimalField(
        max_digits=20,
        decimal_places=3,
    )
    
    unit_cost = models.DecimalField(
        max_digits=20,
        decimal_places=4,
        default=Decimal("0.0000"),
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["dispatch", "transaction_line"],
                name="unique_transfer_line_per_dispatch",
            ),
            models.CheckConstraint(
                condition=Q(quantity_dispatched__gt=0),
                name="transfer_dispatch_quantity_positive",
            ),
        ]

    def __str__(self):
        return (
            f"{self.dispatch.reference} - "
            f"{self.transaction_line.product.sku}"
        )




class InventoryTransferReceipt(models.Model):
    """
    A goods-received note for a physical transfer delivery.

    Each receipt is confirmed by the receiving Storekeeper.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    dispatch = models.ForeignKey(
        InventoryTransferDispatch,
        on_delete=models.PROTECT,
        related_name="receipts",
    )

    reference = models.CharField(
        max_length=40,
        unique=True,
        editable=False,
    )

    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_transfer_receipts",
    )

    received_at = models.DateTimeField(auto_now_add=True)

    confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    is_confirmed = models.BooleanField(default=False)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-received_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = (
                f"BF-GRN-{uuid.uuid4().hex[:12].upper()}"
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class InventoryTransferReceiptLine(models.Model):
    """
    Records actual delivered, accepted, rejected and damaged quantities.

    Only accepted quantity is added to destination inventory.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    receipt = models.ForeignKey(
        InventoryTransferReceipt,
        on_delete=models.PROTECT,
        related_name="lines",
    )

    dispatch_line = models.ForeignKey(
        InventoryTransferDispatchLine,
        on_delete=models.PROTECT,
        related_name="receipt_lines",
    )

    quantity_received = models.DecimalField(
        max_digits=20,
        decimal_places=3,
    )

    quantity_accepted = models.DecimalField(
        max_digits=20,
        decimal_places=3,
        default=0,
    )

    quantity_rejected = models.DecimalField(
        max_digits=20,
        decimal_places=3,
        default=0,
    )

    quantity_damaged = models.DecimalField(
        max_digits=20,
        decimal_places=3,
        default=0,
    )

    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["receipt", "dispatch_line"],
                name="unique_dispatch_line_per_receipt",
            ),
            models.CheckConstraint(
                condition=Q(quantity_received__gte=0),
                name="transfer_receipt_received_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(quantity_accepted__gte=0),
                name="transfer_receipt_accepted_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(quantity_rejected__gte=0),
                name="transfer_receipt_rejected_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(quantity_damaged__gte=0),
                name="transfer_receipt_damaged_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(
                    quantity_received=(
                        F("quantity_accepted")
                        + F("quantity_rejected")
                        + F("quantity_damaged")
                    )
                ),
                name="transfer_receipt_quantities_reconcile",
            ),
        ]

    def __str__(self):
        return (
            f"{self.receipt.reference} - "
            f"{self.dispatch_line.transaction_line.product.sku}"
        )

class InventoryTransferException(models.Model):
    """
    Permanent record of a rejected or damaged quantity identified
    during a confirmed transfer receipt.

    The original exception facts cannot be edited or deleted.
    Only its workflow status may change, through the service layer.
    """

    class ExceptionType(models.TextChoices):
        REJECTED = "REJECTED", "Rejected"
        DAMAGED = "DAMAGED", "Damaged"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        PARTIALLY_RESOLVED = (
            "PARTIALLY_RESOLVED",
            "Partially Resolved",
        )
        RESOLVED = "RESOLVED", "Resolved"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    receipt_line = models.ForeignKey(
        InventoryTransferReceiptLine,
        on_delete=models.PROTECT,
        related_name="exceptions",
    )

    exception_type = models.CharField(
        max_length=20,
        choices=ExceptionType.choices,
    )

    quantity_reported = models.DecimalField(
        max_digits=20,
        decimal_places=3,
    )

    description = models.TextField(blank=True)

    status = models.CharField(
        max_length=25,
        choices=Status.choices,
        default=Status.OPEN,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_transfer_exceptions_created",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_reported__gt=0),
                name="transfer_exception_quantity_positive",
            ),
        ]

    @property
    def quantity_resolved(self):
        return self.actions.aggregate(
            total=models.Sum("quantity_resolved")
        )["total"] or Decimal("0.000")

    @property
    def quantity_outstanding(self):
        return self.quantity_reported - self.quantity_resolved

    def save(self, *args, **kwargs):
        if self.pk:
            original = (
                type(self).objects.filter(pk=self.pk).values(
                    "receipt_line_id",
                    "exception_type",
                    "quantity_reported",
                    "description",
                    "created_by_id",
                    "created_at",
                ).first()
            )

            if original:
                immutable_fields = (
                    "receipt_line_id",
                    "exception_type",
                    "quantity_reported",
                    "description",
                    "created_by_id",
                    "created_at",
                )

                for field in immutable_fields:
                    if getattr(self, field) != original[field]:
                        raise ValidationError(
                            "Original exception details cannot be changed."
                        )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Transfer exceptions cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.exception_type} - "
            f"{self.receipt_line.receipt.reference}"
        )


class InventoryTransferExceptionAction(models.Model):
    """
    Append-only investigation or corrective action against an exception.

    Only quantity_resolved contributes to the resolved quantity.
    Recording an investigation alone does not resolve stock.
    """

    class ActionType(models.TextChoices):
        INVESTIGATION = "INVESTIGATION", "Investigation"
        RETURN_TO_SENDER = "RETURN_TO_SENDER", "Return to Sender"
        WRITE_OFF = "WRITE_OFF", "Write Off"
        REPLACEMENT_ARRANGED = (
            "REPLACEMENT_ARRANGED",
            "Replacement Arranged",
        )
        OTHER = "OTHER", "Other"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    exception = models.ForeignKey(
        InventoryTransferException,
        on_delete=models.PROTECT,
        related_name="actions",
    )

    action_type = models.CharField(
        max_length=30,
        choices=ActionType.choices,
    )

    quantity_resolved = models.DecimalField(
        max_digits=20,
        decimal_places=3,
        default=Decimal("0.000"),
    )

    notes = models.TextField(blank=True)
    reference = models.CharField(max_length=100, blank=True)

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_transfer_exception_actions",
    )

    performed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["performed_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_resolved__gte=0),
                name="transfer_exception_action_quantity_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "Exception actions cannot be edited. "
                "Record a new action instead."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Exception actions cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.action_type} - "
            f"{self.exception_id}"
        )


class InventoryTransferExceptionHistory(models.Model):
    """
    Append-only record of every exception status transition.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    exception = models.ForeignKey(
        InventoryTransferException,
        on_delete=models.PROTECT,
        related_name="history",
    )

    previous_status = models.CharField(
        max_length=25,
        choices=InventoryTransferException.Status.choices,
        blank=True,
    )

    new_status = models.CharField(
        max_length=25,
        choices=InventoryTransferException.Status.choices,
    )

    notes = models.TextField(blank=True)

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_transfer_exception_status_changes",
    )

    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["changed_at"]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "Exception history cannot be edited."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Exception history cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.previous_status or 'CREATED'} → "
            f"{self.new_status}"
        )
