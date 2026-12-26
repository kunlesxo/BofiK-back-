
from rest_framework import serializers

from .models import Brand, Product, ProductCategory, UnitOfMeasure


class BrandSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    class Meta:
        model = Brand
        fields = [
            "id",
            "code",
            "name",
            "description",
            "is_active",
            "logo",
            "created_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "created_by_email",
            "created_at",
            "updated_at",
        ]

    def validate_code(self, value):
        return value.strip().upper()

    def validate_name(self, value):
        return value.strip()


class ProductCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductCategory
        fields = [
            "id",
            "code",
            "name",
            "description",
            "parent",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class UnitOfMeasureSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnitOfMeasure
        fields = [
            "id",
            "code",
            "name",
            "symbol",
            "decimal_places",
            "is_active",
        ]
        read_only_fields = fields


class ProductSerializer(serializers.ModelSerializer):
    brand_name = serializers.CharField(
        source="brand.name",
        read_only=True,
    )

    category_name = serializers.CharField(
        source="category.name",
        read_only=True,
        allow_null=True,
    )

    base_unit_name = serializers.CharField(
        source="base_unit.name",
        read_only=True,
    )

    base_unit_code = serializers.CharField(
        source="base_unit.code",
        read_only=True,
    )

    image_url = serializers.SerializerMethodField()

    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    class Meta:
        model = Product
        fields = [
            "id",
            "brand",
            "brand_name",
            "sku",
            "barcode",
            "name",
            "description",
            "pack_size",
            "image_url",
            "wholesale_price",
            "retail_price",
            "image",
            "category",
            "category_name",
            "base_unit",
            "base_unit_name",
            "base_unit_code",
            "status",
            "created_by_email",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "brand_name",
            "category_name",
            "base_unit_name",
            "base_unit_code",
            "created_by_email",
            "created_at",
            "updated_at",
        ]

    def get_image_url(self, obj):
        return obj.image_url(self.context.get("request"))

    def validate_brand(self, value):
        if value is None or not value.is_active:
            raise serializers.ValidationError(
                "Select an active brand."
            )
        return value

    def validate_base_unit(self, value):
        if value.code not in {"CARTON", "BAG", "KEG"}:
            raise serializers.ValidationError(
                "Only Carton, Bag and Keg are approved product units."
            )

        if not value.is_active:
            raise serializers.ValidationError(
                "This unit of measure is inactive."
            )

        return value

    def validate_category(self, value):
        if value is not None and not value.is_active:
            raise serializers.ValidationError(
                "Products cannot be assigned to an inactive category."
            )
        return value

    def validate(self, attrs):
        if self.instance is None:
            if not attrs.get("brand"):
                raise serializers.ValidationError({
                    "brand": "A brand is required when creating a product."
                })

            if attrs.get("wholesale_price") is None:
                raise serializers.ValidationError({
                    "wholesale_price": "Wholesale price is required."
                })

            if attrs.get("retail_price") is None:
                raise serializers.ValidationError({
                    "retail_price": "Retail price is required."
                })

        return attrs
