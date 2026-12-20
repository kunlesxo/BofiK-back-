from rest_framework import serializers
from apps.inventory.models import InventoryBalance


class InventoryBalanceSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(
        source="product.name",
        read_only=True,
    )
    product_sku = serializers.CharField(
        source="product.sku",
        read_only=True,
    )
    location_name = serializers.CharField(
        source="location.name",
        read_only=True,
    )
    location_code = serializers.CharField(
        source="location.code",
        read_only=True,
    )
    location_type = serializers.CharField(
        source="location.location_type",
        read_only=True,
    )
    available_quantity = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        read_only=True,
    )

    class Meta:
        model = InventoryBalance
        fields = [
            "id",
            "product",
            "product_name",
            "product_sku",
            "location",
            "location_name",
            "location_code",
            "location_type",
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "average_unit_cost",
        ]
        read_only_fields = fields
