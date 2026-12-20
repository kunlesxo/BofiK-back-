from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.inventory.models import (
    InventoryTransfer,
    InventoryTransferDispatch,
    InventoryTransferReceipt,
    InventoryTransferException,
)
from apps.inventory.permissions import IsActiveInventoryStaff
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors
from apps.inventory.serializers import (
    TransferCreateSerializer,
    TransferDispatchSerializer,
    TransferReceiptSerializer,
    TransferExceptionStatusSerializer,
    TransferExceptionActionSerializer,
)
from apps.inventory.services import (
    create_transfer,
    dispatch_transfer,
    receive_transfer,
    change_transfer_exception_status,
    record_transfer_exception_action,
)
from apps.locations.access import (
    get_accessible_locations,
    user_has_staff_permission,
    user_can_access_location,
)
from apps.locations.models import OrganizationalLocation


class InventoryAPIView(APIView):
    permission_classes = [IsAuthenticated, IsActiveInventoryStaff]

    def require_permission(self, permission):
        if not user_has_staff_permission(self.request.user, permission):
            raise PermissionDenied(
                "You do not have permission to perform this operation."
            )

    def require_location_access(self, location, allow_global_view=False):
        if not user_can_access_location(
            self.request.user,
            location,
            allow_global_view=allow_global_view,
        ):
            raise PermissionDenied(
                "You do not have access to this inventory location."
            )

    @staticmethod
    def handle_service_error(error):
        if isinstance(error, DjangoValidationError):
            if hasattr(error, "message_dict"):
                raise ValidationError(error.message_dict)
            raise ValidationError(error.messages)
        raise error


class TransferListCreateView(InventoryAPIView):
    """
    GET  /transfers/       List transfers visible to the staff member.
    POST /transfers/       Create a stock transfer.
    """

    def get(self, request):
        self.require_permission("view_inventory")

        locations = get_accessible_locations(request.user)

        transfers = (
            InventoryTransfer.objects
            .select_related("transaction")
            .filter(
                Q(transaction__source_location__in=locations)
                | Q(transaction__destination_location__in=locations)
            )
            .order_by("-created_at")
            .distinct()
        )

        data = [
            {
                "id": str(transfer.pk),
                "transaction_id": str(transfer.transaction_id),
                "route": transfer.route,
                "status": transfer.status,
                "source_location_id": str(
                    transfer.transaction.source_location_id
                ),
                "destination_location_id": str(
                    transfer.transaction.destination_location_id
                ),
                "created_at": transfer.created_at,
                "updated_at": transfer.updated_at,
            }
            for transfer in transfers
        ]

        return Response(data)

    def post(self, request):
        self.require_permission("initiate_stock_transfers")

        serializer = TransferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        source = data["source_location"]
        destination = data["destination_location"]

        self.require_location_access(source)
        self.require_location_access(destination)

        if (
            source.location_type == OrganizationalLocation.LocationType.WAREHOUSE
            and destination.location_type == OrganizationalLocation.LocationType.BRANCH
        ):
            route = "WAREHOUSE_TO_BRANCH"
        elif (
            source.location_type == OrganizationalLocation.LocationType.BRANCH
            and destination.location_type == OrganizationalLocation.LocationType.BRANCH
        ):
            route = "BRANCH_TO_BRANCH"
        else:
            raise ValidationError(
                "The selected source and destination do not form a supported transfer route."
            )

        items = [
            {
                "product_id": line["product"].pk,
                "quantity": line["quantity"],
            }
            for line in data["lines"]
        ]

        try:
            transfer = create_transfer(
                user=request.user,
                source_location_id=source.pk,
                destination_location_id=destination.pk,
                route=route,
                items=items,
                notes=data.get("notes", ""),
            )
        except DjangoValidationError as error:
            self.handle_service_error(error)

        notify_directors(
            event_type="transfer.created",
            category=Notification.Category.INVENTORY,
            title="Stock transfer created",
            message=(
                f"{actor_label(request.user)} created transfer "
                f"{transfer.transaction.reference}: {source.name} to "
                f"{destination.name}."
            ),
            actor=request.user,
            object_type="transfer",
            object_id=transfer.pk,
            metadata={
                "reference": transfer.transaction.reference,
                "source": source.name,
                "destination": destination.name,
            },
        )

        return Response(
            {
                "message": "Stock transfer created successfully.",
                "transfer_id": str(transfer.pk),
                "status": transfer.status,
            },
            status=status.HTTP_201_CREATED,
        )


class TransferDetailView(InventoryAPIView):
    """
    GET /transfers/<transfer_id>/
    """

    def get(self, request, transfer_id):
        self.require_permission("view_inventory")

        transfer = get_object_or_404(
            InventoryTransfer.objects.select_related("transaction"),
            pk=transfer_id,
        )

        self.require_location_access(
            transfer.transaction.source_location,
            allow_global_view=True,
        )
        self.require_location_access(
            transfer.transaction.destination_location,
            allow_global_view=True,
        )

        lines = transfer.transaction.inventorytransactionline_set.select_related(
            "product"
        )

        return Response(
            {
                "id": str(transfer.pk),
                "transaction_id": str(transfer.transaction_id),
                "route": transfer.route,
                "status": transfer.status,
                "source_location_id": str(
                    transfer.transaction.source_location_id
                ),
                "destination_location_id": str(
                    transfer.transaction.destination_location_id
                ),
                "created_at": transfer.created_at,
                "updated_at": transfer.updated_at,
                "lines": [
                    {
                        "transaction_line_id": str(line.pk),
                        "product_id": str(line.product_id),
                        "product": str(line.product),
                        "quantity": line.quantity,
                        "unit_cost": line.unit_cost,
                    }
                    for line in lines
                ],
            }
        )


