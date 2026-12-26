"""
Purchases and price submissions (Stage 3).

- Procurement records a purchase from a supplier: product, quantity, total cost.
- Finance submits the selling price for a purchase. One active price per purchase.
- The Technology Room creates unit codes only from an active price, and each
  code takes its cost per unit from the purchase.
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Supplier(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        permissions = [("create_supplier", "Can register suppliers")]

    def __str__(self):
        return self.name


class Purchase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=40, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchases")
    product = models.ForeignKey("products.Product", on_delete=models.PROTECT, related_name="purchases")
    unit_of_measure = models.ForeignKey(
        "products.UnitOfMeasure", on_delete=models.PROTECT, related_name="purchases"
    )
    quantity = models.PositiveIntegerField()
    quantity_allocated = models.PositiveIntegerField(default=0)
    total_cost = models.DecimalField(max_digits=16, decimal_places=2)
    purchase_date = models.DateField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_purchases"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-purchase_date", "-created_at"]
        permissions = [
            ("create_purchase", "Can record purchases"),
            ("view_purchases", "Can view purchases and price submissions"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="purchase_quantity_positive"),
            models.CheckConstraint(condition=Q(total_cost__gt=0), name="purchase_cost_positive"),
            models.CheckConstraint(
                condition=Q(quantity_allocated__lte=F("quantity")),
                name="purchase_allocation_within_quantity",
            ),
        ]

    def __str__(self):
        return self.reference

    @property
    def quantity_unallocated(self):
        return self.quantity - self.quantity_allocated

    @property
    def unit_cost(self):
        return (Decimal(self.total_cost) / Decimal(self.quantity)).quantize(Decimal("0.0001"))


DEFAULT_RETAIL_MIN_QUANTITY = 10
DEFAULT_WHOLESALE_MIN_QUANTITY = 50


class PriceSubmission(models.Model):
    """A price set for a purchase's stock, with its quantity tiers.

    Finance submits it; an operations manager approves it. Only an approved
    submission sets the prices that units and sales use.
    """

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Awaiting approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        SUPERSEDED = "SUPERSEDED", "Replaced by a newer price"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name="price_submissions")
    # Base price: walk-in customers below the retail minimum quantity.
    selling_price = models.DecimalField(max_digits=12, decimal_places=2)
    retail_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    wholesale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    retail_min_quantity = models.PositiveIntegerField(default=DEFAULT_RETAIL_MIN_QUANTITY)
    wholesale_min_quantity = models.PositiveIntegerField(default=DEFAULT_WHOLESALE_MIN_QUANTITY)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SUBMITTED)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_prices"
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_prices",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rejected_prices",
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="withdrawn_prices",
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        permissions = [
            ("submit_price", "Can submit selling prices for purchases"),
            ("approve_price_submission", "Can approve or reject submitted prices"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(selling_price__gt=0), name="price_submission_positive"),
            models.UniqueConstraint(
                fields=["purchase"],
                condition=Q(status="SUBMITTED"),
                name="one_pending_price_per_purchase",
            ),
            models.UniqueConstraint(
                fields=["purchase"],
                condition=Q(status="APPROVED"),
                name="one_approved_price_per_purchase",
            ),
        ]


class PurchaseOrder(models.Model):
    """What Bofik has asked a supplier to deliver to one site."""

    class Status(models.TextChoices):
        AWAITING_APPROVAL = "AWAITING_APPROVAL", "Awaiting approval"
        APPROVED = "APPROVED", "Approved, not yet received"
        PARTLY_RECEIVED = "PARTLY_RECEIVED", "Partly received"
        RECEIVED = "RECEIVED", "Fully received"
        CANCELLED = "CANCELLED", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=40, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    location = models.ForeignKey(
        "locations.OrganizationalLocation", on_delete=models.PROTECT, related_name="purchase_orders"
    )
    status = models.CharField(max_length=20, choices=Status.choices)
    total_amount = models.DecimalField(max_digits=16, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_purchase_orders"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="approved_purchase_orders",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("create_purchase_order", "Can raise purchase orders"),
            ("approve_purchase_order", "Can approve purchase orders above the limit"),
            ("record_goods_receipt", "Can record goods received against a purchase order"),
            ("record_supplier_invoice", "Can record and match supplier invoices"),
            ("approve_supplier_invoice", "Can approve matched supplier invoices"),
        ]


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="lines")
    product = models.ForeignKey("products.Product", on_delete=models.PROTECT, related_name="order_lines")
    unit_of_measure = models.ForeignKey(
        "products.UnitOfMeasure", on_delete=models.PROTECT, related_name="order_lines"
    )
    quantity_ordered = models.PositiveIntegerField()
    quantity_received = models.PositiveIntegerField(default=0)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity_ordered__gt=0), name="po_line_quantity_positive"),
            models.CheckConstraint(
                condition=Q(quantity_received__lte=F("quantity_ordered")),
                name="po_line_received_within_ordered",
            ),
        ]


class SupplierInvoice(models.Model):
    class Status(models.TextChoices):
        MATCHED = "MATCHED", "Matched to goods received"
        DISPUTED = "DISPUTED", "Does not match: needs a decision"
        APPROVED = "APPROVED", "Approved"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="invoices")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="invoices")
    invoice_number = models.CharField(max_length=60)
    total_amount = models.DecimalField(max_digits=16, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices)
    match_notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_invoices"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="approved_invoices",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [
            models.UniqueConstraint(fields=["supplier", "invoice_number"], name="one_invoice_number_per_supplier"),
        ]


class SupplierInvoiceLine(models.Model):
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="invoice_lines")
    quantity_invoiced = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=16, decimal_places=2)
