from datetime import date

from django.core.exceptions import (
    ObjectDoesNotExist,
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from django.utils.dateparse import parse_datetime
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.views import ActiveStaffPermission

from . import services
from .exports import XLSX_MIME, daily_workbook_for
from .models import SalesOrder, UnitCode, UnitCodeEvent
from .receipts import receipt_pdf
from .serializers import (
    CartCreateSerializer,
    CartLineSerializer,
    CartRemoveSerializer,
    LossSerializer,
    MoveSerializer,
    PriceChangeSerializer,
    ReasonSerializer,
    SalesOrderCreateSerializer,
    SalesOrderSerializer,
    UnitCodeCreateSerializer,
    UnitCodeEventSerializer,
    UnitCodeSerializer,
)


def _error(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, ObjectDoesNotExist):
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    raise exc


class UnitCodeListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        try:
            qs = services.visible_unit_codes(request.user).select_related(
                "product", "location", "unit_of_measure", "source_code"
            )
        except DjangoPermissionDenied as exc:
            return _error(exc)
        params = request.query_params
        if params.get("location"):
            qs = qs.filter(location_id=params["location"])
        if params.get("product"):
            qs = qs.filter(product_id=params["product"])
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("live") in ("1", "true") and params.get("location"):
            # The sales terminal shows one card per product: the unit on sale now.
            qs = qs.filter(pk__in=[code.pk for code in services.live_units_at(params["location"])])
        return Response(UnitCodeSerializer(qs, many=True).data)

    def post(self, request):
        ser = UnitCodeCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.create_unit_code(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data, status=status.HTTP_201_CREATED)


class UnitCodeDetailView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request, pk):
        try:
            code = services.visible_unit_codes(request.user).select_related(
                "product", "location", "unit_of_measure", "source_code"
            ).get(pk=pk)
        except ObjectDoesNotExist:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        except DjangoPermissionDenied as exc:
            return _error(exc)
        from .serializers import UnitCodeRecordSerializer
        return Response(UnitCodeRecordSerializer(code).data)


