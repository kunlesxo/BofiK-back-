from django.urls import path

from apps.inventory.views import (
    TransferListCreateView,
    TransferDetailView,
    TransferDispatchView,
    TransferReceiptView,
    TransferExceptionListView,
    TransferExceptionStatusView,
    TransferExceptionActionView,
    InventoryBalanceListView,
    InventoryBalanceDetailView,
)

app_name = "inventory"

urlpatterns = [
    # Stock transfers
    path(
        "transfers/",
        TransferListCreateView.as_view(),
        name="transfer-list-create",
    ),
    path(
        "transfers/<uuid:transfer_id>/",
        TransferDetailView.as_view(),
        name="transfer-detail",
    ),
    path(
        "transfers/<uuid:transfer_id>/dispatches/",
        TransferDispatchView.as_view(),
        name="transfer-dispatch",
    ),

    # Transfer receipts
    path(
        "dispatches/<uuid:dispatch_id>/receipts/",
        TransferReceiptView.as_view(),
        name="transfer-receipt",
    ),

    # Transfer exceptions
    path(
        "exceptions/",
        TransferExceptionListView.as_view(),
        name="transfer-exception-list",
    ),
    path(
        "exceptions/<uuid:exception_id>/status/",
        TransferExceptionStatusView.as_view(),
        name="transfer-exception-status",
    ),
    path(
        "exceptions/<uuid:exception_id>/actions/",
        TransferExceptionActionView.as_view(),
        name="transfer-exception-action",
    ),

    # Stock balances
    path(
        "balances/",
        InventoryBalanceListView.as_view(),
        name="inventory-balance-list",
    ),
    path(
        "balances/<uuid:balance_id>/",
        InventoryBalanceDetailView.as_view(),
        name="inventory-balance-detail",
    ),
]
