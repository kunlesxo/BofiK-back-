from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import (
    InventoryTransfer,
    InventoryTransferDispatch,
    InventoryTransferReceipt,
    InventoryTransferException,
    InventoryTransferExceptionAction,
)
from apps.locations.models import OrganizationalLocation
from apps.products.models import Product


class TransferLineInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.all()
    )
    quantity = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )


class TransferCreateSerializer(serializers.Serializer):
    source_location = serializers.PrimaryKeyRelatedField(
        queryset=OrganizationalLocation.objects.filter(status="ACTIVE")
    )
    destination_location = serializers.PrimaryKeyRelatedField(
        queryset=OrganizationalLocation.objects.filter(status="ACTIVE")
    )
    lines = TransferLineInputSerializer(many=True, allow_empty=False)
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )

    def validate(self, attrs):
        source = attrs["source_location"]
        destination = attrs["destination_location"]

        if source.pk == destination.pk:
            raise serializers.ValidationError(
                "Source and destination locations must be different."
            )

        if source.location_type not in (
            OrganizationalLocation.LocationType.WAREHOUSE,
            OrganizationalLocation.LocationType.BRANCH,
        ):
            raise serializers.ValidationError(
                "The source must be a warehouse or branch."
            )

        if destination.location_type not in (
            OrganizationalLocation.LocationType.WAREHOUSE,
            OrganizationalLocation.LocationType.BRANCH,
        ):
            raise serializers.ValidationError(
                "The destination must be a warehouse or branch."
            )

        product_ids = [line["product"].pk for line in attrs["lines"]]

        if len(product_ids) != len(set(product_ids)):
            raise serializers.ValidationError(
                {"lines": "A product can only appear once in a transfer."}
            )

        return attrs


class DispatchLineInputSerializer(serializers.Serializer):
    transaction_line = serializers.UUIDField()
    quantity_dispatched = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )


class TransferDispatchSerializer(serializers.Serializer):
    lines = DispatchLineInputSerializer(many=True, allow_empty=False)
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )

    def validate(self, attrs):
        line_ids = [line["transaction_line"] for line in attrs["lines"]]

        if len(line_ids) != len(set(line_ids)):
            raise serializers.ValidationError(
                {"lines": "A transaction line can only appear once per dispatch."}
            )

        return attrs


class ReceiptLineInputSerializer(serializers.Serializer):
    dispatch_line = serializers.UUIDField()
    quantity_received = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )
    quantity_accepted = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    quantity_rejected = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    quantity_damaged = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )

    def validate(self, attrs):
        received = attrs["quantity_received"]
        accepted = attrs["quantity_accepted"]
        rejected = attrs["quantity_rejected"]
        damaged = attrs["quantity_damaged"]

        if received != accepted + rejected + damaged:
            raise serializers.ValidationError(
                "Received quantity must equal accepted + rejected + damaged."
            )

        return attrs


class TransferReceiptSerializer(serializers.Serializer):
    lines = ReceiptLineInputSerializer(many=True, allow_empty=False)
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )

    def validate(self, attrs):
        dispatch_line_ids = [
            line["dispatch_line"] for line in attrs["lines"]
        ]

        if len(dispatch_line_ids) != len(set(dispatch_line_ids)):
            raise serializers.ValidationError(
                {"lines": "A dispatch line can only appear once per receipt."}
            )

        return attrs


class TransferExceptionStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=InventoryTransferException.Status.choices
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )


class TransferExceptionActionSerializer(serializers.Serializer):
    action_type = serializers.ChoiceField(
        choices=InventoryTransferExceptionAction.ActionType.choices
    )
    quantity = serializers.DecimalField(
        max_digits=20,
        decimal_places=3,
        min_value=Decimal("0"),
        required=False,
        default=Decimal("0"),
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )
