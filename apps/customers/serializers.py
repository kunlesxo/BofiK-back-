
from rest_framework import serializers

from apps.accounts.models import CustomerProfile

from .models import (
    CustomerChannel,
    CustomerNote,
    CustomerRestriction,
)


class CustomerChannelSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomerChannel
        fields = (
            "id",
            "channel",
            "first_seen_at",
            "last_seen_at",
        )
        read_only_fields = fields


class CustomerNoteSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    class Meta:
        model = CustomerNote
        fields = (
            "id",
            "note",
            "created_by_email",
            "created_at",
        )
        read_only_fields = (
            "id",
            "created_by_email",
            "created_at",
        )


class CustomerRestrictionSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    revoked_by_email = serializers.EmailField(
        source="revoked_by.email",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = CustomerRestriction
        fields = (
            "id",
            "restriction_type",
            "reason",
            "status",
            "created_by_email",
            "revoked_by_email",
            "created_at",
            "revoked_at",
        )
        read_only_fields = (
            "id",
            "status",
            "created_by_email",
            "revoked_by_email",
            "created_at",
            "revoked_at",
        )


class CustomerManagementSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        source="user.email",
        read_only=True,
    )

    phone_number = serializers.CharField(
        source="user.phone_number",
        read_only=True,
    )

    first_name = serializers.CharField(
        source="user.first_name",
        read_only=True,
    )

    last_name = serializers.CharField(
        source="user.last_name",
        read_only=True,
    )

    channels = CustomerChannelSerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = CustomerProfile
        fields = (
            "id",
            "email",
            "phone_number",
            "first_name",
            "last_name",
            "address",
            "city",
            "state",
            "country",
            "channels",
            "created_at",
            "updated_at",
        )

        read_only_fields = (
            "id",
            "email",
            "phone_number",
            "first_name",
            "last_name",
            "channels",
            "created_at",
            "updated_at",
        )
