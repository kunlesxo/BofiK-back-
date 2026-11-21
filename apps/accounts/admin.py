
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User

    ordering = ("email",)

    list_display = (
        "email",
        "phone_number",
        "email_verified",
        "phone_verified",
        "is_active",
        "is_staff",
    )

    search_fields = (
        "email",
        "phone_number",
    )

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            "Personal Information",
            {"fields": ("first_name", "last_name", "phone_number")},
        ),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        (
            "Bofik Account Information",
            {"fields": ("email_verified", "phone_verified")},
        ),
        ("Important Dates", {"fields": ("last_login", "date_joined")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "password1",
                    "password2",
                    "is_staff",
                    "is_superuser",
                ),
            },
        ),
    )



from .models import StaffProfile, StaffAuditLog


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = (
        "employee_number",
        "user",
        "department",
        "job_title",
        "status",
        "date_joined",
    )

    search_fields = (
        "employee_number",
        "user__email",
        "user__first_name",
        "user__last_name",
    )

    list_filter = ("department", "status")


@admin.register(StaffAuditLog)
class StaffAuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "staff",
        "action",
        "performed_by",
        "created_at",
    )

    list_filter = ("action", "created_at")
    readonly_fields = (
        "staff",
        "performed_by",
        "action",
        "details",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
