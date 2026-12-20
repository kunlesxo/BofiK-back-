from django.shortcuts import get_object_or_404
from django.utils import timezone

from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    inline_serializer,
)

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Notification
from .serializers import NotificationSerializer

DEFAULT_LIMIT = 50
MAX_LIMIT = 100


def _own(request):
    return Notification.objects.filter(recipient=request.user)


def _int_param(request, name, default, minimum, maximum):
    try:
        value = int(request.query_params.get(name, default))
    except (TypeError, ValueError):
        return default

    return max(minimum, min(value, maximum))


class NotificationListView(APIView):
    """The signed-in user's own notifications, newest first."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="notifications_list",
        parameters=[
            OpenApiParameter("unread", bool, required=False),
            OpenApiParameter("category", str, required=False),
            OpenApiParameter("limit", int, required=False),
            OpenApiParameter("offset", int, required=False),
        ],
        responses={
            200: inline_serializer(
                name="NotificationListResponse",
                fields={
                    "count": serializers.IntegerField(),
                    "unread_count": serializers.IntegerField(),
                    "results": NotificationSerializer(many=True),
                },
            )
        },
    )
    def get(self, request):
        queryset = _own(request)
        unread_count = queryset.filter(read_at__isnull=True).count()

        if request.query_params.get("unread", "").lower() in (
            "1",
            "true",
        ):
            queryset = queryset.filter(read_at__isnull=True)

        category = request.query_params.get("category", "").upper()

        if category in Notification.Category.values:
            queryset = queryset.filter(category=category)

        limit = _int_param(
            request, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT
        )
        offset = _int_param(request, "offset", 0, 0, 10_000_000)

        return Response(
            {
                "count": queryset.count(),
                "unread_count": unread_count,
                "results": NotificationSerializer(
                    queryset[offset:offset + limit], many=True
                ).data,
            }
        )


class UnreadCountView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="notifications_unread_count",
        responses={
            200: inline_serializer(
                name="NotificationUnreadCount",
                fields={"unread_count": serializers.IntegerField()},
            )
        },
    )
    def get(self, request):
        return Response(
            {
                "unread_count": _own(request)
                .filter(read_at__isnull=True)
                .count()
            }
        )


class MarkReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="notifications_mark_read",
        request=None,
        responses={200: NotificationSerializer},
    )
    def post(self, request, notification_id):
        # Looked up inside the user's own notifications, so someone
        # else's id behaves exactly like a missing one.
        notification = get_object_or_404(
            _own(request), pk=notification_id
        )

        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])

        return Response(NotificationSerializer(notification).data)


class MarkAllReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="notifications_mark_all_read",
        request=None,
        responses={
            200: inline_serializer(
                name="NotificationMarkAllRead",
                fields={"marked": serializers.IntegerField()},
            )
        },
    )
    def post(self, request):
        queryset = _own(request).filter(read_at__isnull=True)

        category = request.query_params.get("category", "").upper()

        if category in Notification.Category.values:
            queryset = queryset.filter(category=category)

        marked = queryset.update(read_at=timezone.now())

        return Response({"marked": marked})
