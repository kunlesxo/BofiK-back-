from django.core.exceptions import (
    PermissionDenied as DjangoPermissionDenied,
    ValidationError as DjangoValidationError,
)
from django.shortcuts import get_object_or_404

from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import extend_schema, inline_serializer

from apps.accounts.models import StaffProfile
from apps.locations.access import get_accessible_locations
from apps.locations.models import OrganizationalLocation
from apps.locations.services import (
    create_location,
    update_location,
    deactivate_location,
)

from .serializers import (
    LocationSerializer,
    LocationWriteSerializer,
)


LocationErrorSerializer = inline_serializer(
    name="LocationErrorResponse",
    fields={
        "detail": serializers.CharField(required=False),
    },
)


class ActiveStaffPermission(BasePermission):
    """
    Permit authenticated active staff and superusers.
    Location visibility is filtered separately by assignments.
    """

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superuser:
            return True

        try:
            staff = user.staff_profile
        except StaffProfile.DoesNotExist:
            return False

        return staff.status == "ACTIVE"


def _handle_service_error(error):
    if isinstance(error, DjangoPermissionDenied):
        raise PermissionDenied(str(error))

    if isinstance(error, DjangoValidationError):
        if hasattr(error, "message_dict"):
            detail = {
                key: list(messages)
                for key, messages in error.message_dict.items()
            }
        else:
            detail = error.messages

        raise serializers.ValidationError(detail)


def _accessible_locations(user):
    return (
        get_accessible_locations(user)
        .select_related(
            "parent",
            "manager__user",
            "created_by",
        )
    )


class LocationListCreateView(APIView):
    permission_classes = [ActiveStaffPermission]

    @extend_schema(
        operation_id="locations_list",
        responses={
            200: LocationSerializer(many=True),
        },
    )
    def get(self, request):
        locations = _accessible_locations(request.user)

        return Response(
            LocationSerializer(locations, many=True).data
        )

    @extend_schema(
        operation_id="locations_create",
        request=LocationWriteSerializer,
        responses={
            201: LocationSerializer,
            400: LocationErrorSerializer,
            403: LocationErrorSerializer,
        },
    )
    def post(self, request):
        input_serializer = LocationWriteSerializer(
            data=request.data,
        )
        input_serializer.is_valid(raise_exception=True)

        data = input_serializer.validated_data

        # A staff member may only create a child under a location
        # they are allowed to access.
        parent_id = data.get("parent_id")

        if parent_id is not None:
            parent_is_accessible = _accessible_locations(
                request.user
            ).filter(pk=parent_id).exists()

            if not parent_is_accessible:
                raise PermissionDenied(
                    "You cannot create a location under an inaccessible parent."
                )

        try:
            location = create_location(
                user=request.user,
                **data,
            )
        except (DjangoPermissionDenied, DjangoValidationError) as error:
            _handle_service_error(error)

        return Response(
            LocationSerializer(location).data,
            status=status.HTTP_201_CREATED,
        )


class LocationDetailView(APIView):
    permission_classes = [ActiveStaffPermission]

    def get_object(self, request, pk):
        return get_object_or_404(
            _accessible_locations(request.user),
            pk=pk,
        )

    @extend_schema(
        operation_id="locations_detail",
        responses={
            200: LocationSerializer,
            404: LocationErrorSerializer,
        },
    )
    def get(self, request, pk):
        location = self.get_object(request, pk)

        return Response(LocationSerializer(location).data)

    @extend_schema(
        operation_id="locations_update",
        request=LocationWriteSerializer,
        responses={
            200: LocationSerializer,
            400: LocationErrorSerializer,
            403: LocationErrorSerializer,
            404: LocationErrorSerializer,
        },
    )
    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    @extend_schema(
        operation_id="locations_partial_update",
        request=LocationWriteSerializer,
        responses={
            200: LocationSerializer,
            400: LocationErrorSerializer,
            403: LocationErrorSerializer,
            404: LocationErrorSerializer,
        },
    )
    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk, partial):
        location = self.get_object(request, pk)

        input_serializer = LocationWriteSerializer(
            data=request.data,
            partial=partial,
        )
        input_serializer.is_valid(raise_exception=True)

        changes = input_serializer.validated_data

        # Prevent moving a location under a parent the user
        # cannot access.
        parent_id = changes.get("parent_id")

        if parent_id is not None:
            parent_is_accessible = _accessible_locations(
                request.user
            ).filter(pk=parent_id).exists()

            if not parent_is_accessible:
                raise PermissionDenied(
                    "You cannot move this location under an inaccessible parent."
                )

        try:
            updated_location = update_location(
                user=request.user,
                location_id=location.id,
                **changes,
            )
        except (DjangoPermissionDenied, DjangoValidationError) as error:
            _handle_service_error(error)

        return Response(
            LocationSerializer(updated_location).data
        )


class LocationDeactivateView(APIView):
    permission_classes = [ActiveStaffPermission]

    @extend_schema(
        operation_id="locations_deactivate",
        request=None,
        responses={
            200: LocationSerializer,
            400: LocationErrorSerializer,
            403: LocationErrorSerializer,
            404: LocationErrorSerializer,
        },
    )
    def post(self, request, pk):
        location = get_object_or_404(
            _accessible_locations(request.user),
            pk=pk,
        )

        try:
            deactivated_location = deactivate_location(
                user=request.user,
                location_id=location.id,
            )
        except (DjangoPermissionDenied, DjangoValidationError) as error:
            _handle_service_error(error)

        return Response(
            LocationSerializer(deactivated_location).data,
            status=status.HTTP_200_OK,
        )
