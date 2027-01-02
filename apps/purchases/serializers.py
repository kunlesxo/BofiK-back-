from rest_framework import serializers

from .models import PriceSubmission, Purchase, Supplier


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ["id", "code", "name", "phone", "email", "is_active", "created_at"]
        read_only_fields = ["id", "is_active", "created_at"]


class PriceSubmissionSerializer(serializers.ModelSerializer):
    submitted_by = serializers.SerializerMethodField()

    class Meta:
        model = PriceSubmission
        fields = [
            "id", "selling_price", "retail_price", "wholesale_price",
            "retail_min_quantity", "wholesale_min_quantity", "status",
            "submitted_by", "submitted_at", "note", "approved_at", "rejected_at", "rejection_reason",
        ]

    def get_submitted_by(self, obj):
        return obj.submitted_by.email


class PurchaseSerializer(serializers.ModelSerializer):
    pending_price = serializers.SerializerMethodField()
    supplier = serializers.SerializerMethodField()
    product = serializers.SerializerMethodField()
    unit_of_measure = serializers.SerializerMethodField()
    unit_cost = serializers.SerializerMethodField()
    quantity_unallocated = serializers.IntegerField(read_only=True)
    active_price = serializers.SerializerMethodField()
    recorded_by = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = [
            "id", "reference", "supplier", "product", "unit_of_measure", "quantity",
            "quantity_allocated", "quantity_unallocated", "total_cost", "unit_cost",
            "purchase_date", "recorded_by", "pending_price", "active_price", "created_at",
        ]

    def get_supplier(self, obj):
        return {"id": str(obj.supplier_id), "name": obj.supplier.name}

    def get_product(self, obj):
        return {"id": str(obj.product_id), "name": obj.product.name}

    def get_unit_of_measure(self, obj):
        return {"id": obj.unit_of_measure_id, "code": obj.unit_of_measure.code}

    def get_unit_cost(self, obj):
        return str(obj.unit_cost)

    def get_recorded_by(self, obj):
        return obj.recorded_by.email

    def get_pending_price(self, obj):
        waiting = obj.price_submissions.filter(status=PriceSubmission.Status.SUBMITTED).first()
        return PriceSubmissionSerializer(waiting).data if waiting else None

    def get_active_price(self, obj):
        active = obj.price_submissions.filter(status=PriceSubmission.Status.APPROVED).first()
        if not active:
            return None
        return {"id": str(active.pk), "selling_price": str(active.selling_price)}


class SupplierCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    code = serializers.CharField(max_length=30)
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    email = serializers.EmailField(required=False, allow_blank=True, default="")


class PurchaseCreateSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    product_id = serializers.UUIDField()
    unit_of_measure_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)
    total_cost = serializers.DecimalField(max_digits=16, decimal_places=2)
    purchase_date = serializers.DateField(required=False, allow_null=True)


class PriceSubmitSerializer(serializers.Serializer):
    selling_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    retail_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    wholesale_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    retail_min_quantity = serializers.IntegerField(required=False, allow_null=True)
    wholesale_min_quantity = serializers.IntegerField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")


class PriceDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class WithdrawSerializer(serializers.Serializer):
    reason = serializers.CharField()
