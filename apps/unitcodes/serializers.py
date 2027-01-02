from decimal import Decimal

from rest_framework import serializers

from .models import (
    OpeningStockRequest,
    SalesCart,
    SalesCartLine,
    SalesOrder,
    SalesOrderLine,
    StockAdjustment,
    UnitCode,
    UnitCodeEvent,
)


class UnitCodeSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    unit_of_measure = serializers.SerializerMethodField()
    source_code = serializers.SerializerMethodField()
    purchase = serializers.SerializerMethodField()
    available_quantity = serializers.IntegerField(read_only=True)

    class Meta:
        model = UnitCode
        fields = [
            "id", "code", "product", "location", "unit_of_measure", "origin",
            "source_code", "purchase", "cost_per_unit", "total_cost", "quantity_received", "quantity_remaining",
            "quantity_reserved", "available_quantity", "price", "retail_price", "wholesale_price",
            "retail_min_quantity", "wholesale_min_quantity", "status",
            "received_on", "stop_reason", "stopped_at", "restart_requested_at",
            "restart_approved_at", "closed_at", "created_at",
        ]

    def get_product(self, obj):
        return {
            "id": str(obj.product_id),
            "name": obj.product.name,
            "pack_size": obj.product.pack_size,
            "image_url": obj.product.image_url(self.context.get("request")),
        }

    def get_location(self, obj):
        return {"id": str(obj.location_id), "code": obj.location.code, "name": obj.location.name}

    def get_unit_of_measure(self, obj):
        return {"id": obj.unit_of_measure_id, "code": obj.unit_of_measure.code}

    def get_source_code(self, obj):
        return obj.source_code.code if obj.source_code_id else None

    def get_purchase(self, obj):
        if obj.purchase_id is None:
            return None
        return {"id": str(obj.purchase_id), "reference": obj.purchase.reference}


class UnitCodeEventSerializer(serializers.ModelSerializer):
    actor = serializers.SerializerMethodField()

    class Meta:
        model = UnitCodeEvent
        fields = [
            "id", "event_type", "quantity_change", "remaining_after", "reserved_after",
            "old_value", "new_value", "reference", "reason", "actor", "created_at",
        ]

    def get_actor(self, obj):
        return obj.actor.email


class UnitCodeCreateSerializer(serializers.Serializer):
    purchase_id = serializers.UUIDField()
    price_submission_id = serializers.UUIDField()
    location_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1)
    received_on = serializers.DateField(required=False, allow_null=True)


class PriceChangeSerializer(serializers.Serializer):
    price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=True, allow_blank=False)


class MoveSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1)
    to_location_id = serializers.UUIDField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class LossSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=["SHORTAGE", "DAMAGE"])
    reason = serializers.CharField(required=True, allow_blank=False)


class SalesOrderLineSerializer(serializers.ModelSerializer):
    unit_code = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrderLine
        fields = ["unit_code", "quantity", "unit_price", "pricing_tier", "line_total"]

    def get_unit_code(self, obj):
        return obj.unit_code.code


class SalesOrderSerializer(serializers.ModelSerializer):
    lines = SalesOrderLineSerializer(many=True, read_only=True)
    location = serializers.SerializerMethodField()
    virtual_account = serializers.SerializerMethodField()
    overpaid = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrder
        fields = [
            "reference", "location", "customer_name", "status", "total_amount",
            "payment_status", "amount_paid", "paid_at", "overpaid", "virtual_account",
            "lines", "released_at", "cancelled_at", "cancel_reason", "created_at",
        ]

    def get_location(self, obj):
        return obj.location.code

    def get_virtual_account(self, obj):
        account = getattr(obj, "virtual_account", None)
        if account is None:
            return None
        return {"account_number": account.account_number, "bank_name": account.bank_name}

    def get_overpaid(self, obj):
        extra = obj.amount_paid - obj.total_amount
        return str(extra) if extra > 0 else "0.00"