class TransferDispatchView(InventoryAPIView):
    """
    POST /transfers/<transfer_id>/dispatches/
    """

    def post(self, request, transfer_id):
        self.require_permission("initiate_stock_transfers")

        transfer = get_object_or_404(
            InventoryTransfer.objects.select_related("transaction"),
            pk=transfer_id,
        )

        self.require_location_access(
            transfer.transaction.source_location
        )

        serializer = TransferDispatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        items = [
            {
                "transaction_line_id": line["transaction_line"],
                "quantity": line["quantity_dispatched"],
            }
            for line in serializer.validated_data["lines"]
        ]

        try:
            dispatch = dispatch_transfer(
                user=request.user,
                transfer_id=transfer.pk,
                items=items,
                notes=serializer.validated_data.get("notes", ""),
            )
        except DjangoValidationError as error:
            self.handle_service_error(error)

        notify_directors(
            event_type="transfer.dispatched",
            category=Notification.Category.INVENTORY,
            title="Stock dispatched",
            message=(
                f"{actor_label(request.user)} dispatched "
                f"{dispatch.reference} for transfer "
                f"{transfer.transaction.reference}: "
                f"{transfer.transaction.source_location.name} to "
                f"{transfer.transaction.destination_location.name}."
            ),
            actor=request.user,
            object_type="transfer",
            object_id=transfer.pk,
            metadata={
                "reference": transfer.transaction.reference,
                "dispatch": dispatch.reference,
            },
        )

        return Response(
            {
                "message": "Transfer dispatch recorded successfully.",
                "dispatch_id": str(dispatch.pk),
                "reference": dispatch.reference,
                "transfer_id": str(transfer.pk),
            },
            status=status.HTTP_201_CREATED,
        )


class TransferReceiptView(InventoryAPIView):
    """
    POST /dispatches/<dispatch_id>/receipts/
    """

    def post(self, request, dispatch_id):
        self.require_permission("receive_stock")

        dispatch = get_object_or_404(
            InventoryTransferDispatch.objects.select_related(
                "transfer__transaction"
            ),
            pk=dispatch_id,
        )

        self.require_location_access(
            dispatch.transfer.transaction.destination_location
        )

        serializer = TransferReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        items = [
            {
                "dispatch_line_id": line["dispatch_line"],
                "quantity_received": line["quantity_received"],
                "quantity_accepted": line["quantity_accepted"],
                "quantity_rejected": line["quantity_rejected"],
                "quantity_damaged": line["quantity_damaged"],
                "notes": line.get("notes", ""),
            }
            for line in serializer.validated_data["lines"]
        ]

        try:
            receipt = receive_transfer(
                user=request.user,
                dispatch_id=dispatch.pk,
                items=items,
                notes=serializer.validated_data.get("notes", ""),
            )
        except DjangoValidationError as error:
            self.handle_service_error(error)

        transfer = dispatch.transfer
        route_text = (
            f"{transfer.transaction.source_location.name} to "
            f"{transfer.transaction.destination_location.name}"
        )
        exception_count = InventoryTransferException.objects.filter(
            receipt_line__receipt=receipt
        ).count()

        if exception_count:
            notify_directors(
                event_type="transfer.exception_opened",
                category=Notification.Category.INVENTORY,
                severity=Notification.Severity.IMPORTANT,
                title="Transfer received with problems",
                message=(
                    f"{actor_label(request.user)} received "
                    f"{receipt.reference} for transfer "
                    f"{transfer.transaction.reference} ({route_text}) with "
                    f"{exception_count} rejected or damaged "
                    f"line{'s' if exception_count != 1 else ''}. "
                    "A review case was opened."
                ),
                actor=request.user,
                object_type="transfer",
                object_id=transfer.pk,
                metadata={
                    "reference": transfer.transaction.reference,
                    "receipt": receipt.reference,
                    "exceptions": exception_count,
                },
            )
        else:
            notify_directors(
                event_type="transfer.received",
                category=Notification.Category.INVENTORY,
                title="Stock received",
                message=(
                    f"{actor_label(request.user)} received "
                    f"{receipt.reference} for transfer "
                    f"{transfer.transaction.reference} ({route_text})."
                ),
                actor=request.user,
                object_type="transfer",
                object_id=transfer.pk,
                metadata={
                    "reference": transfer.transaction.reference,
                    "receipt": receipt.reference,
                },
            )

        return Response(
            {
                "message": "Transfer receipt recorded successfully.",
                "receipt_id": str(receipt.pk),
                "reference": receipt.reference,
                "is_confirmed": receipt.is_confirmed,
            },
            status=status.HTTP_201_CREATED,
        )


