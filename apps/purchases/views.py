from django.core.exceptions import (
    ObjectDoesNotExist,
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.access import user_has_staff_permission
from apps.locations.views import ActiveStaffPermission

from . import services
from .models import Purchase, Supplier
from .serializers import (
    PriceDecisionSerializer,
    PriceSubmissionSerializer,
    PriceSubmitSerializer,
    PurchaseCreateSerializer,
    PurchaseSerializer,
    SupplierCreateSerializer,
    SupplierSerializer,
    WithdrawSerializer,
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


def _can_view(user):
    return user.is_superuser or user_has_staff_permission(user, "purchases.view_purchases")


class SupplierListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not _can_view(request.user):
            return Response({"detail": "You do not have permission to view suppliers."}, status=403)
        return Response(SupplierSerializer(Supplier.objects.all(), many=True).data)

    def post(self, request):
        ser = SupplierCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            supplier = services.create_supplier(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError) as exc:
            return _error(exc)
        return Response(SupplierSerializer(supplier).data, status=status.HTTP_201_CREATED)


class PurchaseListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not _can_view(request.user):
            return Response({"detail": "You do not have permission to view purchases."}, status=403)
        qs = Purchase.objects.select_related("supplier", "product", "unit_of_measure", "recorded_by")
        return Response(PurchaseSerializer(qs, many=True).data)

    def post(self, request):
        ser = PurchaseCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            purchase = services.record_purchase(user=request.user, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError) as exc:
            return _error(exc)
        return Response(PurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)


class PriceSubmitView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = PriceSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            submission = services.submit_price(user=request.user, purchase_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(PriceSubmissionSerializer(submission).data, status=status.HTTP_201_CREATED)


class PriceWithdrawView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = WithdrawSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            submission = services.withdraw_price(user=request.user, submission_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(PriceSubmissionSerializer(submission).data)


class PriceApproveView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        try:
            submission = services.approve_price(user=request.user, submission_id=pk)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(PriceSubmissionSerializer(submission).data)


class PriceRejectView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = PriceDecisionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            submission = services.reject_price(user=request.user, submission_id=pk, **ser.validated_data)
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(PriceSubmissionSerializer(submission).data)
