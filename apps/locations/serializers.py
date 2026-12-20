from rest_framework import serializers
from apps.locations.access import (
    user_can_access_location,
    user_has_staff_permission,
)

from apps.locations.models import OrganizationalLocation


class LocationSerializer(serializers.ModelSerializer):
    parent_code = serializers.CharField(
        source="parent.code",
        read_only=True,
        allow_null=True,
    )
    parent_name = serializers.CharField(
        source="parent.name",
        read_only=True,
        allow_null=True,
    )
    manager_name = serializers.SerializerMethodField()
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    class Meta:
        model = OrganizationalLocation
        fields = (
            "id",
            "code",
            "name",
            "location_type",
            "parent",
            "parent_code",
            "parent_name",
            "manager",
            "manager_name",
            "address",
            "city",
            "state",
            "country",
            "status",
            "created_by_email",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_manager_name(self, obj):
        if not obj.manager:
            return None

        return obj.manager.user.get_full_name() or obj.manager.user.email


class LocationWriteSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=30, required=False)
    name = serializers.CharField(max_length=150, required=False)
    location_type = serializers.ChoiceField(
        choices=OrganizationalLocation.LocationType.choices,
        required=False,
    )
    address = serializers.CharField(required=False)
    city = serializers.CharField(max_length=100, required=False)
    state = serializers.CharField(max_length=100, required=False)
    country = serializers.CharField(
        max_length=100,
        required=False,
        default="Nigeria",
    )
    parent_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )
    manager_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        if not self.partial:
            required_fields = (
                "code",
                "name",
                "location_type",
                "address",
                "city",
                "state",
            )

            missing = [
                field
                for field in required_fields
                if field not in attrs
            ]

            if missing:
                raise serializers.ValidationError({
                    field: "This field is required."
                    for field in missing
                })

        return attrs