class TransferExceptionListView(InventoryAPIView):
    """
    GET /exceptions/
    """

    def get(self, request):
        self.require_permission("view_inventory")

        locations = get_accessible_locations(request.user)

        exceptions = (
            InventoryTransferException.objects
            .select_related(
                "receipt_line__receipt__dispatch__transfer__transaction"
            )
            .filter(
                receipt_line__receipt__dispatch__transfer__transaction__destination_location__in=locations
            )
            .order_by("-created_at")
            .distinct()
        )

        data = [
            {
                "id": str(exception.pk),
                "transfer_id": str(
                    exception.receipt_line.receipt.dispatch.transfer_id
                ),
                "exception_type": exception.exception_type,
                "quantity_reported": exception.quantity_reported,
                "quantity_resolved": exception.quantity_resolved,
                "quantity_outstanding": exception.quantity_outstanding,
                "status": exception.status,
                "description": exception.description,
                "created_at": exception.created_at,
            }
            for exception in exceptions
        ]

        return Response(data)


class TransferExceptionStatusView(InventoryAPIView):
    """
    POST /exceptions/<exception_id>/status/
    """

    def post(self, request, exception_id):
        self.require_permission("receive_stock")

        exception = get_object_or_404(
            InventoryTransferException.objects.select_related(
                "receipt_line__receipt__dispatch__transfer__transaction"
            ),
            pk=exception_id,
        )

        destination = (
            exception.receipt_line.receipt.dispatch.transfer
            .transaction.destination_location
        )
        self.require_location_access(destination)

        serializer = TransferExceptionStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            updated = change_transfer_exception_status(
                user=request.user,
                exception_id=exception.pk,
                new_status=serializer.validated_data["status"],
                notes=serializer.validated_data.get("notes", ""),
            )
        except DjangoValidationError as error:
            self.handle_service_error(error)

        return Response(
            {
                "message": "Exception status updated.",
                "exception_id": str(updated.pk),
                "status": updated.status,
            }
        )


class TransferExceptionActionView(InventoryAPIView):
    """
    POST /exceptions/<exception_id>/actions/
    """

    def post(self, request, exception_id):
        self.require_permission("receive_stock")

        exception = get_object_or_404(
            InventoryTransferException.objects.select_related(
                "receipt_line__receipt__dispatch__transfer__transaction"
            ),
            pk=exception_id,
        )

        destination = (
            exception.receipt_line.receipt.dispatch.transfer
            .transaction.destination_location
        )
        self.require_location_access(destination)

        serializer = TransferExceptionActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            action = record_transfer_exception_action(
                user=request.user,
                exception_id=exception.pk,
                action_type=serializer.validated_data["action_type"],
                quantity_resolved=serializer.validated_data["quantity"],
                notes=serializer.validated_data.get("notes", ""),
            )
        except DjangoValidationError as error:
            self.handle_service_error(error)

        return Response(
            {
                "message": "Exception action recorded successfully.",
                "action_id": str(action.pk),
                "exception_id": str(exception.pk),
                "action_type": action.action_type,
                "quantity_resolved": action.quantity_resolved,
            },
            status=status.HTTP_201_CREATED,
        )


class InventoryBalanceListView(InventoryAPIView):
    """
    GET /balances/

    Lists stock balances for locations the staff member
    is authorized to view.
    """

    def get(self, request):
        self.require_permission("view_inventory")

        from apps.inventory.models import InventoryBalance
        from apps.inventory.stock_balance_serializers import (
            InventoryBalanceSerializer,
        )

        locations = get_accessible_locations(request.user)

        balances = (
            InventoryBalance.objects
            .select_related("product", "location")
            .filter(location__in=locations)
            .order_by("location__name", "product__name")
        )

        location_id = request.query_params.get("location")
        product_id = request.query_params.get("product")
        search = request.query_params.get("search")

        if location_id:
            balances = balances.filter(location_id=location_id)

        if product_id:
            balances = balances.filter(product_id=product_id)

        if search:
            balances = balances.filter(
                Q(product__name__icontains=search)
                | Q(product__sku__icontains=search)
                | Q(location__name__icontains=search)
                | Q(location__code__icontains=search)
            )

        serializer = InventoryBalanceSerializer(
            balances,
            many=True,
        )

        return Response(serializer.data)


class InventoryBalanceDetailView(InventoryAPIView):
    """
    GET /balances/<balance_id>/

    Displays one stock balance, provided the staff member
    can view its location.
    """

    def get(self, request, balance_id):
        self.require_permission("view_inventory")

        from apps.inventory.models import InventoryBalance
        from apps.inventory.stock_balance_serializers import (
            InventoryBalanceSerializer,
        )

        locations = get_accessible_locations(request.user)

        balance = get_object_or_404(
            InventoryBalance.objects.select_related(
                "product",
                "location",
            ).filter(location__in=locations),
            pk=balance_id,
        )

        serializer = InventoryBalanceSerializer(balance)

        return Response(serializer.data)
