"""
Director invitations.

A superuser invites a new Owner / Director by email. The link in the email
works once and expires after 72 hours. Accepting it creates the Director
account with the Owner / Director role.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.role_catalog import ROLE_CONFIG

from .director_auth.models import DirectorInvitation
from .models import StaffAuditLog, StaffProfile, User
from .staff_invitations import new_employee_number


DIRECTOR_ROLE_NAME = "Owner / Director"
INVITATION_LIFETIME = timedelta(hours=72)
INVALID_LINK_MESSAGE = (
    "This invitation link is invalid, has expired, or has already been used. "
    "Ask a Bofik Director to send you a new invitation."
)


# ============================================================
# HELPERS
# ============================================================

class IsSuperuserOnly(BasePermission):
    message = "Only a superuser can invite Directors."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)


class InvitationRejected(APIException):
    status_code = 400
    default_detail = INVALID_LINK_MESSAGE
    default_code = "invitation_rejected"


class EmailDeliveryFailed(APIException):
    status_code = 503
    default_detail = "The invitation email could not be sent. Please try again."
    default_code = "email_delivery_failed"


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def find_usable_invitation(token: str) -> DirectorInvitation | None:
    invitation = (
        DirectorInvitation.objects
        .select_related("created_by")
        .filter(token_hash=hash_token(token))
        .first()
    )

    if invitation is None or not invitation.is_usable:
        return None

    return invitation


def send_invitation_email(invitation: DirectorInvitation, token: str) -> None:
    link = (
        f"{settings.FRONTEND_URL.rstrip('/')}"
        f"/executive/accept-invite?token={token}"
    )

    body = (
        "Hello,\n\n"
        "You have been invited to join Bofik as an Owner / Director.\n\n"
        "Set up your account with this link. It works once and expires "
        "in 72 hours:\n"
        f"{link}\n\n"
        "If you did not expect this invitation, you can ignore this email."
    )

    try:
        send_mail(
            subject="You are invited to join Bofik as a Director",
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[invitation.email],
            fail_silently=False,
        )
    except OSError as error:
        # Raised inside the transaction, so the invitation is not kept.
        raise EmailDeliveryFailed() from error


# ============================================================
# SERIALIZERS
# ============================================================

class DirectorInvitationSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )
    status = serializers.SerializerMethodField()

    class Meta:
        model = DirectorInvitation
        fields = (
            "id",
            "email",
            "status",
            "expires_at",
            "created_by_email",
            "accepted_at",
            "revoked_at",
            "created_at",
        )
        read_only_fields = fields

    def get_status(self, obj) -> str:
        if (
            obj.status == DirectorInvitation.Status.PENDING
            and obj.expires_at <= timezone.now()
        ):
            return DirectorInvitation.Status.EXPIRED
        return obj.status


class DirectorInvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        email = value.strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "This email address is already registered."
            )

        if DirectorInvitation.objects.filter(
            email__iexact=email,
            status=DirectorInvitation.Status.PENDING,
        ).exists():
            raise serializers.ValidationError(
                "An invitation is already pending for this email. Revoke it first."
            )

        return email


class DirectorInvitationVerifySerializer(serializers.Serializer):
    token = serializers.CharField(max_length=128)


class DirectorInvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=128)
    password = serializers.CharField(write_only=True, min_length=10)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    phone_number = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
    )

    def validate_phone_number(self, value):
        value = value.strip()

        if not value:
            return None

        if User.objects.filter(phone_number=value).exists():
            raise serializers.ValidationError(
                "This phone number is already registered."
            )

        return value


# ============================================================
# VIEWS
# ============================================================

class DirectorInvitationListCreateView(APIView):
    permission_classes = [IsSuperuserOnly]

    def get(self, request):
        queryset = (
            DirectorInvitation.objects
            .select_related("created_by")
            .order_by("-created_at")
        )

        return Response(
            DirectorInvitationSerializer(queryset, many=True).data
        )

    def post(self, request):
        serializer = DirectorInvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if not Group.objects.filter(name=DIRECTOR_ROLE_NAME).exists():
            raise InvitationRejected(
                "The Owner / Director role is not set up yet. "
                "Run setup_staff_roles first."
            )

        token = generate_token()

        with transaction.atomic():
            invitation = DirectorInvitation.objects.create(
                email=serializer.validated_data["email"],
                token_hash=hash_token(token),
                expires_at=timezone.now() + INVITATION_LIFETIME,
                created_by=request.user,
            )

            send_invitation_email(invitation, token)

        return Response(
            DirectorInvitationSerializer(invitation).data,
            status=201,
        )


class DirectorInvitationRevokeView(APIView):
    permission_classes = [IsSuperuserOnly]

    def post(self, request, invitation_id):
        invitation = get_object_or_404(
            DirectorInvitation.objects.select_related("created_by"),
            pk=invitation_id,
        )

        if invitation.status != DirectorInvitation.Status.PENDING:
            raise InvitationRejected(
                "Only a pending invitation can be revoked."
            )

        invitation.status = DirectorInvitation.Status.REVOKED
        invitation.revoked_by = request.user
        invitation.revoked_at = timezone.now()
        invitation.save(
            update_fields=["status", "revoked_by", "revoked_at", "updated_at"]
        )

        return Response(DirectorInvitationSerializer(invitation).data)


class DirectorInvitationVerifyView(APIView):
    """Public. Checks an invitation link before the form is shown."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = DirectorInvitationVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        invitation = find_usable_invitation(
            serializer.validated_data["token"]
        )

        if invitation is None:
            raise InvitationRejected()

        return Response({
            "email": invitation.email,
            "expires_at": invitation.expires_at,
        })


class DirectorInvitationAcceptView(APIView):
    """Public. Uses an invitation link once to create the Director account."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = DirectorInvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            invitation = (
                DirectorInvitation.objects
                .select_for_update()
                .select_related("created_by")
                .filter(token_hash=hash_token(data["token"]))
                .first()
            )

            if invitation is None or not invitation.is_usable:
                raise InvitationRejected()

            if User.objects.filter(email__iexact=invitation.email).exists():
                raise InvitationRejected(
                    "An account already exists for this invitation. Sign in instead."
                )

            group = Group.objects.filter(name=DIRECTOR_ROLE_NAME).first()
            role_config = ROLE_CONFIG.get(DIRECTOR_ROLE_NAME)

            if group is None or role_config is None:
                raise InvitationRejected(
                    "The Owner / Director role is not set up yet. "
                    "Ask a Bofik Director to send a new invitation later."
                )

            user = User.objects.create_user(
                email=invitation.email,
                password=data["password"],
                first_name=data["first_name"].strip(),
                last_name=data["last_name"].strip(),
                phone_number=data.get("phone_number") or None,
            )

            staff = StaffProfile.objects.create(
                user=user,
                employee_number=new_employee_number(),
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
                    "primary_role": group.name,
                    "department": role_config["department"],
                    "job_title": role_config["job_title"],
                    "employee_number": staff.employee_number,
                    "director_invitation": True,
                },
            )

            invitation.status = DirectorInvitation.Status.ACCEPTED
            invitation.accepted_user = user
            invitation.accepted_at = timezone.now()
            invitation.save(
                update_fields=["status", "accepted_user", "accepted_at", "updated_at"]
            )

        return Response(
            {
                "email": user.email,
                "message": "Your Director account is ready. You can sign in now.",
            },
            status=201,
        )
