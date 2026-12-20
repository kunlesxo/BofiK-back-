from rest_framework import serializers

from .models import Payment, ReconciliationRun


class PaymentSerializer(serializers.ModelSerializer):
    order = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = ["id", "provider_reference", "amount", "account_number", "status", "order", "received_at"]

    def get_order(self, obj):
        return obj.order.reference if obj.order_id else None


class ReconciliationSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationRun
        fields = [
            "id", "run_date", "statement_total", "system_total", "difference",
            "missing_in_system", "missing_in_statement", "amount_mismatches", "created_at",
        ]


class ReconcileInputSerializer(serializers.Serializer):
    run_date = serializers.DateField()
    lines = serializers.ListField(child=serializers.DictField(), allow_empty=True)


class ManualMatchSerializer(serializers.Serializer):
    sales_order_reference = serializers.CharField()
