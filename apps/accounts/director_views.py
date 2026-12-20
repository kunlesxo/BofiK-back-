from django.shortcuts import get_object_or_404

from drf_spectacular.utils import extend_schema, inline_serializer

from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .director_auth.models import DirectorInvitation
from .director_invitations import (
    InvitationError,
    accept_director_invitation,
    expire_stale_invitations,
    issue_director_invitation,
    revoke_director_invitation,
    verify_director_invitation,
)
from .director_protection import has_director_role


class CanManageDirectorInvitations(BasePermission):
    """A superuser or an active Director."""

    message = "Only a Director or a superuser can manage invitations."

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superuser:
            return True

        profile = getattr(user, "staff_profile", None)

        if profile is None or profile.status != "ACTIVE":
            return False

        return has_director_role(user)


def _error_response(exc):
    body = {"detail": exc.message}

    if exc.field_errors:
        body.update(exc.field_errors)

    return Response(body, status=exc.status_code)


class InvitationSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(
        source="created_by.email", read_only=True
    )

    class Meta:
        model = DirectorInvitation
        fields = [
            "id",
            "email",
            "status",
            "expires_at",
            "created_by_email",
            "accepted_at",
            "revoked_at",
            "created_at",
        ]
        read_only_fields = fields


class DirectorInvitationListCreateView(APIView):
    permission_classes = [CanManageDirectorInvitations]

    @extend_schema(
        operation_id="accounts_director_invitation_list",
        responses={200: InvitationSerializer(many=True)},
    )
    def get(self, request):
        expire_stale_invitations()

        invitations = DirectorInvitation.objects.select_related(
            "created_by"
        )[:50]

        return Response(InvitationSerializer(invitations, many=True).data)

    @extend_schema(
        operation_id="accounts_director_invitation_create",
        request=inline_serializer(
            name="DirectorInvitationRequest",
            fields={"email": serializers.EmailField()},
        ),
        responses={201: InvitationSerializer},
    )
    def post(self, request):
        try:
            invitation = issue_director_invitation(
                email=request.data.get("email"),
                issued_by=request.user,
            )
        except InvitationError as exc:
            return _error_response(exc)

        return Response(
            InvitationSerializer(invitation).data,
            status=status.HTTP_201_CREATED,
        )


class DirectorInvitationRevokeView(APIView):
    permission_classes = [CanManageDirectorInvitations]

    @extend_schema(
        operation_id="accounts_director_invitation_revoke",
        request=None,
        responses={200: InvitationSerializer},
    )
    def post(self, request, invitation_id):
        invitation = get_object_or_404(
            DirectorInvitation, pk=invitation_id
        )

        try:
            invitation = revoke_director_invitation(
                invitation=invitation,
                revoked_by=request.user,
            )
        except InvitationError as exc:
            return _error_response(exc)

        return Response(InvitationSerializer(invitation).data)


class _PublicInvitationView(APIView):
    """No authentication: a stale or missing JWT must never block the
    invitee, and every call is rate limited."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "director_invitation"


class DirectorInvitationVerifyView(_PublicInvitationView):
    @extend_schema(
        operation_id="accounts_director_invitation_verify",
        request=inline_serializer(
            name="DirectorInvitationVerifyRequest",
            fields={"token": serializers.CharField()},
        ),
        responses={
            200: inline_serializer(
                name="DirectorInvitationVerifyResponse",
                fields={
                    "email": serializers.EmailField(),
                    "expires_at": serializers.DateTimeField(),
                },
            )
        },
    )
    def post(self, request):
        try:
            invitation = verify_director_invitation(
                request.data.get("token")
            )
        except InvitationError as exc:
            return _error_response(exc)

        return Response(
            {
                "email": invitation.email,
                "expires_at": invitation.expires_at,
            }
        )


class DirectorInvitationAcceptView(_PublicInvitationView):
    @extend_schema(
        operation_id="accounts_director_invitation_accept",
        request=inline_serializer(
            name="DirectorInvitationAcceptRequest",
            fields={
                "token": serializers.CharField(),
                "password": serializers.CharField(),
                "first_name": serializers.CharField(),
                "last_name": serializers.CharField(),
                "phone_number": serializers.CharField(required=False),
                "employee_number": serializers.CharField(required=False),
            },
        ),
        responses={
            201: inline_serializer(
                name="DirectorInvitationAcceptResponse",
                fields={
                    "email": serializers.EmailField(),
                    "message": serializers.CharField(),
                },
            )
        },
    )
    def post(self, request):
        data = request.data

        try:
            user = accept_director_invitation(
                token=data.get("token"),
                password=data.get("password"),
                first_name=data.get("first_name"),
                last_name=data.get("last_name"),
                phone_number=data.get("phone_number"),
                employee_number=data.get("employee_number"),
            )
        except InvitationError as exc:
            return _error_response(exc)

        return Response(
            {
                "email": user.email,
                "message": (
                    "Your Director account is ready. "
                    "You can now sign in."
                ),
            },
            status=status.HTTP_201_CREATED,
        )
