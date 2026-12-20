
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


QUANTITY_FIELD = {
    "max_digits": 20,
    "decimal_places": 3,
}

COST_FIELD = {
    "max_digits": 20,
    "decimal_places": 4,
}


class InventoryBalance(models.Model):
    """
    Current stock position for one product at one organizational location.
    Updated only through approved inventory services.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        related_name="inventory_balances",
    )

    product = models.ForeignKey(
        "products.Product",
        on_delete=models.PROTECT,
        related_name="inventory_balances",
    )

    quantity_on_hand = models.DecimalField(
        **QUANTITY_FIELD,
        default=0,
    )

    reserved_quantity = models.DecimalField(
        **QUANTITY_FIELD,
        default=0,
    )

    average_unit_cost = models.DecimalField(
        **COST_FIELD,
        default=0,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["location", "product"]
        constraints = [
            models.UniqueConstraint(
                fields=["location", "product"],
                name="unique_location_product_balance",
            ),
            models.CheckConstraint(
                condition=Q(quantity_on_hand__gte=0),
                name="inventory_balance_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__gte=0),
                name="inventory_reserved_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(reserved_quantity__lte=F("quantity_on_hand")),
                name="inventory_reserved_not_above_stock",
            ),
            models.CheckConstraint(
                condition=Q(average_unit_cost__gte=0),
                name="inventory_average_cost_nonnegative",
            ),
        ]

    @property
    def available_quantity(self):
        return self.quantity_on_hand - self.reserved_quantity

    def __str__(self):
        return (
            f"{self.location.code} - "
            f"{self.product.sku} - {self.quantity_on_hand}"
        )


class InventoryTransaction(models.Model):

    class TransactionType(models.TextChoices):
        OPENING_STOCK = "OPENING_STOCK", "Opening Stock"
        SUPPLIER_RECEIPT = "SUPPLIER_RECEIPT", "Supplier Receipt"
        BRANCH_TRANSFER = "BRANCH_TRANSFER", "Branch Transfer"
        SALES_ISSUE = "SALES_ISSUE", "Sales Issue"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Customer Return"
        SUPPLIER_RETURN = "SUPPLIER_RETURN", "Supplier Return"
        DAMAGED_GOODS = "DAMAGED_GOODS", "Damaged Goods"
        STOCK_ADJUSTMENT = "STOCK_ADJUSTMENT", "Stock Adjustment"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Approval"
        APPROVED = "APPROVED", "Approved"
        POSTED = "POSTED", "Posted"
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

    transaction_type = models.CharField(
        max_length=25,
        choices=TransactionType.choices,
    )

    source_location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="outgoing_inventory_transactions",
    )

    destination_location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incoming_inventory_transactions",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    external_reference = models.CharField(
        max_length=100,
        blank=True,
    )

    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_inventory_transactions",
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_inventory_transactions",
    )

    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="posted_inventory_transactions",
    )

    approved_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(source_location__isnull=True)
                    | Q(destination_location__isnull=True)
                    | ~Q(source_location=F("destination_location"))
                ),
                name="inventory_transaction_different_locations",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.source_location_id
            and self.destination_location_id
            and self.source_location_id == self.destination_location_id
        ):
            raise ValidationError(
                "Source and destination locations must be different."
            )

        if self.transaction_type == self.TransactionType.BRANCH_TRANSFER:
            if not self.source_location_id or not self.destination_location_id:
                raise ValidationError(
                    "A branch transfer requires source and destination locations."
                )

        if self.transaction_type in {
            self.TransactionType.SUPPLIER_RECEIPT,
            self.TransactionType.CUSTOMER_RETURN,
            self.TransactionType.OPENING_STOCK,
        } and not self.destination_location_id:
            raise ValidationError(
                "This transaction requires a destination location."
            )

        if self.transaction_type in {
            self.TransactionType.SALES_ISSUE,
            self.TransactionType.SUPPLIER_RETURN,
            self.TransactionType.DAMAGED_GOODS,
        } and not self.source_location_id:
            raise ValidationError(
                "This transaction requires a source location."
            )

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = (
                f"BF-INV-{uuid.uuid4().hex[:12].upper()}"
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class InventoryTransactionLine(models.Model):
    """
    A product and quantity included in an inventory transaction.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    transaction = models.ForeignKey(
        InventoryTransaction,
        on_delete=models.PROTECT,
        related_name="lines",
    )

    product = models.ForeignKey(
        "products.Product",
        on_delete=models.PROTECT,
        related_name="inventory_transaction_lines",
    )

    quantity = models.DecimalField(
        **QUANTITY_FIELD,
    )

    unit_cost = models.DecimalField(
        **COST_FIELD,
        default=0,
    )

    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "product"],
                name="unique_product_per_inventory_transaction",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="inventory_transaction_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0),
                name="inventory_transaction_unit_cost_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.transaction.reference} - {self.product.sku}"


