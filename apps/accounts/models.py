
import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager, Group
from django.db import models
from django.db.models import Q


class UserManager(BaseUserManager):
    """Manager for email-based user accounts."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")

        email = self.normalize_email(email)

        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)

        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("A superuser must have is_staff=True.")

        if extra_fields.get("is_superuser") is not True:
            raise ValueError("A superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Central identity for customers, merchants and Bofik personnel."""

    username = None

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    email = models.EmailField(
        unique=True,
        db_index=True,
    )

    phone_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
    )

    email_verified = models.BooleanField(default=False)
    phone_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.email


class CustomerProfile(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="customer_profile",
    )

    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, default="Nigeria")

    photo = models.ImageField(
        upload_to="profiles/customers/",
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Customer: {self.user.email}"



class StaffProfile(models.Model):

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        TERMINATED = "TERMINATED", "Terminated"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    user = models.OneToOneField(
        User,
        on_delete=models.PROTECT,
        related_name="staff_profile",
    )

    employee_number = models.CharField(
        max_length=30,
        unique=True,
    )

    department = models.CharField(max_length=100)
    job_title = models.CharField(max_length=100)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )

    date_joined = models.DateField()

    photo = models.ImageField(
        upload_to="profiles/staff/",
        blank=True,
        null=True,
    )

    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_staff_profiles",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("view_customers", "Can view customer records"),
            ("manage_customers", "Can manage customer records"),
            ("view_customer_purchase_history", "Can view customer purchase history"),
            ("view_customer_financial_records", "Can view customer financial records"),
            ("manage_customer_accounts", "Can manage customer accounts"),
            ("manage_customer_complaints", "Can manage customer complaints"),
            ("restrict_customer_accounts", "Can restrict customer accounts"),
            ("export_customer_records", "Can export customer records"),
            ("view_company_dashboard", "Can view company dashboard"),
            ("manage_staff", "Can manage staff"),
            ("view_sales", "Can view sales"),
            ("manage_sales", "Can manage sales"),
            ("approve_discounts", "Can approve sales discounts"),
            ("view_inventory", "Can view inventory"),
            ("receive_stock", "Can receive stock"),
            ("issue_stock", "Can issue stock"),
            ("initiate_stock_transfers", "Can initiate stock transfers"),
            ("approve_stock_transfers", "Can approve stock transfers"),
            ("manage_stock_counts", "Can manage stock counts"),
            ("initiate_stock_adjustments", "Can initiate stock adjustments"),
            ("approve_stock_adjustments", "Can approve stock adjustments"),
            ("view_procurement", "Can view procurement"),
            ("manage_procurement", "Can manage procurement"),
            ("view_financial_records", "Can view financial records"),
            ("manage_financial_records", "Can manage financial records"),
            ("reconcile_payments", "Can reconcile payments"),
            ("approve_expenses", "Can approve expenses"),
            ("approve_refunds", "Can approve refunds"),
            ("approve_credit", "Can approve customer credit"),
            ("view_reports", "Can view management reports"),
            ("manage_deliveries", "Can manage deliveries"),
            ("view_assigned_deliveries", "Can view assigned deliveries"),
            ("update_delivery_status", "Can update delivery status"),
            ("manage_system_settings", "Can manage system settings"),
            ("manage_suppliers", "Can manage suppliers"),
        ]

    def __str__(self):
        return f"{self.employee_number} - {self.user.email}"

class StaffAuditLog(models.Model):
    class Action(models.TextChoices):
        CREATED = "CREATED", "Staff created"
        UPDATED = "UPDATED", "Staff updated"
        ROLE_ASSIGNED = "ROLE_ASSIGNED", "Role assigned"
        ROLE_REMOVED = "ROLE_REMOVED", "Role removed"
        SUSPENDED = "SUSPENDED", "Staff suspended"
        REACTIVATED = "REACTIVATED", "Staff reactivated"
        TERMINATED = "TERMINATED", "Staff terminated"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    staff = models.ForeignKey(
        StaffProfile,
        on_delete=models.PROTECT,
        related_name="audit_logs",
    )

    performed_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="staff_actions_performed",
    )

    action = models.CharField(
        max_length=30,
        choices=Action.choices,
    )

    details = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} - {self.staff.employee_number}"


class StaffInvitation(models.Model):
    """
    One-time sign-up code for a new staff member.
    The code is shown once, when created. Only its hash is stored.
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

    email = models.EmailField(db_index=True)

    role = models.ForeignKey(
        Group,
        on_delete=models.PROTECT,
        related_name="staff_invitations",
    )

    token_hash = models.CharField(max_length=64, unique=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    expires_at = models.DateTimeField()

    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="staff_invitations_created",
    )

    accepted_user = models.OneToOneField(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="accepted_staff_invitation",
    )

    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(status="PENDING"),
                name="unique_pending_staff_invitation_per_email",
            ),
        ]

    def __str__(self):
        return f"Staff invitation for {self.email} ({self.status})"
from .director_auth.models import (
    DirectorBootstrap,
    DirectorInvitation,
)