from django.core.exceptions import (
    ObjectDoesNotExist,
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.access import get_accessible_locations, user_has_staff_permission
from apps.locations.views import ActiveStaffPermission

from . import procurement as proc
from .models import PurchaseOrder, SupplierInvoice


def _error(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, ObjectDoesNotExist):
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    raise exc


def order_payload(order):
    return {
        "id": str(order.pk),
        "reference": order.reference,
        "status": order.status,
        "supplier": {"id": str(order.supplier_id), "name": order.supplier.name},
        "location": {"id": str(order.location_id), "code": order.location.code, "name": order.location.name},
        "total_amount": str(order.total_amount),
        "created_by": order.created_by.email,
        "approved_by": order.approved_by.email if order.approved_by_id else None,
        "lines": [
            {
                "id": str(line.pk),
                "product": line.product.name,
                "product_id": str(line.product_id),
                "unit": line.unit_of_measure.code,
                "quantity_ordered": line.quantity_ordered,
                "quantity_received": line.quantity_received,
                "unit_price": str(line.unit_price),
                "line_total": str(line.line_total),
            }
            for line in order.lines.select_related("product", "unit_of_measure").all()
        ],
        "invoices": [
            {"id": str(inv.pk), "invoice_number": inv.invoice_number, "status": inv.status,
             "total_amount": str(inv.total_amount), "match_notes": inv.match_notes}
            for inv in order.invoices.all()
        ],
    }


def invoice_payload(invoice):
    return {
        "id": str(invoice.pk),
        "invoice_number": invoice.invoice_number,
        "supplier": invoice.supplier.name,
        "order": invoice.order.reference,
        "status": invoice.status,
        "total_amount": str(invoice.total_amount),
        "match_notes": invoice.match_notes,
        "recorded_by": invoice.recorded_by.email,
        "approved_by": invoice.approved_by.email if invoice.approved_by_id else None,
    }


def _can_see_all(user):
    return user.is_superuser or user_has_staff_permission(user, "purchases.view_purchases")


class PurchaseOrderListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        user = request.user
        if _can_see_all(user):
            qs = PurchaseOrder.objects.all()
        elif user_has_staff_permission(user, "purchases.record_goods_receipt"):
            qs = PurchaseOrder.objects.filter(location__in=get_accessible_locations(user))
        else:
            return Response({"detail": "You do not have permission to view purchase orders."}, status=403)
        qs = qs.select_related("supplier", "location", "created_by", "approved_by").prefetch_related("lines__product", "lines__unit_of_measure", "invoices")
        return Response([order_payload(o) for o in qs])

    def post(self, request):
        data = request.data
        try:
            order = proc.create_purchase_order(
                user=request.user,
                supplier_id=data.get("supplier_id"),
                location_id=data.get("location_id"),
                lines=data.get("lines") or [],
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(order_payload(order), status=status.HTTP_201_CREATED)


class PurchaseOrderApproveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            order = proc.approve_purchase_order(user=request.user, order_id=pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(order_payload(order))


class PurchaseOrderReceiveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            order = proc.record_goods_receipt(user=request.user, order_id=pk, received=request.data.get("lines") or [])
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(order_payload(order))


class SupplierInvoiceCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            invoice = proc.record_supplier_invoice(
                user=request.user, order_id=pk,
                invoice_number=request.data.get("invoice_number", ""),
                lines=request.data.get("lines") or [],
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(invoice_payload(invoice), status=status.HTTP_201_CREATED)


class SupplierInvoiceListView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not _can_see_all(request.user):
            return Response({"detail": "You do not have permission to view invoices."}, status=403)
        qs = SupplierInvoice.objects.select_related("supplier", "order", "recorded_by", "approved_by")
        return Response([invoice_payload(i) for i in qs])


class SupplierInvoiceApproveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            invoice = proc.approve_supplier_invoice(user=request.user, invoice_id=pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(invoice_payload(invoice))


class SupplierInvoiceResolveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        resolution_note = request.data.get("resolution_note")
        
        try:
            invoice = proc.resolve_disputed_invoice(
                user=request.user, 
                invoice_id=pk,
                resolution_note=resolution_note
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
            
        return Response(invoice_payload(invoice))