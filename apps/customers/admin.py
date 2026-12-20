
from django.contrib import admin

from apps.accounts.models import CustomerProfile
from .models import CustomerChannel, CustomerNote, CustomerRestriction


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "customer_email",
        "city",
        "state",
        "created_at",
    )
    search_fields = (
        "user__email",
        "user__phone_number",
        "user__first_name",
        "user__last_name",
    )
    list_filter = ("state", "city")

    @admin.display(description="Customer email")
    def customer_email(self, obj):
        return obj.user.email


@admin.register(CustomerChannel)
class CustomerChannelAdmin(admin.ModelAdmin):
    list_display = ("customer", "channel", "first_seen_at", "last_seen_at")
    list_filter = ("channel",)


@admin.register(CustomerNote)
class CustomerNoteAdmin(admin.ModelAdmin):
    list_display = ("customer", "created_by", "created_at")
    search_fields = ("customer__user__email", "note")
    readonly_fields = ("created_at",)


@admin.register(CustomerRestriction)
class CustomerRestrictionAdmin(admin.ModelAdmin):
    list_display = (
        "customer",
        "restriction_type",
        "status",
        "created_by",
        "created_at",
    )
    list_filter = ("restriction_type", "status")
    search_fields = ("customer__user__email", "reason")
    readonly_fields = (
        "created_at",
        "revoked_at",
        "created_by",
        "revoked_by",
    )
