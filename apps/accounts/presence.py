"""Who is signed in right now, and each staff member's own photo.

Presence lives in the cache, so it needs no migration. With the default local
memory cache it is per process: use a shared cache before running several workers.
"""
from django.core.cache import cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import ONLINE_SECONDS, seen_key
from .models import StaffProfile


def describe(profile):
    user = profile.user
    return {
        "id": str(user.pk),
        "name": f"{user.first_name} {user.last_name}".strip() or user.email,
        "role": next((group.name for group in user.groups.all()), ""),
        "photo": profile.photo.url if profile.photo else None,
    }


def profiles():
    return StaffProfile.objects.select_related("user").prefetch_related("user__groups")


class StaffOnlineView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not StaffProfile.objects.filter(user=request.user).exists():
            return Response({"detail": "Staff only."}, status=403)
        everyone = list(profiles().filter(user__is_active=True))
        seen = cache.get_many([seen_key(p.user_id) for p in everyone])
        return Response([describe(p) for p in everyone if seen_key(p.user_id) in seen])


class PhotoSerializer(serializers.Serializer):
    photo = serializers.ImageField()

    def validate_photo(self, photo):
        if photo.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("The photo must be under 5 MB.")
        if photo.image.format not in ("PNG", "JPEG", "WEBP"):
            raise serializers.ValidationError("Use a PNG, JPG or WebP photo.")
        return photo


class MyPhotoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = profiles().filter(user=request.user).first()
        return Response({"photo": profile.photo.url if profile and profile.photo else None})

    def post(self, request):
        profile = profiles().filter(user=request.user).first()
        if not profile:
            return Response({"detail": "Staff only."}, status=403)
        data = PhotoSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile.photo = data.validated_data["photo"]
        profile.save(update_fields=["photo"])
        return Response({"photo": profile.photo.url})
