from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.role_services import get_bofik_role

from .models import (
    User,
    CustomerProfile,
    StaffProfile,
    StaffAuditLog,
)


class StaffRoleOptionSerializer(serializers.ModelSerializer):
    department = serializers.SerializerMethodField()
    job_title = serializers.SerializerMethodField()
    display_order = serializers.SerializerMethodField()

    class Meta:
        model = Group
        fields = (
            "id",
            "name",
            "department",
            "job_title",
            "display_order",
        )

    @extend_schema_field(serializers.CharField())
    def get_department(self, obj) -> str:
        return ROLE_CONFIG[obj.name]["department"]

    @extend_schema_field(serializers.CharField())
    def get_job_title(self, obj) -> str:
        return ROLE_CONFIG[obj.name]["job_title"]

    @extend_schema_field(serializers.IntegerField())
    def get_display_order(self, obj) -> int:
        return ROLE_CONFIG[obj.name]["order"]


class CustomerRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        min_length=8,
    )

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "phone_number",
            "first_name",
            "last_name",
            "password",
        )
        read_only_fields = ("id",)

    @transaction.atomic
    def create(self, validated_data):
        password = validated_data.pop("password")

        if not validated_data.get("phone_number"):
            validated_data["phone_number"] = None

        user = User.objects.create_user(
            password=password,
            **validated_data,
        )

        CustomerProfile.objects.create(user=user)

        return user


class CustomerProfileSerializer(serializers.ModelSerializer):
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
            "photo",
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class StaffCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()

    password = serializers.CharField(
        write_only=True,
        min_length=10,
    )

    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)

    phone_number = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
    )

    employee_number = serializers.CharField(max_length=30)

    role_id = serializers.IntegerField()

    date_joined = serializers.DateField(
        required=False,
        default=timezone.localdate,
    )

    photo = serializers.ImageField(
        required=False,
        allow_null=True,
    )

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "This email address is already registered."
            )

        return value

    def validate_employee_number(self, value):
        if StaffProfile.objects.filter(
            employee_number=value
        ).exists():
            raise serializers.ValidationError(
                "This employee number already exists."
            )

        return value

    def validate_role_id(self, value):
        try:
            group = get_bofik_role(value)
        except DjangoValidationError:
            raise serializers.ValidationError(
                "Select a valid Bofik staff role."
            )

        request = self.context.get("request")

        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError(
                "An authenticated administrator is required."
            )

        if (
            group.name == "Owner / Director"
            and not request.user.is_superuser
        ):
            raise serializers.ValidationError(
                "Only a superuser can assign the Owner / Director role."
            )

        return group

    @transaction.atomic
    def create(self, validated_data):
        request = self.context["request"]

        group = validated_data.pop("role_id")
        password = validated_data.pop("password")
        employee_number = validated_data.pop("employee_number")
        date_joined = validated_data.pop("date_joined")
        photo = validated_data.pop("photo", None)

        if not validated_data.get("phone_number"):
            validated_data["phone_number"] = None

        role_config = ROLE_CONFIG[group.name]

        user = User.objects.create_user(
            password=password,
            **validated_data,
        )

        staff = StaffProfile.objects.create(
            user=user,
            employee_number=employee_number,
            department=role_config["department"],
            job_title=role_config["job_title"],
            date_joined=date_joined,
            created_by=request.user,
            photo=photo,
        )

        user.groups.add(group)

        StaffAuditLog.objects.create(
            staff=staff,
            performed_by=request.user,
            action=StaffAuditLog.Action.CREATED,
            details={
                "primary_role": group.name,
                "department": role_config["department"],
                "job_title": role_config["job_title"],
                "employee_number": employee_number,
            },
        )

        return staff


class StaffManagementSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        source="user.email",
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
    phone_number = serializers.CharField(
        source="user.phone_number",
        read_only=True,
    )

    roles = serializers.SerializerMethodField()
    primary_role = serializers.SerializerMethodField()

    class Meta:
        model = StaffProfile
        fields = (
            "id",
            "employee_number",
            "email",
            "first_name",
            "last_name",
            "phone_number",
            "department",
            "job_title",
            "status",
            "date_joined",
            "primary_role",
            "roles",
            "photo",
            "created_at",
        )
        read_only_fields = fields

    @extend_schema_field(
        serializers.ListField(
            child=serializers.CharField()
        )
    )
    def get_roles(self, obj) -> list[str]:
        return list(
            obj.user.groups.filter(
                name__in=ROLE_CONFIG.keys()
            ).values_list("name", flat=True)
        )

    @extend_schema_field(
        serializers.CharField(allow_null=True)
    )
    def get_primary_role(self, obj) -> str | None:
        roles = self.get_roles(obj)
        return roles[0] if roles else None


class StaffRoleAssignmentSerializer(serializers.Serializer):
    role_id = serializers.IntegerField()

    def validate_role_id(self, value):
        try:
            return get_bofik_role(value)
        except DjangoValidationError:
            raise serializers.ValidationError(
                "Select a valid Bofik staff role."
            )


class StaffAuditLogSerializer(serializers.ModelSerializer):
    performed_by_email = serializers.EmailField(
        source="performed_by.email",
        read_only=True,
    )

    class Meta:
        model = StaffAuditLog
        fields = (
            "id",
            "action",
            "details",
            "performed_by_email",
            "created_at",
        )