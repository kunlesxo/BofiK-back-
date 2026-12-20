
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.accounts.models import StaffProfile
from apps.accounts.role_catalog import ROLE_CONFIG

class BofikTokenObtainPairSerializer(TokenObtainPairSerializer):
    portal = serializers.ChoiceField(
        choices=["executive", "staff"],
        required=False,
        write_only=True,
    )

    def validate(self, attrs):
        requested_portal = attrs.get("portal")

        # Authenticate the user and generate JWT tokens.
        data = super().validate(attrs)

        # Keep compatibility with existing clients that do not
        # specify a staff portal.
        if not requested_portal:
            return data

        user = self.user

        # Only registered staff members can access staff portals.
        staff_profile = StaffProfile.objects.filter(
            user=user
        ).first()

        if not staff_profile:
            raise serializers.ValidationError({
                "detail": (
                    "This account is not authorised "
                    "to access a staff portal."
                )
            })

        # Suspended or terminated staff cannot log in.
        if staff_profile.status != StaffProfile.Status.ACTIVE:
            raise serializers.ValidationError({
                "detail": "This staff account is not active."
            })

        # Retrieve the user's assigned Bofik roles.
        roles = list(
            user.groups.filter(
                name__in=ROLE_CONFIG.keys()
            ).values_list("name", flat=True)
        )

        # Each staff account must have exactly one primary role.
        if len(roles) != 1:
            raise serializers.ValidationError({
                "detail": (
                    "Your account must have exactly one "
                    "assigned Bofik staff role."
                )
            })

        role = roles[0]

        # Determine the portal authorised for the assigned role.
        authorised_portal = (
            "executive"
            if role == "Owner / Director"
            else "staff"
        )

        # Reject attempts to use the wrong login channel.
        if requested_portal != authorised_portal:
            raise serializers.ValidationError({
                "detail": (
                    "You are not authorised to access "
                    "this login portal."
                )
            })

        # Include staff identity and portal information.
        data["user"] = {
            "email": user.email,
            "role": role,
            "portal": authorised_portal,
        }

        return data