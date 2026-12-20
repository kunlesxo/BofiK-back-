import json

from django.core.exceptions import (
    ObjectDoesNotExist,
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.access import user_has_staff_permission
from apps.locations.views import ActiveStaffPermission

from . import services
from .models import Payment, ReconciliationRun
from .serializers import (
    ManualMatchSerializer,
    PaymentSerializer,
    ReconcileInputSerializer,
    ReconciliationSerializer,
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


class BankWebhookView(APIView):
    """Called by the bank. Authenticated by an HMAC signature over the raw body, not by login."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not services.verify_signature(request.body, request.headers.get("X-Bofik-Signature", "")):
            return Response({"detail": "Invalid signature."}, status=status.HTTP_403_FORBIDDEN)
        try:
            event = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            return Response({"detail": "Body must be JSON."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            result = services.process_bank_event(event)
        except DjangoValidationError as exc:
            return _error(exc)
        return Response(result)


class UnmatchedPaymentsView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not (request.user.is_superuser or user_has_staff_permission(request.user, "payments.view_payments")):
            return Response({"detail": "You do not have permission to view payments."}, status=403)
        qs = Payment.objects.filter(status=Payment.Status.UNMATCHED)
        return Response(PaymentSerializer(qs, many=True).data)


class ManualMatchView(APIView):
    permission_classes = [ActiveStaffPermission]

    def post(self, request, pk):
        ser = ManualMatchSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            payment = services.match_payment(
                user=request.user, payment_id=pk,
                sales_order_reference=ser.validated_data["sales_order_reference"],
            )
        except (DjangoPermissionDenied, DjangoValidationError, ObjectDoesNotExist) as exc:
            return _error(exc)
        return Response(PaymentSerializer(payment).data)


class ReconciliationView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get(self, request):
        if not (request.user.is_superuser or user_has_staff_permission(request.user, "payments.reconcile_payments")):
            return Response({"detail": "You do not have permission to view reconciliations."}, status=403)
        return Response(ReconciliationSerializer(ReconciliationRun.objects.all(), many=True).data)

    def post(self, request):
        ser = ReconcileInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            run = services.reconcile(
                user=request.user,
                run_date=ser.validated_data["run_date"],
                statement_lines=ser.validated_data["lines"],
            )
        except (DjangoPermissionDenied, DjangoValidationError) as exc:
            return _error(exc)
        return Response(ReconciliationSerializer(run).data, status=status.HTTP_201_CREATED)