class CartCreateSerializer(serializers.Serializer):
    location_id = serializers.UUIDField()
    customer_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    customer_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class CartLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1)


class CartRemoveSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()


class SalesOrderCreateSerializer(serializers.Serializer):
    location_id = serializers.UUIDField()
    customer_name = serializers.CharField(max_length=255)
    lines = serializers.ListField(
        child=serializers.DictField(), min_length=1
    )

    def validate_lines(self, lines):
        cleaned = []
        for line in lines:
            if "unit_code_id" not in line or "quantity" not in line:
                raise serializers.ValidationError("Each line needs unit_code_id and quantity.")
            cleaned.append({"unit_code_id": str(line["unit_code_id"]), "quantity": line["quantity"]})
        return cleaned


class CountSerializer(serializers.Serializer):
    counted_quantity = serializers.IntegerField(min_value=0)
    driver_number = serializers.CharField(max_length=40)
    plate_number = serializers.CharField(max_length=20)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class AdjustmentRequestSerializer(serializers.Serializer):
    quantity_change = serializers.IntegerField()
    reason = serializers.CharField()


class DecisionInputSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class OpeningStockInputSerializer(serializers.Serializer):
    purchase_id = serializers.UUIDField()
    location_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1)
    reason = serializers.CharField()


class AdjustmentSerializer(serializers.ModelSerializer):
    unit_code = serializers.SerializerMethodField()
    requested_by = serializers.SerializerMethodField()
    decided_by = serializers.SerializerMethodField()

    class Meta:
        model = StockAdjustment
        fields = [
            "id", "unit_code", "quantity_change", "reason", "status",
            "requested_by", "decided_by", "decision_notes", "requested_at", "decided_at",
        ]

    def get_unit_code(self, obj):
        return {"id": str(obj.unit_code_id), "code": obj.unit_code.code}

    def get_requested_by(self, obj):
        return obj.requested_by.email

    def get_decided_by(self, obj):
        return obj.decided_by.email if obj.decided_by_id else None


class OpeningStockSerializer(serializers.ModelSerializer):
    purchase = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    requested_by = serializers.SerializerMethodField()

    class Meta:
        model = OpeningStockRequest
        fields = [
            "id", "purchase", "location", "quantity", "status", "reason",
            "requested_by", "decision_notes", "requested_at", "decided_at",
        ]

    def get_purchase(self, obj):
        return {"id": str(obj.purchase_id), "reference": obj.purchase.reference}

    def get_location(self, obj):
        return {"id": str(obj.location_id), "code": obj.location.code}

    def get_requested_by(self, obj):
        return obj.requested_by.email


