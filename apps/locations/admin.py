from django.contrib import admin

from .models import (
    OrganizationalLocation,
    StaffLocationAssignment,
    LocationAuditLog,
)


@admin.register(OrganizationalLocation)
class OrganizationalLocationAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "location_type",
        "city",
        "status",
    )
    list_filter = ("location_type", "status", "state")
    search_fields = ("code", "name", "city", "state")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(StaffLocationAssignment)
class StaffLocationAssignmentAdmin(admin.ModelAdmin):
    list_display = (
        "staff",
        "location",
        "assignment_type",
        "status",
        "start_date",
        "end_date",
    )
    list_filter = ("assignment_type", "status")
    search_fields = (
        "staff__employee_number",
        "staff__user__email",
        "location__code",
    )
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(LocationAuditLog)
class LocationAuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "action",
        "staff",
        "location",
        "performed_by",
        "created_at",
    )
    list_filter = ("action", "created_at")
    search_fields = (
        "staff__employee_number",
        "reference",
    )
    readonly_fields = (
        "id",
        "location",
        "staff",
        "performed_by",
        "action",
        "reference",
        "details",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False