"""Director invitation workflow.

Bofik has two Directors with equal power. A Director account can only be
created through a single-use, emailed invitation code:

1. A superuser (first Director) or an existing Director issues an invitation
   for an email address.
2. The invitee opens the emailed link and sets their own password.
3. From then on they sign in with email and password. There is no emailed
   code at every login.

The invitation code is random and only its SHA-256 hash is stored.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .director_protection import DIRECTOR_ROLE_NAME, count_active_directors
from .models import StaffAuditLog, StaffProfile, User
from .director_auth.models import DirectorInvitation
from .role_catalog import ROLE_CONFIG

from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors

MIN_PASSWORD_LENGTH = 10

INVALID_LINK_MESSAGE = "This invitation link is invalid or has expired."


class InvitationError(Exception):
    """A business-rule failure that maps to an HTTP error."""

    def __init__(self, message, status_code=400, field_errors=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.field_errors = field_errors or {}


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token():
    return secrets.token_urlsafe(32)


def max_directors():
    return getattr(settings, "BOFIK_MAX_DIRECTORS", 2)


def invitation_hours():
    return getattr(settings, "BOFIK_DIRECTOR_INVITATION_HOURS", 48)


def expire_stale_invitations():
    """Mark pending invitations past their expiry as EXPIRED."""

    return DirectorInvitation.objects.filter(
        status=DirectorInvitation.Status.PENDING,
        expires_at__lte=timezone.now(),
    ).update(status=DirectorInvitation.Status.EXPIRED)


def pending_invitation_count():
    return DirectorInvitation.objects.filter(
        status=DirectorInvitation.Status.PENDING,
        expires_at__gt=timezone.now(),
    ).count()


def _lock_director_role():
    """Serialise capacity checks across concurrent requests."""

    try:
        return Group.objects.select_for_update().get(
            name=DIRECTOR_ROLE_NAME
        )
    except Group.DoesNotExist:
        raise InvitationError(
            "The Owner / Director role does not exist yet. "
            "Run: python manage.py setup_staff_roles",
            status_code=500,
        )


def _invitation_link(token):
    base = settings.FRONTEND_BASE_URL.rstrip("/")

    return f"{base}/executive/accept-invite?token={token}"


def _send_invitation_email(invitation, token):
    link = _invitation_link(token)

    send_mail(
        subject="You have been invited to Bofik as a Director",
        message=(
            "You have been invited to join Bofik as a Director.\n\n"
            "Open this link to set your password and activate your "
            "account:\n\n"
            f"{link}\n\n"
            f"The link works once and expires in {invitation_hours()} "
            "hours.\n\n"
            "If you were not expecting this invitation, ignore this "
            "email. Nothing will happen to your account."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
        fail_silently=False,
    )


# ------------------------------------------------------------
# Issue and revoke
# ------------------------------------------------------------

@transaction.atomic
def issue_director_invitation(*, email, issued_by):
    """Create an invitation and email the one-time link.

    Returns the saved invitation. The token itself is only ever sent by
    email and is never stored or returned.
    """

    email = (email or "").strip().lower()

    if not email:
        raise InvitationError(
            "An email address is required.",
            field_errors={"email": ["This field is required."]},
        )

    if User.objects.filter(email__iexact=email).exists():
        raise InvitationError(
            "This email address is already registered.",
            field_errors={
                "email": ["This email address is already registered."]
            },
        )

    _lock_director_role()
    expire_stale_invitations()

    # A new invitation replaces an older pending one for the same email.
    now = timezone.now()
    DirectorInvitation.objects.filter(
        email__iexact=email,
        status=DirectorInvitation.Status.PENDING,
    ).update(
        status=DirectorInvitation.Status.REVOKED,
        revoked_by=issued_by,
        revoked_at=now,
    )

    limit = max_directors()

    if count_active_directors() + pending_invitation_count() >= limit:
        raise InvitationError(
            f"Bofik allows at most {limit} Directors. Active Directors "
            "and pending invitations already reach that limit.",
            status_code=409,
        )

    token = generate_token()

    invitation = DirectorInvitation.objects.create(
        email=email,
        token_hash=hash_token(token),
        expires_at=now + timedelta(hours=invitation_hours()),
        created_by=issued_by,
    )

    try:
        _send_invitation_email(invitation, token)
    except Exception as exc:
        # Roll the invitation back: an invitation nobody received
        # would only block the capacity limit.
        raise InvitationError(
            "The invitation email could not be sent. "
            "Check the email settings and try again.",
            status_code=502,
        ) from exc

    notify_directors(
        event_type="director.invited",
        category=Notification.Category.SECURITY,
        severity=Notification.Severity.IMPORTANT,
        title="Director invitation sent",
        message=(
            f"{actor_label(issued_by)} invited {invitation.email} "
            "to become a Director."
        ),
        actor=issued_by,
        object_type="director_invitation",
        object_id=invitation.pk,
        metadata={"email": invitation.email},
    )

    return invitation


@transaction.atomic
def revoke_director_invitation(*, invitation, revoked_by):
    invitation = DirectorInvitation.objects.select_for_update().get(
        pk=invitation.pk
    )

    if invitation.status != DirectorInvitation.Status.PENDING:
        raise InvitationError(
            "Only a pending invitation can be revoked.",
            status_code=400,
        )

    invitation.status = DirectorInvitation.Status.REVOKED
    invitation.revoked_by = revoked_by
    invitation.revoked_at = timezone.now()
    invitation.save(
        update_fields=["status", "revoked_by", "revoked_at", "updated_at"]
    )

    notify_directors(
        event_type="director.invitation_revoked",
        category=Notification.Category.SECURITY,
        severity=Notification.Severity.IMPORTANT,
        title="Director invitation revoked",
        message=(
            f"{actor_label(revoked_by)} revoked the Director "
            f"invitation sent to {invitation.email}."
        ),
        actor=revoked_by,
        object_type="director_invitation",
        object_id=invitation.pk,
        metadata={"email": invitation.email},
    )

    return invitation


# ------------------------------------------------------------
# Verify and accept (public)
# ------------------------------------------------------------

def _usable_invitation_or_error(token, *, lock=False):
    """Find a usable invitation. Every failure gives the same message so
    the endpoint never reveals whether a code exists."""

    if not token or not isinstance(token, str):
        raise InvitationError(INVALID_LINK_MESSAGE)

    queryset = DirectorInvitation.objects.all()

    if lock:
        queryset = queryset.select_for_update()

    invitation = queryset.filter(token_hash=hash_token(token)).first()

    if invitation is None:
        raise InvitationError(INVALID_LINK_MESSAGE)

    if (
        invitation.status == DirectorInvitation.Status.PENDING
        and invitation.expires_at <= timezone.now()
    ):
        invitation.status = DirectorInvitation.Status.EXPIRED
        invitation.save(update_fields=["status", "updated_at"])

    if not invitation.is_usable:
        raise InvitationError(INVALID_LINK_MESSAGE)

    return invitation


def verify_director_invitation(token):
    return _usable_invitation_or_error(token)


def _next_employee_number():
    index = 1

    while True:
        candidate = f"BOF-DIR-{index:03d}"

        if not StaffProfile.objects.filter(
            employee_number=candidate
        ).exists():
            return candidate

        index += 1


@transaction.atomic
def accept_director_invitation(
    *,
    token,
    password,
    first_name,
    last_name,
    phone_number=None,
    employee_number=None,
):
    """Create the Director account from a valid invitation."""

    invitation = _usable_invitation_or_error(token, lock=True)

    _lock_director_role()

    if User.objects.filter(email__iexact=invitation.email).exists():
        raise InvitationError(INVALID_LINK_MESSAGE)

    # The pending invitation being accepted is counted by
    # pending_invitation_count(), so only active Directors are checked.
    if count_active_directors() >= max_directors():
        raise InvitationError(
            f"Bofik already has {max_directors()} active Directors.",
            status_code=409,
        )

    first_name = (first_name or "").strip()
    last_name = (last_name or "").strip()

    errors = {}

    if not first_name:
        errors["first_name"] = ["This field is required."]

    if not last_name:
        errors["last_name"] = ["This field is required."]

    if not password or len(password) < MIN_PASSWORD_LENGTH:
        errors["password"] = [
            f"Use at least {MIN_PASSWORD_LENGTH} characters."
        ]
    else:
        try:
            validate_password(
                password,
                user=User(
                    email=invitation.email,
                    first_name=first_name,
                    last_name=last_name,
                ),
            )
        except DjangoValidationError as exc:
            errors["password"] = list(exc.messages)

    employee_number = (employee_number or "").strip()

    if employee_number:
        if StaffProfile.objects.filter(
            employee_number=employee_number
        ).exists():
            errors["employee_number"] = [
                "This employee number already exists."
            ]
    else:
        employee_number = _next_employee_number()

    if errors:
        raise InvitationError(
            "Please correct the highlighted fields.",
            field_errors=errors,
        )

    role_config = ROLE_CONFIG[DIRECTOR_ROLE_NAME]
    group = Group.objects.get(name=DIRECTOR_ROLE_NAME)

    user = User.objects.create_user(
        email=invitation.email,
        password=password,
        first_name=first_name,
        last_name=last_name,
        phone_number=(phone_number or "").strip() or None,
        is_active=True,
        is_staff=True,
    )

    staff = StaffProfile.objects.create(
        user=user,
        employee_number=employee_number,
        department=role_config["department"],
        job_title=role_config["job_title"],
        date_joined=timezone.localdate(),
        created_by=invitation.created_by,
    )

    user.groups.add(group)

    StaffAuditLog.objects.create(
        staff=staff,
        performed_by=invitation.created_by,
        action=StaffAuditLog.Action.CREATED,
        details={
            "primary_role": DIRECTOR_ROLE_NAME,
            "department": role_config["department"],
            "job_title": role_config["job_title"],
            "employee_number": employee_number,
            "created_via": "director_invitation",
            "invitation_id": str(invitation.pk),
        },
    )

    invitation.status = DirectorInvitation.Status.ACCEPTED
    invitation.accepted_user = user
    invitation.accepted_at = timezone.now()
    invitation.save(
        update_fields=[
            "status",
            "accepted_user",
            "accepted_at",
            "updated_at",
        ]
    )

    notify_directors(
        event_type="director.joined",
        category=Notification.Category.SECURITY,
        severity=Notification.Severity.CRITICAL,
        title="A new Director joined",
        message=(
            f"{actor_label(user)} accepted the invitation and is now "
            "a Bofik Director."
        ),
        actor=user,
        object_type="staff",
        object_id=staff.pk,
        metadata={"email": user.email},
    )

    return user
