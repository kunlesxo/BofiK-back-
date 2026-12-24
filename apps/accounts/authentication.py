from django.core.cache import cache
from rest_framework_simplejwt.authentication import JWTAuthentication

ONLINE_SECONDS = 90


def seen_key(user_id):
    return f"staff-seen:{user_id}"


class PresenceJWTAuthentication(JWTAuthentication):
    """JWT sign-in that also notes the user was just active."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            cache.set(seen_key(result[0].pk), True, ONLINE_SECONDS)
        return result
