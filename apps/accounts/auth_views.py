
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.accounts.auth_serializers import BofikTokenObtainPairSerializer
from apps.accounts.models import StaffProfile
from apps.accounts.role_catalog import ROLE_CONFIG

class BofikTokenObtainPairView(TokenObtainPairView):
    serializer_class = BofikTokenObtainPairSerializer

def _workplace_for(staff_profile):
    """Where this person works: their active primary location, or None."""
    from apps.locations.models import StaffLocationAssignment

    assignment = (
        StaffLocationAssignment.objects.select_related("location")
        .filter(
            staff=staff_profile,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE,
        )
        .first()
    )
    if assignment is None:
        return None
    location = assignment.location
    return {
        "id": str(location.pk),
        "code": location.code,
        "name": location.name,
        "location_type": location.location_type,
    }


class StaffMeView(APIView):
    """
    Return the authenticated Bofik staff member's own profile.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            staff_profile = (
                StaffProfile.objects
                .select_related("user")
                .get(user=request.user)
            )
        except StaffProfile.DoesNotExist:
            return Response(
                {"detail": "This account does not have a Bofik staff profile."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if staff_profile.status != StaffProfile.Status.ACTIVE:
            return Response(
                {"detail": "This staff account is not active."},
                status=status.HTTP_403_FORBIDDEN,
            )

        roles = list(
            request.user.groups
            .filter(name__in=ROLE_CONFIG.keys())
            .values_list("name", flat=True)
        )

        if len(roles) != 1:
            return Response(
                {"detail": "Your account must have exactly one assigned Bofik staff role."},
                status=status.HTTP_403_FORBIDDEN,
            )

        role = roles[0]
        portal = "executive" if role == "Owner / Director" else "staff"

        full_name = " ".join(
            part for part in [
                request.user.first_name,
                request.user.last_name,
            ]
            if part
        ).strip()

        return Response({
            "id": str(staff_profile.id),
            "user_id": str(request.user.id),
            "email": request.user.email,
            "full_name": full_name or request.user.email,
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "phone_number": request.user.phone_number,
            "employee_number": staff_profile.employee_number,
            "department": staff_profile.department,
            "job_title": staff_profile.job_title,
            "status": staff_profile.status,
            "date_joined": staff_profile.date_joined,
            "primary_role": role,
            "roles": roles,
            "portal": portal,
            "workplace": _workplace_for(staff_profile),
        })

class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"detail": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token = RefreshToken(refresh_token)

            if str(token["user_id"]) != str(request.user.pk):
                return Response(
                    {"detail": "You cannot revoke another user's token."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            token.blacklist()

            return Response(
                {"detail": "Successfully logged out."},
                status=status.HTTP_205_RESET_CONTENT,
            )

        except (TokenError, InvalidToken):
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=status.HTTP_400_BAD_REQUEST,
            )