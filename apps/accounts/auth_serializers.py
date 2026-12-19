
from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.staff_access import (
    bofik_role_names,
    get_staff_profile,
    portal_for_role,
    staff_access_problem,
)


class BofikTokenObtainPairSerializer(TokenObtainPairSerializer):
    portal = serializers.ChoiceField(
        choices=["executive", "staff"],
        required=False,
        write_only=True,
    )

    def validate(self, attrs):
        requested_portal = attrs.get("portal")

        # Authenticate the user and generate JWT tokens.
        # Django refuses inactive users at this step.
        data = super().validate(attrs)

        user = self.user

        # Accounts without a staff profile (customers, merchants)
        # have no staff portal.
        if get_staff_profile(user) is None:
            if requested_portal:
                raise serializers.ValidationError({
                    "detail": (
                        "This account is not authorised "
                        "to access a staff portal."
                    )
                })

            return data

        # Staff are checked on every login, whether or not the client
        # names a portal. A status change made outside the API, such as
        # in the Django admin, is still enforced here.
        problem = staff_access_problem(user)

        if problem:
            raise serializers.ValidationError({"detail": problem})

        role = bofik_role_names(user)[0]

        # The role decides the portal. The client may name it, but it
        # cannot choose a different one.
        authorised_portal = portal_for_role(role)

        if requested_portal and requested_portal != authorised_portal:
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


class BofikTokenRefreshSerializer(TokenRefreshSerializer):
    """
    Issue a new access token only while the account may still use Bofik.

    A suspended or terminated staff member, or a deactivated account, loses
    the refresh token as well as the access token.
    """

    def validate(self, attrs):
        # Raises TokenError if the token is expired, invalid or blacklisted.
        token = RefreshToken(attrs["refresh"])

        user = (
            get_user_model()
            .objects
            .filter(pk=token[api_settings.USER_ID_CLAIM])
            .first()
        )

        if user is None or not user.is_active or staff_access_problem(user):
            token.blacklist()

            # Generic message: do not reveal why the session ended.
            raise InvalidToken("Token is invalid or expired")

        return super().validate(attrs)
