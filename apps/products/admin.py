
from django.contrib import admin

from .models import Product, ProductCategory, UnitOfMeasure


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "parent", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")
    ordering = ("name",)


@admin.register(UnitOfMeasure)
class UnitOfMeasureAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "symbol", "decimal_places", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "sku",
        "name",
        "category",
        "base_unit",
        "status",
        "created_at",
    )
    list_filter = ("status", "category")
    search_fields = ("sku", "barcode", "name")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("name",)
