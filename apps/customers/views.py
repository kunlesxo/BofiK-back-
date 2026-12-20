
from django.db import transaction
from django.shortcuts import get_object_or_404

from drf_spectacular.utils import extend_schema, inline_serializer

from rest_framework import generics, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import CustomerProfile

from .models import (
    CustomerNote,
    CustomerRestriction,
)

from .serializers import (
    CustomerManagementSerializer,
    CustomerNoteSerializer,
    CustomerRestrictionSerializer,
)

from .permissions import CustomerPermission
from .filters import filter_customers

from .services import (
    restrict_customer,
    revoke_customer_restriction,
)


# ============================================================
# CUSTOMER API RESPONSE SCHEMAS
# ============================================================

CustomerErrorSerializer = inline_serializer(
    name="CustomerErrorResponse",
    fields={
        "detail": serializers.CharField(),
    },
)


# ============================================================
# CUSTOMER LIST
# ============================================================

class CustomerListView(generics.ListAPIView):
    serializer_class = CustomerManagementSerializer
    permission_classes = [CustomerPermission]
    required_permission = "customers.view_customer_records"

    @extend_schema(
        operation_id="customers_list",
        responses={
            200: CustomerManagementSerializer(many=True),
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        queryset = (
            CustomerProfile.objects
            .select_related("user")
            .prefetch_related("channels")
        )

        return filter_customers(
            queryset,
            self.request.query_params,
        )


# ============================================================
# CUSTOMER DETAILS
# ============================================================

class CustomerDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = CustomerManagementSerializer
    permission_classes = [CustomerPermission]
    required_permission = "customers.manage_customer_records"

    queryset = (
        CustomerProfile.objects
        .select_related("user")
        .prefetch_related("channels")
    )

    @extend_schema(
        operation_id="customers_detail",
        responses={
            200: CustomerManagementSerializer,
            404: CustomerErrorSerializer,
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="customers_update",
        request=CustomerManagementSerializer,
        responses={
            200: CustomerManagementSerializer,
            400: CustomerErrorSerializer,
            404: CustomerErrorSerializer,
        },
    )
    def put(self, request, *args, **kwargs):
        return super().put(request, *args, **kwargs)

    @extend_schema(
        operation_id="customers_partial_update",
        request=CustomerManagementSerializer,
        responses={
            200: CustomerManagementSerializer,
            400: CustomerErrorSerializer,
            404: CustomerErrorSerializer,
        },
    )
    def patch(self, request, *args, **kwargs):
        return super().patch(request, *args, **kwargs)


# ============================================================
# CUSTOMER NOTES
# ============================================================

class CustomerNotesView(APIView):
    permission_classes = [CustomerPermission]
    required_permission = "customers.manage_customer_complaints"

    @extend_schema(
        operation_id="customers_notes_list",
        responses={
            200: CustomerNoteSerializer(many=True),
            404: CustomerErrorSerializer,
        },
    )
    def get(self, request, customer_id):
        customer = get_object_or_404(
            CustomerProfile,
            pk=customer_id,
        )

        notes = (
            CustomerNote.objects
            .filter(customer=customer)
            .select_related("created_by")
        )

        serializer = CustomerNoteSerializer(
            notes,
            many=True,
        )

        return Response(serializer.data)

    @extend_schema(
        operation_id="customers_notes_create",
        request=CustomerNoteSerializer,
        responses={
            201: CustomerNoteSerializer,
            400: CustomerErrorSerializer,
            404: CustomerErrorSerializer,
        },
    )
    def post(self, request, customer_id):
        customer = get_object_or_404(
            CustomerProfile,
            pk=customer_id,
        )

        serializer = CustomerNoteSerializer(
            data=request.data,
        )

        serializer.is_valid(raise_exception=True)

        note = serializer.save(
            customer=customer,
            created_by=request.user,
        )

        return Response(
            CustomerNoteSerializer(note).data,
            status=status.HTTP_201_CREATED,
        )


# ============================================================
# CUSTOMER RESTRICTIONS
# ============================================================

class CustomerRestrictionView(APIView):
    permission_classes = [CustomerPermission]
    required_permission = "customers.restrict_customer_accounts"

    @extend_schema(
        operation_id="customers_restrictions_list",
        responses={
            200: CustomerRestrictionSerializer(many=True),
            404: CustomerErrorSerializer,
        },
    )
    def get(self, request, customer_id):
        customer = get_object_or_404(
            CustomerProfile,
            pk=customer_id,
        )

        restrictions = (
            CustomerRestriction.objects
            .filter(customer=customer)
            .select_related("created_by", "revoked_by")
        )

        serializer = CustomerRestrictionSerializer(
            restrictions,
            many=True,
        )

        return Response(serializer.data)

    @extend_schema(
        operation_id="customers_restrictions_create",
        request=CustomerRestrictionSerializer,
        responses={
            201: CustomerRestrictionSerializer,
            400: CustomerErrorSerializer,
            404: CustomerErrorSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, customer_id):
        customer = get_object_or_404(
            CustomerProfile,
            pk=customer_id,
        )

        serializer = CustomerRestrictionSerializer(
            data=request.data,
        )

        serializer.is_valid(raise_exception=True)

        try:
            restriction = restrict_customer(
                customer=customer,
                restriction_type=serializer.validated_data[
                    "restriction_type"
                ],
                reason=serializer.validated_data["reason"],
                staff_user=request.user,
            )

        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            CustomerRestrictionSerializer(restriction).data,
            status=status.HTTP_201_CREATED,
        )


# ============================================================
# REVOKE CUSTOMER RESTRICTION
# ============================================================
class CustomerRestrictionRevokeView(APIView):
    permission_classes = [CustomerPermission]
    required_permission = "customers.restrict_customer_accounts"

    @extend_schema(
        operation_id="customers_restrictions_revoke",
        request=None,
        responses={
            200: CustomerRestrictionSerializer,
            400: CustomerErrorSerializer,
            404: CustomerErrorSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, restriction_id):
        restriction = get_object_or_404(
            CustomerRestriction,
            pk=restriction_id,
        )

        try:
            revoke_customer_restriction(
                restriction,
                request.user,
            )

        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        restriction.refresh_from_db()

        return Response(
            CustomerRestrictionSerializer(restriction).data,
            status=status.HTTP_200_OK,
        )