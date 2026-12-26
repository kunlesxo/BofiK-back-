from django.urls import path

from .procurement_views import (
    PurchaseOrderApproveView,
    PurchaseOrderListCreateView,
    PurchaseOrderReceiveView,
    SupplierInvoiceApproveView,
    SupplierInvoiceCreateView,
    SupplierInvoiceListView,
    SupplierInvoiceResolveView,
)
from .views import (
    PriceSubmitView,
    PriceApproveView,
    PriceRejectView,
    PriceWithdrawView,
    PurchaseListCreateView,
    SupplierListCreateView,
)

urlpatterns = [
    path("orders/", PurchaseOrderListCreateView.as_view(), name="po-list-create"),
    path("orders/<uuid:pk>/approve/", PurchaseOrderApproveView.as_view(), name="po-approve"),
    path("orders/<uuid:pk>/receive/", PurchaseOrderReceiveView.as_view(), name="po-receive"),
    path("orders/<uuid:pk>/invoices/", SupplierInvoiceCreateView.as_view(), name="po-invoice"),
    path("invoices/", SupplierInvoiceListView.as_view(), name="invoice-list"),
    path("invoices/<uuid:pk>/approve/", SupplierInvoiceApproveView.as_view(), name="invoice-approve"),
    path("suppliers/", SupplierListCreateView.as_view(), name="supplier-list-create"),
    path("purchases/", PurchaseListCreateView.as_view(), name="purchase-list-create"),
    path("purchases/<uuid:pk>/prices/", PriceSubmitView.as_view(), name="purchase-price-submit"),
    path("prices/<uuid:pk>/withdraw/", PriceWithdrawView.as_view(), name="price-withdraw"),
    path("prices/<uuid:pk>/approve/", PriceApproveView.as_view(), name="price-approve"),
    path("prices/<uuid:pk>/reject/", PriceRejectView.as_view(), name="price-reject"),
    path("invoices/<uuid:pk>/approve/", SupplierInvoiceApproveView.as_view(), name="invoice-approve"),
    path("invoices/<uuid:pk>/resolve/", SupplierInvoiceResolveView.as_view(), name="invoice-resolve"),
]
