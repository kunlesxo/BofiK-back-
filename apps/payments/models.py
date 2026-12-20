"""
Payments (Stage 4).

- Every sales order gets its own virtual bank account when it is checked out.
- The bank confirms each credit to the backend. A credit is matched to its order
  by account number, and the order's payment status is recalculated.
- Credits that cannot be matched wait in an unmatched queue for Finance.
- Goods can only be released once the order is fully paid.
- Each day, the bank statement is reconciled against the matched payments.
"""

import uuid

from django.conf import settings
from django.db import models


class VirtualAccount(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        CLOSED = "CLOSED", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(
        "unitcodes.SalesOrder", on_delete=models.PROTECT, related_name="virtual_account"
    )
    account_number = models.CharField(max_length=20, unique=True)
    bank_name = models.CharField(max_length=100)
    provider_reference = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.account_number} ({self.order.reference})"


class Payment(models.Model):
    class Status(models.TextChoices):
        MATCHED = "MATCHED", "Matched to an order"
        UNMATCHED = "UNMATCHED", "Waiting for Finance"
        REVERSED = "REVERSED", "Reversed by the bank"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider_reference = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    account_number = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices)
    order = models.ForeignKey(
        "unitcodes.SalesOrder",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payments",
    )
    virtual_account = models.ForeignKey(
        VirtualAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="payments"
    )
    matched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="matched_payments",
    )
    received_at = models.DateTimeField(auto_now_add=True)
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-received_at"]
        permissions = [
            ("view_payments", "Can view payments"),
            ("match_payments", "Can match unmatched payments to orders"),
            ("reconcile_payments", "Can reconcile the bank statement"),
        ]

    def __str__(self):
        return self.provider_reference


class ReconciliationRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run_date = models.DateField()
    statement_total = models.DecimalField(max_digits=16, decimal_places=2)
    system_total = models.DecimalField(max_digits=16, decimal_places=2)
    difference = models.DecimalField(max_digits=16, decimal_places=2)
    missing_in_system = models.JSONField(default=list, blank=True)
    missing_in_statement = models.JSONField(default=list, blank=True)
    amount_mismatches = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="reconciliation_runs"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-run_date", "-created_at"]
