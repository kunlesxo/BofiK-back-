from rest_framework import serializers

from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    is_read = serializers.BooleanField(read_only=True)

    class Meta:
        model = Notification
        fields = [
            "id",
            "event_type",
            "category",
            "severity",
            "title",
            "message",
            "actor_name",
            "object_type",
            "object_id",
            "metadata",
            "created_at",
            "read_at",
            "is_read",
        ]
        read_only_fields = fields