class UnitCodeRecordSerializer(serializers.ModelSerializer):
    """The full record for one unit code: where it came from, what it sold, and what happened to it."""

    product = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    unit_of_measure = serializers.SerializerMethodField()
    purchase = serializers.SerializerMethodField()
    price_submission = serializers.SerializerMethodField()
    count = serializers.SerializerMethodField()
    source_code = serializers.SerializerMethodField()
    sent_on = serializers.SerializerMethodField()
    sales = serializers.SerializerMethodField()
    transactions = serializers.SerializerMethodField()
    adjustments = serializers.SerializerMethodField()
    events = serializers.SerializerMethodField()
    available_quantity = serializers.IntegerField(read_only=True)

    class Meta:
        model = UnitCode
        fields = [
            "id", "code", "status", "origin", "product", "location", "unit_of_measure",
            "quantity_received", "quantity_remaining", "quantity_reserved", "available_quantity",
            "price", "cost_per_unit", "total_cost", "received_on", "created_at", "closed_at",
            "purchase", "price_submission", "count", "source_code", "sent_on",
            "transactions", "sales", "adjustments", "events", "stop_reason",
        ]

    def get_product(self, obj):
        return {
            "id": str(obj.product_id),
            "name": obj.product.name,
            "pack_size": obj.product.pack_size,
            "image_url": obj.product.image_url(self.context.get("request")),
        }

    def get_location(self, obj):
        return {
            "id": str(obj.location_id), "code": obj.location.code,
            "name": obj.location.name, "location_type": obj.location.location_type,
        }

    def get_unit_of_measure(self, obj):
        return {"id": obj.unit_of_measure_id, "code": obj.unit_of_measure.code}

    def get_purchase(self, obj):
        p = obj.purchase
        if p is None:
            return None
        return {
            "reference": p.reference, "supplier": p.supplier.name,
            "purchase_date": str(p.purchase_date), "total_cost": str(p.total_cost),
            "unit_cost": str(p.unit_cost),
        }

    def get_price_submission(self, obj):
        s = obj.price_submission
        if s is None:
            return None
        return {"selling_price": str(s.selling_price), "submitted_by": s.submitted_by.email,
                "submitted_at": s.submitted_at}

    def get_count(self, obj):
        if obj.receipt_confirmed_at is None:
            return None
        return {
            "counted_quantity": obj.counted_quantity,
            "confirmed_at": obj.receipt_confirmed_at,
            "confirmed_by": obj.receipt_confirmed_by.email if obj.receipt_confirmed_by_id else None,
            "driver_number": obj.receipt_driver_number,
            "plate_number": obj.receipt_plate_number,
        }

    def get_source_code(self, obj):
        if obj.source_code_id is None:
            return None
        src = obj.source_code
        return {"id": str(src.pk), "code": src.code, "location": src.location.code}

    def get_sent_on(self, obj):
        return [
            {"id": str(c.pk), "code": c.code, "location": c.location.code,
             "quantity_received": c.quantity_received, "created_at": c.created_at}
            for c in obj.child_codes.select_related("location").all()
        ]

    def get_transactions(self, obj):
        """Every confirmed payment on an order that drew from this code."""
        from apps.payments.models import Payment

        payments = Payment.objects.filter(
            order__lines__unit_code=obj, status=Payment.Status.MATCHED,
        ).select_related("order", "matched_by").distinct().order_by("-received_at")
        return [
            {"reference": p.provider_reference, "order": p.order.reference,
             "customer": p.order.customer_name, "amount": str(p.amount),
             "received_at": p.received_at,
             "source": "dev_confirmation" if p.provider_reference.startswith("DEV-") else "bank",
             "matched_by": p.matched_by.email if p.matched_by else None}
            for p in payments
        ]

    def get_sales(self, obj):
        return [
            {
                "order": line.order.reference,
                "customer": line.order.customer_name,
                "quantity": line.quantity,
                "unit_price": str(line.unit_price),
                "line_total": str(line.line_total),
                "order_status": line.order.status,
                "payment_status": line.order.payment_status,
                "released_at": line.order.released_at,
                "payments": [
                    {"reference": p.provider_reference, "amount": str(p.amount), "received_at": p.received_at}
                    for p in line.order.payments.all() if p.status == "MATCHED"
                ],
                "other_items": [
                    {"product": other.unit_code.product.name, "unit_code": other.unit_code.code,
                     "quantity": other.quantity, "line_total": str(other.line_total)}
                    for other in line.order.lines.all() if other.pk != line.pk
                ],
            }
            for line in obj.sale_lines.select_related("order").prefetch_related(
                "order__payments", "order__lines__unit_code__product",
            )
        ]

    def get_adjustments(self, obj):
        return [
            {"quantity_change": a.quantity_change, "reason": a.reason, "status": a.status,
             "requested_by": a.requested_by.email,
             "decided_by": a.decided_by.email if a.decided_by_id else None,
             "requested_at": a.requested_at}
            for a in obj.adjustments.select_related("requested_by", "decided_by").all()
        ]

    def get_events(self, obj):
        return UnitCodeEventSerializer(
            obj.events.select_related("actor").all(), many=True
        ).data
