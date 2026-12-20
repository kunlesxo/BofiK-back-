
from django.contrib.auth.models import Group
from django.db import transaction
from django.shortcuts import get_object_or_404

from drf_spectacular.utils import extend_schema, inline_serializer

from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.role_services import assign_primary_role

from .models import (
    CustomerProfile,
    StaffProfile,
    StaffAuditLog,
)
from .serializers import (
    CustomerRegistrationSerializer,
    CustomerProfileSerializer,
    StaffCreateSerializer,
    StaffRoleOptionSerializer,
    StaffManagementSerializer,
    StaffRoleAssignmentSerializer,
    StaffAuditLogSerializer,
)
from .permissions import CanManageStaff
from .director_protection import (
    director_protection_response,
    has_director_role,
)
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors


def _staff_label(profile):
    return (
        profile.user.get_full_name().strip()
        or profile.user.email
    )


# ============================================================
# CUSTOMER ACCOUNT REGISTRATION
# ============================================================

class CustomerRegistrationView(generics.CreateAPIView):
    serializer_class = CustomerRegistrationSerializer
    permission_classes = [AllowAny]


# ============================================================
# CUSTOMER PROFILE
# ============================================================

class CustomerProfileView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        responses={200: CustomerProfileSerializer},
    )
    def get(self, request):
        profile = get_object_or_404(
            CustomerProfile,
            user=request.user,
        )

        serializer = CustomerProfileSerializer(profile)

        return Response(serializer.data)

    @extend_schema(
        request=CustomerProfileSerializer,
        responses={200: CustomerProfileSerializer},
    )
    def patch(self, request):
        profile = get_object_or_404(
            CustomerProfile,
            user=request.user,
        )

        serializer = CustomerProfileSerializer(
            profile,
            data=request.data,
            partial=True,
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(serializer.data)


# ============================================================
# STAFF ROLE CATALOGUE
# ============================================================

class StaffRoleListView(APIView):
    permission_classes = [CanManageStaff]

    @extend_schema(
        operation_id="accounts_staff_role_list",
        responses={200: StaffRoleOptionSerializer(many=True)},
    )
    def get(self, request):
        queryset = Group.objects.filter(
            name__in=ROLE_CONFIG.keys()
        ).order_by("name")

        serializer = StaffRoleOptionSerializer(
            queryset,
            many=True,
        )

        return Response(serializer.data)


# ============================================================
# STAFF LIST AND CREATION
# ============================================================

class StaffListCreateView(APIView):
    permission_classes = [CanManageStaff]

    @extend_schema(
        operation_id="accounts_staff_list",
        responses={200: StaffManagementSerializer(many=True)},
    )
    def get(self, request):
        queryset = (
            StaffProfile.objects
            .select_related("user")
            .prefetch_related("user__groups")
        )

        serializer = StaffManagementSerializer(
            queryset,
            many=True,
        )

        return Response(serializer.data)

    @extend_schema(
        operation_id="accounts_staff_create",
        request=StaffCreateSerializer,
        responses={201: StaffManagementSerializer},
    )
    def post(self, request):
        serializer = StaffCreateSerializer(
            data=request.data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)
        profile = serializer.save()

        notify_directors(
            event_type="staff.created",
            category=Notification.Category.STAFF,
            severity=(
                Notification.Severity.CRITICAL
                if has_director_role(profile.user)
                else Notification.Severity.INFO
            ),
            title="Staff account created",
            message=(
                f"{actor_label(request.user)} created a staff account "
                f"for {_staff_label(profile)} as {profile.job_title}."
            ),
            actor=request.user,
            object_type="staff",
            object_id=profile.pk,
            metadata={
                "employee_number": profile.employee_number,
                "job_title": profile.job_title,
            },
        )

        return Response(
            StaffManagementSerializer(profile).data,
            status=status.HTTP_201_CREATED,
        )


# ============================================================
# STAFF DETAIL AND UPDATE
# ============================================================

class StaffDetailView(APIView):
    permission_classes = [CanManageStaff]

    def get_object(self, staff_id):
        return get_object_or_404(
            StaffProfile.objects.select_related("user"),
            pk=staff_id,
        )

    @extend_schema(
        operation_id="accounts_staff_detail",
        responses={200: StaffManagementSerializer},
    )
    def get(self, request, staff_id):
        profile = self.get_object(staff_id)

        return Response(
            StaffManagementSerializer(profile).data
        )

    @extend_schema(
        operation_id="accounts_staff_update",
        request=StaffManagementSerializer,
        responses={200: StaffManagementSerializer},
    )
    def patch(self, request, staff_id):
        profile = self.get_object(staff_id)

        blocked = director_protection_response(request.user, profile)

        if blocked:
            return blocked

        allowed_fields = {
            "department",
            "job_title",
            "date_joined",
        }

        invalid_fields = set(request.data.keys()) - allowed_fields

        if invalid_fields:
            return Response(
                {
                    "detail": (
                        "Only department, job_title and "
                        "date_joined can be updated here."
                    ),
                    "invalid_fields": sorted(invalid_fields),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        for field in allowed_fields:
            if field in request.data:
                setattr(profile, field, request.data[field])

        profile.save()

        StaffAuditLog.objects.create(
            staff=profile,
            performed_by=request.user,
            action=StaffAuditLog.Action.UPDATED,
            details={
                "updated_fields": list(request.data.keys())
            },
        )

        return Response(
            StaffManagementSerializer(profile).data
        )


# ============================================================
# STAFF PRIMARY ROLE ASSIGNMENT
# ============================================================

class StaffRoleAssignmentView(APIView):
    permission_classes = [CanManageStaff]

    @extend_schema(
        operation_id="accounts_staff_assign_primary_role",
        request=StaffRoleAssignmentSerializer,
        responses={
            200: inline_serializer(
                name="StaffPrimaryRoleAssignmentResponse",
                fields={
                    "staff_id": serializers.UUIDField(),
                    "primary_role": serializers.CharField(),
                    "message": serializers.CharField(),
                },
            )
        },
    )
    @transaction.atomic
    def put(self, request, staff_id):
        profile = get_object_or_404(
            StaffProfile.objects.select_related("user"),
            pk=staff_id,
        )

        # Prevent an administrator from changing their own role.
        if profile.user_id == request.user.id:
            return Response(
                {
                    "detail": (
                        "You cannot change your own primary role."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        blocked = director_protection_response(request.user, profile)

        if blocked:
            return blocked

        serializer = StaffRoleAssignmentSerializer(
            data=request.data,
        )

        serializer.is_valid(raise_exception=True)

        group = serializer.validated_data["role_id"]

        # Owner / Director assignment is restricted to superusers.
        if (
            group.name == "Owner / Director"
            and not request.user.is_superuser
        ):
            return Response(
                {
                    "detail": (
                        "Only a superuser can assign "
                        "Owner / Director."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        assign_primary_role(
            staff=profile,
            group=group,
            performed_by=request.user,
        )

        notify_directors(
            event_type="staff.role_changed",
            category=Notification.Category.STAFF,
            severity=Notification.Severity.IMPORTANT,
            title="Staff role changed",
            message=(
                f"{actor_label(request.user)} changed the role of "
                f"{_staff_label(profile)} to {group.name}."
            ),
            actor=request.user,
            object_type="staff",
            object_id=profile.pk,
            metadata={
                "employee_number": profile.employee_number,
                "new_role": group.name,
            },
        )

        return Response(
            {
                "staff_id": str(profile.id),
                "primary_role": group.name,
                "message": (
                    "Primary staff role updated successfully."
                ),
            },
            status=status.HTTP_200_OK,
        )


# ============================================================
# STAFF STATUS MANAGEMENT
# ============================================================

class StaffStatusView(APIView):
    permission_classes = [CanManageStaff]

    @extend_schema(
        operation_id="accounts_staff_update_status",
        request=inline_serializer(
            name="StaffStatusRequest",
            fields={
                "action": serializers.ChoiceField(
                    choices=[
                        "SUSPEND",
                        "REACTIVATE",
                        "TERMINATE",
                    ]
                )
            },
        ),
        responses={200: StaffManagementSerializer},
    )
    @transaction.atomic
    def post(self, request, staff_id):
        profile = get_object_or_404(
            StaffProfile.objects.select_related("user"),
            pk=staff_id,
        )

        action = request.data.get("action")

        blocked = director_protection_response(
            request.user,
            profile,
            removing=action in ("SUSPEND", "TERMINATE"),
        )

        if blocked:
            return blocked

        if action == "SUSPEND":
            if profile.status != StaffProfile.Status.ACTIVE:
                return Response(
                    {
                        "detail": "Staff member is not active."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile.status = StaffProfile.Status.SUSPENDED
            audit_action = StaffAuditLog.Action.SUSPENDED

        elif action == "REACTIVATE":
            if profile.status != StaffProfile.Status.SUSPENDED:
                return Response(
                    {
                        "detail": (
                            "Only suspended staff can be reactivated."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile.status = StaffProfile.Status.ACTIVE
            audit_action = StaffAuditLog.Action.REACTIVATED

        elif action == "TERMINATE":
            if profile.status == StaffProfile.Status.TERMINATED:
                return Response(
                    {
                        "detail": (
                            "Staff member is already terminated."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            profile.status = StaffProfile.Status.TERMINATED
            audit_action = StaffAuditLog.Action.TERMINATED

        else:
            return Response(
                {"detail": "Invalid action."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        profile.save(
            update_fields=["status", "updated_at"]
        )

        # Keep the existing account-access behaviour:
        # suspended and terminated staff cannot log in.
        profile.user.is_active = (
            profile.status == StaffProfile.Status.ACTIVE
        )

        profile.user.save(
            update_fields=["is_active"]
        )

        StaffAuditLog.objects.create(
            staff=profile,
            performed_by=request.user,
            action=audit_action,
            details={
                "new_status": profile.status,
            },
        )

        verb = {
            "SUSPEND": "suspended",
            "REACTIVATE": "reactivated",
            "TERMINATE": "terminated",
        }[action]

        notify_directors(
            event_type=f"staff.{verb}",
            category=Notification.Category.STAFF,
            severity=(
                Notification.Severity.CRITICAL
                if has_director_role(profile.user)
                else Notification.Severity.IMPORTANT
            ),
            title=f"Staff {verb}",
            message=(
                f"{actor_label(request.user)} {verb} "
                f"{_staff_label(profile)} ({profile.job_title})."
            ),
            actor=request.user,
            object_type="staff",
            object_id=profile.pk,
            metadata={
                "employee_number": profile.employee_number,
                "new_status": profile.status,
            },
        )

        return Response(
            StaffManagementSerializer(profile).data,
            status=status.HTTP_200_OK,
        )


# ============================================================
# STAFF AUDIT HISTORY
# ============================================================

class StaffAuditHistoryView(generics.ListAPIView):
    serializer_class = StaffAuditLogSerializer
    permission_classes = [CanManageStaff]

    @extend_schema(
        operation_id="accounts_staff_audit_history",
        responses={200: StaffAuditLogSerializer(many=True)},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return (
            StaffAuditLog.objects
            .filter(staff_id=self.kwargs["staff_id"])
            .select_related("performed_by", "staff")
        )
