from django.core.exceptions import (
    ObjectDoesNotExist,
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import StaffProfile
from apps.locations.access import (
    get_accessible_locations,
    get_active_staff,
    user_has_staff_permission,
)
from apps.locations.assignment_services import PERM_MANAGE
from apps.locations.models import OrganizationalLocation
from apps.locations.assignment_serializers import (
    AssignmentRequestSerializer,
    AssignmentSerializer,
    DecisionSerializer,
    RejectionSerializer,
    RevocationSerializer,
)
from apps.locations.assignment_services import (
    approve_assignment,
    reject_assignment,
    request_assignment,
    revoke_assignment,
)
from apps.locations.models import StaffLocationAssignment as SLA
from apps.locations.views import ActiveStaffPermission


def _error_response(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, ObjectDoesNotExist):
        return Response(
            {"detail": "Assignment not found."}, status=status.HTTP_404_NOT_FOUND
        )
    raise exc


class AssignmentListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        qs = SLA.objects.select_related(
            "staff__user", "location", "assigned_by",
            "approved_by", "rejected_by", "revoked_by",
        )

        user = request.user
        if not (
            user.is_superuser
            or user.has_perm("locations.view_all_locations")
            # Whoever assigns staff anywhere must be able to see the result.
            or user_has_staff_permission(user, PERM_MANAGE)
        ):
            staff = get_active_staff(user)
            qs = qs.filter(
                Q(staff=staff)
                | Q(location__in=get_accessible_locations(user))
            )

        params = request.query_params
        if params.get("staff"):
            qs = qs.filter(staff_id=params["staff"])
        if params.get("location"):
            qs = qs.filter(location_id=params["location"])
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("assignment_type"):
            qs = qs.filter(assignment_type=params["assignment_type"])

        return Response(AssignmentSerializer(qs, many=True).data)

    def post(self, request):
        ser = AssignmentRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            assignment = request_assignment(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError) as exc:
            return _error_response(exc)
        return Response(
            AssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


class AssignmentApproveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = DecisionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            assignment = approve_assignment(
                user=request.user, assignment_id=pk, notes=ser.validated_data["notes"]
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error_response(exc)
        return Response(AssignmentSerializer(assignment).data)


class AssignmentRejectView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = RejectionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            assignment = reject_assignment(
                user=request.user, assignment_id=pk, reason=ser.validated_data["reason"]
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error_response(exc)
        return Response(AssignmentSerializer(assignment).data)


class AssignmentRevokeView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = RevocationSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            assignment = revoke_assignment(
                user=request.user, assignment_id=pk, reason=ser.validated_data["reason"]
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error_response(exc)
        return Response(AssignmentSerializer(assignment).data)


class AssignmentOptionsView(APIView):
    """Staff and locations for the assignment screen: needs manage permission
    but not company-wide location access."""

    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not user_has_staff_permission(request.user, PERM_MANAGE):
            return Response(
                {"detail": "You do not have permission to manage staff assignments."},
                status=status.HTTP_403_FORBIDDEN,
            )

        staff = (
            StaffProfile.objects.select_related("user")
            .filter(status=StaffProfile.Status.ACTIVE)
            .order_by("employee_number")
        )
        locations = OrganizationalLocation.objects.filter(
            status=OrganizationalLocation.Status.ACTIVE
        ).order_by("code")

        return Response({
            "staff": [
                {
                    "id": str(p.pk),
                    "user_id": str(p.user_id),
                    "employee_number": p.employee_number,
                    "name": f"{p.user.first_name} {p.user.last_name}".strip(),
                    "email": p.user.email,
                    "department": p.department,
                    "job_title": p.job_title,
                }
                for p in staff
            ],
            "locations": [
                {
                    "id": str(loc.pk),
                    "code": loc.code,
                    "name": loc.name,
                    "location_type": loc.location_type,
                }
                for loc in locations
            ],
        })
