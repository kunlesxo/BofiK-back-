
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class DirectorInvitation(models.Model):
    """
    Secure, single-use invitation for registering a Bofik Director.
    The actual invitation token is never stored in the database.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REVOKED = "REVOKED", "Revoked"
        EXPIRED = "EXPIRED", "Expired"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    email = models.EmailField(
        db_index=True,
    )

    token_hash = models.CharField(
        max_length=64,
        unique=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    expires_at = models.DateTimeField()

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="director_invitations_created",
    )

    accepted_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="accepted_director_invitation",
    )

    accepted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="director_invitations_revoked",
    )

    revoked_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["email", "status"],
                name="director_inv_email_status_idx",
            ),
            models.Index(
                fields=["status", "expires_at"],
                name="director_inv_status_exp_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(status="PENDING"),
                name="unique_pending_director_invitation_email",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="ACCEPTED",
                        accepted_user__isnull=False,
                        accepted_at__isnull=False,
                        revoked_by__isnull=True,
                        revoked_at__isnull=True,
                    )
                    | Q(
                        status="REVOKED",
                        accepted_user__isnull=True,
                        accepted_at__isnull=True,
                        revoked_by__isnull=False,
                        revoked_at__isnull=False,
                    )
                    | Q(
                        status__in=["PENDING", "EXPIRED"],
                        accepted_user__isnull=True,
                        accepted_at__isnull=True,
                        revoked_by__isnull=True,
                        revoked_at__isnull=True,
                    )
                ),
                name="director_invitation_status_consistency",
            ),
        ]

    def clean(self):
        super().clean()

        if self.status == self.Status.ACCEPTED:
            if not self.accepted_user_id or not self.accepted_at:
                raise ValidationError(
                    "An accepted invitation requires an accepting user and timestamp."
                )

        if self.status == self.Status.REVOKED:
            if not self.revoked_by_id or not self.revoked_at:
                raise ValidationError(
                    "A revoked invitation requires the revoking user and timestamp."
                )

        if self.status in [self.Status.PENDING, self.Status.EXPIRED]:
            if self.accepted_user_id or self.accepted_at:
                raise ValidationError(
                    "A pending or expired invitation cannot have an accepting user."
                )

            if self.revoked_by_id or self.revoked_at:
                raise ValidationError(
                    "A pending or expired invitation cannot have revocation details."
                )

    @property
    def is_usable(self):
        return (
            self.status == self.Status.PENDING
            and self.expires_at > timezone.now()
        )

    def __str__(self):
        return f"{self.email} - {self.status}"


class DirectorBootstrap(models.Model):
    """
    Permanent record that prevents uncontrolled recreation
    of the first Director account.
    """

    id = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False,
    )

    provisioned_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="director_bootstrap_record",
    )

    provisioned_at = models.DateTimeField(
        default=timezone.now,
        editable=False,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(id=1),
                name="director_bootstrap_singleton_id",
            ),
        ]

    def __str__(self):
        return f"Initial Director provisioned: {self.provisioned_user.email}"
