
import uuid

from django.conf import settings
from django.db import models

from apps.accounts.models import CustomerProfile


class CustomerChannel(models.Model):
    """Records the channels through which a customer interacts with Bofik."""

    class Channel(models.TextChoices):
        WALK_IN = "WALK_IN", "Walk-in"
        ONLINE = "ONLINE", "Online"
        PHONE = "PHONE", "Phone"
        OTHER = "OTHER", "Other"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    customer = models.ForeignKey(
        CustomerProfile,
        on_delete=models.PROTECT,
        related_name="channels",
    )

    channel = models.CharField(
        max_length=20,
        choices=Channel.choices,
    )

    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "channel"],
                name="unique_customer_channel",
            )
        ]

    def __str__(self):
        return f"{self.customer.user.email} - {self.channel}"


class CustomerNote(models.Model):
    """Internal notes recorded by authorised Bofik staff."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    customer = models.ForeignKey(
        CustomerProfile,
        on_delete=models.PROTECT,
        related_name="staff_notes",
    )

    note = models.TextField()

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="customer_notes_created",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("view_customer_records", "Can view customer records"),
            ("manage_customer_records", "Can manage customer records"),
            (
                "view_customer_purchase_history",
                "Can view customer purchase history",
            ),
            (
                "view_customer_financial_records",
                "Can view customer financial records",
            ),
            (
                "manage_customer_accounts",
                "Can manage customer accounts",
            ),
            (
                "manage_customer_complaints",
                "Can manage customer complaints",
            ),
            (
                "restrict_customer_accounts",
                "Can restrict customer accounts",
            ),
            (
                "export_customer_records",
                "Can export customer records",
            ),
        ]

    def __str__(self):
        return f"Note for {self.customer.user.email}"


class CustomerRestriction(models.Model):
    """Auditable restrictions placed on customer accounts."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        REVOKED = "REVOKED", "Revoked"

    class RestrictionType(models.TextChoices):
        ACCOUNT = "ACCOUNT", "Account restriction"
        PURCHASING = "PURCHASING", "Purchasing restriction"
        CREDIT = "CREDIT", "Credit restriction"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    customer = models.ForeignKey(
        CustomerProfile,
        on_delete=models.PROTECT,
        related_name="restrictions",
    )

    restriction_type = models.CharField(
        max_length=20,
        choices=RestrictionType.choices,
    )

    reason = models.TextField()

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="customer_restrictions_created",
    )

    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="customer_restrictions_revoked",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.customer.user.email} - {self.restriction_type}"
