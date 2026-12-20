import uuid

from django.conf import settings
from django.db import models


class Notification(models.Model):
    """One notification for one recipient.

    An event that concerns both Directors creates one row per Director,
    so each of them has their own read state. ``event_id`` ties those
    rows together.
    """

    class Category(models.TextChoices):
        PRODUCTS = "PRODUCTS", "Products"
        STAFF = "STAFF", "Staff"
        LOCATIONS = "LOCATIONS", "Locations"
        INVENTORY = "INVENTORY", "Inventory"
        SECURITY = "SECURITY", "Security"

    class Severity(models.TextChoices):
        INFO = "INFO", "Info"
        IMPORTANT = "IMPORTANT", "Important"
        CRITICAL = "CRITICAL", "Critical"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    event_id = models.UUIDField(db_index=True)

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    event_type = models.CharField(max_length=60, db_index=True)

    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        db_index=True,
    )

    severity = models.CharField(
        max_length=10,
        choices=Severity.choices,
        default=Severity.INFO,
    )

    title = models.CharField(max_length=200)
    message = models.TextField()

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    # Snapshot, so the notification still reads correctly if the
    # actor's name changes or the account is later removed.
    actor_name = models.CharField(max_length=200, blank=True)

    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=64, blank=True)

    metadata = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["recipient", "read_at"],
                name="notif_recipient_read_idx",
            ),
            models.Index(
                fields=["recipient", "-created_at"],
                name="notif_recipient_created_idx",
            ),
        ]

    @property
    def is_read(self):
        return self.read_at is not None

    def __str__(self):
        return f"{self.event_type} -> {self.recipient_id}"