class UnitCodePriceView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = PriceChangeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.set_price(user=request.user, unit_code_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class UnitCodeStopView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = ReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.stop_sales(user=request.user, unit_code_id=pk, reason=ser.validated_data["reason"])
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class UnitCodeRequestRestartView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = ReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.request_restart(user=request.user, unit_code_id=pk, reason=ser.validated_data["reason"])
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class UnitCodeApproveRestartView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            code = services.approve_restart(user=request.user, unit_code_id=pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class UnitCodeMoveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = MoveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            target = services.move_stock(user=request.user, unit_code_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(target).data, status=status.HTTP_201_CREATED)


class UnitCodeLossView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = LossSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.report_loss(user=request.user, unit_code_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class SalesOrderListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        try:
            qs = services.visible_sales_orders(request.user).prefetch_related("lines__unit_code").select_related("location")
        except DjangoPermissionDenied as exc:
            return _error(exc)
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("reference"):
            qs = qs.filter(reference__icontains=request.query_params["reference"].strip())
        return Response(SalesOrderSerializer(qs, many=True).data)

    def post(self, request):
        ser = SalesOrderCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            order = services.create_sales_order(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(SalesOrderSerializer(order).data, status=status.HTTP_201_CREATED)


class SalesOrderReleaseView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, reference):
        try:
            order = services.release_sales_order(user=request.user, reference=reference)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(SalesOrderSerializer(order).data)


class SalesOrderConfirmPaymentView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, reference):
        from apps.payments.services import confirm_with_dev_code

        try:
            order = confirm_with_dev_code(
                user=request.user, reference=reference,
                code=request.data.get("confirmation_code", ""),
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(SalesOrderSerializer(order).data)


class SalesOrderCancelView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, reference):
        ser = ReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            order = services.cancel_sales_order(user=request.user, reference=reference, reason=ser.validated_data["reason"])
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(SalesOrderSerializer(order).data)


class SalesOrderReceiptView(APIView):
    """Invoice while unpaid, receipt once paid. Opens as a PDF in the browser."""

    permission_classes = [ActiveStaffPermission]

    def get(self, request, reference):
        try:
            queryset = services.visible_sales_orders(request.user).select_related(
                "location", "created_by", "virtual_account"
            ).prefetch_related("lines__unit_code__product")
            order = queryset.get(reference=reference)
        except (DjangoPermissionDenied, ObjectDoesNotExist) as exc:
            return _error(exc)
        response = HttpResponse(receipt_pdf(order), content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{order.reference}.pdf"'
        return response


class DailySalesExportView(APIView):
    """The day's successful sales as an Excel workbook. Defaults to today in Lagos time."""

    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        raw = request.query_params.get("date")
        try:
            day = date.fromisoformat(raw) if raw else timezone.localdate()
        except ValueError:
            return Response({"detail": "Use the date format YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            content = daily_workbook_for(request.user, day)
        except DjangoPermissionDenied as exc:
            return _error(exc)
        response = HttpResponse(content, content_type=XLSX_MIME)
        response["Content-Disposition"] = f'attachment; filename="bofik-sales-{day.isoformat()}.xlsx"'
        return response


class CartCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request):
        ser = CartCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            cart = services.open_cart(user=request.user, **ser.validated_data)
            summary = services.cart_summary(request.user, cart.pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(summary, status=status.HTTP_201_CREATED)


class CartDetailView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request, pk):
        try:
            return Response(services.cart_summary(request.user, pk))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class CartAddLineView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = CartLineSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.add_to_cart(user=request.user, cart_id=pk, **ser.validated_data)
            return Response(services.cart_summary(request.user, pk))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class CartRemoveLineView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = CartRemoveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.remove_from_cart(user=request.user, cart_id=pk, **ser.validated_data)
            return Response(services.cart_summary(request.user, pk))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class CartCheckoutView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            order = services.checkout_cart(user=request.user, cart_id=pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(SalesOrderSerializer(order).data, status=status.HTTP_201_CREATED)



class AwaitingCountView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        try:
            qs = services.awaiting_count(request.user).select_related("product", "location", "unit_of_measure")
        except DjangoPermissionDenied as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(qs, many=True).data)


class CountInView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        from .serializers import CountSerializer
        ser = CountSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            code = services.confirm_receipt(user=request.user, unit_code_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(UnitCodeSerializer(code).data)


class SiteSummaryView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        location = request.query_params.get("location")
        if not location:
            return Response({"detail": "Choose a location."}, status=400)
        try:
            return Response(services.site_summary(request.user, location))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class ActivityFeedView(APIView):
    """Unit code events, newest first. Pass `since` to fetch the oldest events after that moment, so polling with the newest returned timestamp reads a busy stretch in order."""

    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        since = None
        raw_since = request.query_params.get("since")
        if raw_since:
            since = parse_datetime(raw_since)
            if since is None:
                return Response(
                    {"detail": "since must be an ISO 8601 date and time."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        try:
            return Response(services.activity_feed(
                request.user,
                location_id=request.query_params.get("location") or None,
                since=since,
                limit=request.query_params.get("limit"),
            ))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class DailySalesReportView(APIView):
    """Every unit sold on one day (default today), counted on the day its order was paid, with totals by branch and product."""

    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        day = None
        raw_day = request.query_params.get("date")
        if raw_day:
            try:
                day = date.fromisoformat(raw_day)
            except ValueError:
                return Response(
                    {"detail": "date must be YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        try:
            return Response(services.daily_sales_report(
                request.user,
                day=day,
                location_id=request.query_params.get("location") or None,
            ))
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)


class AdjustmentListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        from .serializers import AdjustmentSerializer
        try:
            qs = services.visible_adjustments(request.user)
        except DjangoPermissionDenied as exc:
            return _error(exc)
        return Response(AdjustmentSerializer(qs, many=True).data)

    def post(self, request, pk=None):
        from .serializers import AdjustmentRequestSerializer, AdjustmentSerializer
        ser = AdjustmentRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            adjustment = services.request_adjustment(
                user=request.user, unit_code_id=pk, **ser.validated_data
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(AdjustmentSerializer(adjustment).data, status=status.HTTP_201_CREATED)


class AdjustmentDecideView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        from .serializers import AdjustmentSerializer, DecisionInputSerializer
        ser = DecisionInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            adjustment = services.decide_adjustment(user=request.user, adjustment_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(AdjustmentSerializer(adjustment).data)


class OpeningStockListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        from .serializers import OpeningStockSerializer
        try:
            qs = services.visible_opening_requests(request.user)
        except DjangoPermissionDenied as exc:
            return _error(exc)
        return Response(OpeningStockSerializer(qs, many=True).data)

    def post(self, request):
        from .serializers import OpeningStockInputSerializer, OpeningStockSerializer
        ser = OpeningStockInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            opening = services.request_opening_stock(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(OpeningStockSerializer(opening).data, status=status.HTTP_201_CREATED)


class OpeningStockDecideView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        from .serializers import DecisionInputSerializer, OpeningStockSerializer
        ser = DecisionInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            opening = services.decide_opening_stock(user=request.user, request_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(OpeningStockSerializer(opening).data)
