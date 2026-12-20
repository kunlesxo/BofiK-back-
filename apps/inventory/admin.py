
from django.contrib import admin

from .models import (
    InventoryBalance,
    InventoryLedgerEntry,
    InventoryTransaction,
    InventoryTransactionLine,
)


@admin.register(InventoryBalance)
class InventoryBalanceAdmin(admin.ModelAdmin):
    list_display = (
        "location",
        "product",
        "quantity_on_hand",
        "reserved_quantity",
        "average_unit_cost",
        "updated_at",
    )
    list_filter = ("location",)
    search_fields = (
        "product__sku",
        "product__name",
        "location__code",
        "location__name",
    )
    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class InventoryTransactionLineInline(admin.TabularInline):
    model = InventoryTransactionLine
    extra = 0


@admin.register(InventoryTransaction)
class InventoryTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "transaction_type",
        "status",
        "source_location",
        "destination_location",
        "created_by",
        "created_at",
    )
    list_filter = ("transaction_type", "status")
    search_fields = ("reference", "external_reference")
    readonly_fields = (
        "id",
        "reference",
        "approved_at",
        "posted_at",
        "created_at",
        "updated_at",
    )
    inlines = [InventoryTransactionLineInline]


@admin.register(InventoryLedgerEntry)
class InventoryLedgerEntryAdmin(admin.ModelAdmin):
    list_display = (
        "transaction",
        "product",
        "location",
        "entry_type",
        "quantity_change",
        "balance_before",
        "balance_after",
        "performed_by",
        "created_at",
    )
    list_filter = ("entry_type", "location")
    search_fields = (
        "transaction__reference",
        "product__sku",
        "product__name",
    )
    readonly_fields = (
        "id",
        "transaction",
        "transaction_line",
        "location",
        "product",
        "entry_type",
        "quantity_change",
        "balance_before",
        "balance_after",
        "unit_cost",
        "performed_by",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
