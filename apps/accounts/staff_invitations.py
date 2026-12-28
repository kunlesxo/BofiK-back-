"""
One-time staff sign-up codes.

A manager issues a code for one email address and one Bofik role. The new
staff member enters the code on the sign-up page, sets their details and a
password, and the account is created. A code works once and expires.
"""

import hashlib
import secrets
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.role_services import get_bofik_role

from .models import StaffAuditLog, StaffInvitation, StaffProfile, User
from .permissions import CanManageStaff


INVITATION_LIFETIME = timedelta(hours=72)

# No 0, O, 1, I or L, so a code can be read aloud and typed without mistakes.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVALID_CODE_MESSAGE = (
    "This code is invalid, has expired, or has already been used. "
    "Ask your manager for a new code."
)


# ============================================================
# CODE HELPERS
# ============================================================

def generate_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def hash_code(code: str) -> str:
    # Spaces, dashes and case do not matter when someone types the code.
    normalised = code.strip().upper().replace("-", "").replace(" ", "")
    return hashlib.sha256(normalised.encode()).hexdigest()


def find_usable_invitation(code: str) -> StaffInvitation | None:
    invitation = (
        StaffInvitation.objects
        .select_related("role", "created_by")
        .filter(token_hash=hash_code(code))
        .first()
    )

    if invitation is None:
        return None

    if invitation.status != StaffInvitation.Status.PENDING:
        return None

    if invitation.expires_at <= timezone.now():
        return None

    return invitation


def new_employee_number() -> str:
    while True:
        candidate = f"BFK{secrets.randbelow(10**6):06d}"
        if not StaffProfile.objects.filter(employee_number=candidate).exists():
            return candidate


class InvitationRejected(APIException):
    status_code = 400
    default_detail = INVALID_CODE_MESSAGE
    default_code = "invitation_rejected"


# ============================================================
# SERIALIZERS
# ============================================================

class StaffInvitationSerializer(serializers.ModelSerializer):
    """What a manager sees in the invitation list. Never the code."""

    role_name = serializers.CharField(source="role.name", read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = StaffInvitation
        fields = (
            "id",
            "email",
            "role_name",
            "status",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "created_at",
        )
        read_only_fields = fields

    def get_status(self, obj) -> str:
        if (
            obj.status == StaffInvitation.Status.PENDING
            and obj.expires_at <= timezone.now()
        ):
            return StaffInvitation.Status.EXPIRED
        return obj.status


class StaffInvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role_id = serializers.IntegerField()

    def validate_email(self, value):
        email = value.strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "This email address is already registered."
            )

        if StaffInvitation.objects.filter(
            email__iexact=email,
            status=StaffInvitation.Status.PENDING,
        ).exists():
            raise serializers.ValidationError(
                "A sign-up code is already pending for this email. Revoke it first."
            )

        return email

    def validate_role_id(self, value):
        try:
            group = get_bofik_role(value)
        except DjangoValidationError:
            raise serializers.ValidationError(
                "Select a valid Bofik staff role."
            )

        request = self.context.get("request")

        if (
            group.name == "Owner / Director"
            and not (request and request.user.is_superuser)
        ):
            raise serializers.ValidationError(
                "Only a superuser can invite someone as Owner / Director."
            )

        return group


class StaffInvitationVerifySerializer(serializers.Serializer):
    token = serializers.CharField(max_length=32)


class StaffInvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=32)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    phone_number = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
    )
    password = serializers.CharField(write_only=True, min_length=10)
    photo = serializers.ImageField(required=False, allow_null=True)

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

class StaffInvitationListCreateView(APIView):
    permission_classes = [CanManageStaff]

    def get(self, request):
        queryset = (
            StaffInvitation.objects
            .select_related("role")
            .order_by("-created_at")
        )

        return Response(
            StaffInvitationSerializer(queryset, many=True).data
        )

    def post(self, request):
        serializer = StaffInvitationCreateSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        code = generate_code()

        invitation = StaffInvitation.objects.create(
            email=serializer.validated_data["email"],
            role=serializer.validated_data["role_id"],
            token_hash=hash_code(code),
            expires_at=timezone.now() + INVITATION_LIFETIME,
            created_by=request.user,
        )

        data = StaffInvitationSerializer(invitation).data
        # Shown once. It cannot be read back later, only revoked and replaced.
        data["token"] = code

        return Response(data, status=201)


class StaffInvitationRevokeView(APIView):
    permission_classes = [CanManageStaff]

    def post(self, request, invitation_id):
        invitation = get_object_or_404(
            StaffInvitation.objects.select_related("role"),
            pk=invitation_id,
        )

        if invitation.status != StaffInvitation.Status.PENDING:
            raise InvitationRejected(
                "Only a pending code can be revoked."
            )

        invitation.status = StaffInvitation.Status.REVOKED
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["status", "revoked_at", "updated_at"])

        return Response(StaffInvitationSerializer(invitation).data)


class StaffInvitationVerifyView(APIView):
    """Public. Checks a code before the new staff member fills the form."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = StaffInvitationVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        invitation = find_usable_invitation(
            serializer.validated_data["token"]
        )

        if invitation is None:
            raise InvitationRejected()

        return Response({
            "email": invitation.email,
            "role_name": invitation.role.name,
            "expires_at": invitation.expires_at,
        })


class StaffInvitationAcceptView(APIView):
    """Public. Uses a code once to create the staff account."""

    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        serializer = StaffInvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            # Lock the row so one code cannot create two accounts at once.
            invitation = (
                StaffInvitation.objects
                .select_for_update()
                .select_related("role", "created_by")
                .filter(token_hash=hash_code(data["token"]))
                .first()
            )

            if (
                invitation is None
                or invitation.status != StaffInvitation.Status.PENDING
                or invitation.expires_at <= timezone.now()
            ):
                raise InvitationRejected()

            if User.objects.filter(email__iexact=invitation.email).exists():
                raise InvitationRejected(
                    "An account already exists for this invitation. Sign in instead."
                )

            group = invitation.role
            role_config = ROLE_CONFIG.get(group.name)

            if role_config is None:
                raise InvitationRejected(
                    "This role can no longer be assigned. Ask for a new code."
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
                photo=data.get("photo"),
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
                    "self_signup": True,
                },
            )

            invitation.status = StaffInvitation.Status.ACCEPTED
            invitation.accepted_user = user
            invitation.accepted_at = timezone.now()
            invitation.save(
                update_fields=["status", "accepted_user", "accepted_at", "updated_at"]
            )

        return Response(
            {
                "email": user.email,
                "message": "Your account is ready. You can sign in now.",
            },
            status=201,
        )
