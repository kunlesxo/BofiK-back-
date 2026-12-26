"""
Unit codes: Bofik's reference for a quantity of one product at one location.

- A code is created by the Technology room for each shipment of one product to a
  warehouse or branch. Codes are never merged.
- Remaining stock = received minus sold, shortages, damage and transfers out.
- Reserved stock is held against placed sales orders until they are released or
  cancelled. Available stock = remaining minus reserved.
- A code closes when its remaining stock reaches zero.
- Every change is written to UnitCodeEvent, which is append-only.
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class UnitCode(models.Model):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        STOPPED = "STOPPED", "Sales stopped"
        CLOSED = "CLOSED", "Closed"

    class Origin(models.TextChoices):
        WAREHOUSE_RECEIPT = "WAREHOUSE_RECEIPT", "Warehouse receipt"
        TRANSFER_IN = "TRANSFER_IN", "Transfer in"
        OPENING_STOCK = "OPENING_STOCK", "Opening stock"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, unique=True)
    product = models.ForeignKey(
        "products.Product", on_delete=models.PROTECT, related_name="unit_codes"
    )
    location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        related_name="unit_codes",
    )
    unit_of_measure = models.ForeignKey(
        "products.UnitOfMeasure", on_delete=models.PROTECT, related_name="unit_codes"
    )
    origin = models.CharField(max_length=20, choices=Origin.choices)
    source_code = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="child_codes",
    )
    purchase = models.ForeignKey(
        "purchases.Purchase",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="unit_codes",
    )
    price_submission = models.ForeignKey(
        "purchases.PriceSubmission",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="unit_codes",
    )
    cost_per_unit = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    counted_quantity = models.PositiveIntegerField(null=True, blank=True)
    receipt_confirmed_at = models.DateTimeField(null=True, blank=True)
    receipt_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="confirmed_unit_receipts",
    )
    total_cost = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    quantity_received = models.PositiveIntegerField()
    quantity_remaining = models.PositiveIntegerField()
    quantity_reserved = models.PositiveIntegerField(default=0)
    # Base price (walk-ins below the retail minimum). Retail and wholesale apply from their minimum quantities.
    price = models.DecimalField(max_digits=12, decimal_places=2)
    retail_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    wholesale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    retail_min_quantity = models.PositiveIntegerField(default=10)
    wholesale_min_quantity = models.PositiveIntegerField(default=50)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    received_on = models.DateField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_unit_codes",
    )
    stop_reason = models.TextField(blank=True)
    stopped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stopped_unit_codes",
    )
    stopped_at = models.DateTimeField(null=True, blank=True)
    restart_requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="requested_unit_restarts",
    )
    restart_requested_at = models.DateTimeField(null=True, blank=True)
    restart_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_unit_restarts",
    )
    restart_approved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("create_unit_code", "Can create unit codes"),
            ("set_unit_price", "Can set unit code prices"),
            ("stop_unit_sales", "Can stop sales on a unit code and request a restart"),
            ("approve_unit_restart", "Can approve the restart of a stopped unit code"),
            ("move_unit_stock", "Can move unit stock to another location"),
            ("report_unit_shortage", "Can report shortage or damage on a unit code"),
            ("view_unit_codes", "Can view unit codes at accessible locations"),
            ("view_all_unit_codes", "Can view unit codes at every location"),
            ("create_sales_order", "Can create sales orders against unit codes"),
            ("release_sales_order", "Can release goods on a sales order"),
            ("confirm_receipt", "Can confirm receipt of stock by counting it"),
            ("request_stock_adjustment", "Can request a stock adjustment or opening stock"),
            ("approve_stock_adjustment", "Can approve stock adjustments and opening stock"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_received__gt=0),
                name="unit_code_received_positive",
            ),
            models.CheckConstraint(
                condition=Q(quantity_remaining__lte=F("quantity_received")),
                name="unit_code_remaining_within_received",
            ),
            models.CheckConstraint(
                condition=Q(quantity_reserved__lte=F("quantity_remaining")),
                name="unit_code_reserved_within_remaining",
            ),
        ]

    def __str__(self):
        return self.code

    @property
    def available_quantity(self):
        return self.quantity_remaining - self.quantity_reserved


class UnitCodeEvent(models.Model):
    """Append-only history of a unit code. Rows can never be edited or deleted."""

    class EventType(models.TextChoices):
        CREATED = "CREATED", "Created"
        RECEIPT_CONFIRMED = "RECEIPT_CONFIRMED", "Receipt confirmed by count"
        ADJUSTMENT = "ADJUSTMENT", "Stock adjustment"
        PRICE_CHANGED = "PRICE_CHANGED", "Price changed"
        PRICE_SUBMITTED = "PRICE_SUBMITTED", "Price submitted for approval"
        PRICE_REJECTED = "PRICE_REJECTED", "Price rejected"
        SENT_OUT = "SENT_OUT", "Sent to another location"
        RECEIVED_IN = "RECEIVED_IN", "Received from another location"
        RESERVED = "RESERVED", "Reserved on sales order"
        RESERVATION_CANCELLED = "RESERVATION_CANCELLED", "Reservation cancelled"
        SALE_RELEASED = "SALE_RELEASED", "Sale released"
        SHORTAGE = "SHORTAGE", "Shortage reported"
        DAMAGE = "DAMAGE", "Damage reported"
        STOPPED = "STOPPED", "Sales stopped"
        RESTART_REQUESTED = "RESTART_REQUESTED", "Restart requested"
        RESTARTED = "RESTARTED", "Restarted"
        CLOSED = "CLOSED", "Closed"

    unit_code = models.ForeignKey(
        UnitCode, on_delete=models.PROTECT, related_name="events"
    )
    event_type = models.CharField(max_length=30, choices=EventType.choices)
    quantity_change = models.IntegerField(default=0)
    remaining_after = models.PositiveIntegerField()
    reserved_after = models.PositiveIntegerField()
    old_value = models.CharField(max_length=60, blank=True)
    new_value = models.CharField(max_length=60, blank=True)
    reference = models.CharField(max_length=60, blank=True)
    reason = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="unit_code_events",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("Unit code events are append-only and cannot be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Unit code events cannot be deleted.")


class SalesChannel(models.TextChoices):
    WALK_IN = "WALK_IN", "Walk-in"
    ONLINE = "ONLINE", "Online"
    CREDIT = "CREDIT", "Credit"


class SalesOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Awaiting release"
        RELEASED = "RELEASED", "Released"
        CANCELLED = "CANCELLED", "Cancelled"

    class PaymentStatus(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PARTIAL = "PARTIAL", "Part paid"
        PAID = "PAID", "Paid"

    reference = models.CharField(max_length=40, unique=True)
    location = models.ForeignKey(
        "locations.OrganizationalLocation",
        on_delete=models.PROTECT,
        related_name="sales_orders",
    )
    customer_name = models.CharField(max_length=255)
    # Blank means the sale was made before channels were recorded.
    channel = models.CharField(max_length=10, choices=SalesChannel.choices, blank=True)
    customer = models.ForeignKey(
        "accounts.CustomerProfile",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="unit_sales_orders",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_sales_orders",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="released_sales_orders",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cancelled_sales_orders",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True)
    payment_status = models.CharField(
        max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID
    )
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.reference


class SalesOrderLine(models.Model):
    order = models.ForeignKey(
        SalesOrder, on_delete=models.PROTECT, related_name="lines"
    )
    unit_code = models.ForeignKey(
        UnitCode, on_delete=models.PROTECT, related_name="sale_lines"
    )
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    pricing_tier = models.CharField(max_length=10, default="BASE")
    line_total = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="sales_line_quantity_positive"
            ),
            models.UniqueConstraint(
                fields=["order", "unit_code"], name="one_line_per_code_per_order"
            ),
        ]


class SalesCart(models.Model):
    """A customer's basket at one branch. Each line is one product, sold from the unit on sale for it. Checkout creates one order."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        CHECKED_OUT = "CHECKED_OUT", "Checked out"
        ABANDONED = "ABANDONED", "Abandoned"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.ForeignKey(
        "locations.OrganizationalLocation", on_delete=models.PROTECT, related_name="sales_carts"
    )
    customer_name = models.CharField(max_length=255)
    # Blank means the sale was made before channels were recorded.
    channel = models.CharField(max_length=10, choices=SalesChannel.choices, blank=True)
    customer = models.ForeignKey(
        "accounts.CustomerProfile",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="unit_sales_carts",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_carts"
    )
    order = models.OneToOneField(
        SalesOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="cart"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class SalesCartLine(models.Model):
    """One product in a cart. The unit it sells from is the live unit for that product at the branch."""

    cart = models.ForeignKey(SalesCart, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("products.Product", on_delete=models.PROTECT, related_name="cart_lines")
    quantity = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="cart_line_quantity_positive"),
            models.UniqueConstraint(fields=["cart", "product"], name="one_cart_line_per_product"),
        ]


class StockAdjustment(models.Model):
    """A change to a code's stock that someone other than the requester must approve."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Awaiting approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    unit_code = models.ForeignKey(UnitCode, on_delete=models.PROTECT, related_name="adjustments")
    quantity_change = models.IntegerField()
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_adjustments"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="decided_adjustments",
    )
    decision_notes = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.CheckConstraint(condition=~Q(quantity_change=0), name="adjustment_not_zero"),
        ]


class OpeningStockRequest(models.Model):
    """Stock already on hand when a site starts using Bofik. Counted, then approved."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Awaiting approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purchase = models.ForeignKey(
        "purchases.Purchase", on_delete=models.PROTECT, related_name="opening_stock_requests"
    )
    location = models.ForeignKey(
        "locations.OrganizationalLocation", on_delete=models.PROTECT, related_name="opening_stock_requests"
    )
    quantity = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    unit_code = models.OneToOneField(
        UnitCode, null=True, blank=True, on_delete=models.PROTECT, related_name="opening_request"
    )
    reason = models.TextField()
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_opening_stock"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="decided_opening_stock",
    )
    decision_notes = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="opening_stock_quantity_positive"),
        ]