class InventoryLedgerEntry(models.Model):
    """
    Permanent record of a posted stock movement.
    Corrections must use reversal and replacement entries.
    """

    class EntryType(models.TextChoices):
        RECEIPT = "RECEIPT", "Receipt"
        ISSUE = "ISSUE", "Issue"
        TRANSFER_OUT = "TRANSFER_OUT", "Transfer Out"
        TRANSFER_IN = "TRANSFER_IN", "Transfer In"
        RETURN_IN = "RETURN_IN", "Return In"
        RETURN_OUT = "RETURN_OUT", "Return Out"
        DAMAGE = "DAMAGE", "Damage"
        ADJUSTMENT_IN = "ADJUSTMENT_IN", "Adjustment In"
        ADJUSTMENT_OUT = "ADJUSTMENT_OUT", "Adjustment Out"
        REVERSAL = "REVERSAL", "Reversal"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    transaction = models.ForeignKey(
        InventoryTransaction,
        on_delete=models.PROTECT,
        related_name="ledger_entries",
    )

    transaction_line = models.ForeignKey(
        InventoryTransactionLine,
        on_delete=models.PROTECT,
        related_name="ledger_entries",
    )

    location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        related_name="inventory_ledger_entries",
    )

    product = models.ForeignKey(
        "products.Product",
        on_delete=models.PROTECT,
        related_name="inventory_ledger_entries",
    )

    entry_type = models.CharField(
        max_length=20,
        choices=EntryType.choices,
    )

    quantity_change = models.DecimalField(
        **QUANTITY_FIELD,
    )

    balance_before = models.DecimalField(
        **QUANTITY_FIELD,
    )

    balance_after = models.DecimalField(
        **QUANTITY_FIELD,
    )

    unit_cost = models.DecimalField(
        **COST_FIELD,
        default=0,
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_ledger_actions",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_change__gt=0) | Q(quantity_change__lt=0),
                name="inventory_ledger_nonzero_movement",
            ),
            models.CheckConstraint(
                condition=Q(balance_before__gte=0),
                name="inventory_ledger_balance_before_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(balance_after__gte=0),
                name="inventory_ledger_balance_after_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(
                    balance_after=F("balance_before") + F("quantity_change")
                ),
                name="inventory_ledger_balance_reconciles",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0),
                name="inventory_ledger_unit_cost_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and InventoryLedgerEntry.objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "Posted inventory ledger entries cannot be edited. "
                "Create a reversal and replacement transaction."
            )

        if self.transaction_id != self.transaction_line.transaction_id:
            raise ValidationError(
                "The ledger entry and transaction line must belong to the same transaction."
            )

        if self.product_id != self.transaction_line.product_id:
            raise ValidationError(
                "The ledger product must match the transaction line product."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Posted inventory ledger entries cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.transaction.reference} - "
            f"{self.product.sku} - {self.quantity_change}"
        )
from .movement_models import (
    InventoryTransfer,
    InventoryTransferDispatch,
    InventoryTransferDispatchLine,
    InventoryTransferReceipt,
    InventoryTransferReceiptLine,
)

from .movement_models import (
    InventoryTransfer,
    InventoryTransferDispatch,
    InventoryTransferDispatchLine,
    InventoryTransferReceipt,
    InventoryTransferReceiptLine,
    InventoryTransferException,
    InventoryTransferExceptionAction,
    InventoryTransferExceptionHistory,
)