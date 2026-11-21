from rest_framework.permissions import BasePermission

from apps.locations.access import (
    get_active_staff,
    user_has_staff_permission,
    user_can_access_location,
)


class IsActiveInventoryStaff(BasePermission):
    """
    Only authenticated users with an active staff profile
    may access inventory operations.
    """

    message = "An active staff profile is required."

    def has_permission(self, request, view):
        return get_active_staff(request.user) is not None


class HasInventoryPermission(BasePermission):
    """
    Checks the Django permission required by an inventory endpoint.

    Views must define:
        required_permission = "view_inventory"
    """

    message = "You do not have permission to perform this inventory operation."

    def has_permission(self, request, view):
        permission = getattr(view, "required_permission", None)

        if not permission:
            return False

        return user_has_staff_permission(request.user, permission)


class HasInventoryLocationAccess(BasePermission):
    """
    Checks whether the staff member can operate at the
    location involved in the requested inventory operation.

    Views must define:
        location_kwarg = "location_id"

    The location can also be supplied through the view's
    get_operation_location() method.
    """

    message = "You do not have operational access to this location."

    def has_permission(self, request, view):
        get_location = getattr(view, "get_operation_location", None)

        if callable(get_location):
            location = get_location()
        else:
            location_kwarg = getattr(
                view,
                "location_kwarg",
                "location_id",
            )
            location_id = view.kwargs.get(location_kwarg)

            if not location_id:
                return False

            from apps.locations.models import OrganizationalLocation

            try:
                location = OrganizationalLocation.objects.get(
                    pk=location_id
                )
            except OrganizationalLocation.DoesNotExist:
                return False

        if location is None:
            return False

        return user_can_access_location(
            request.user,
            location,
            allow_global_view=False,
        )


class CanOperateInventoryLocation(BasePermission):
    """
    Combined permission for inventory operations.

    Requires:
    - Active staff profile
    - Required Django permission
    - Operational access to the relevant location
    """

    message = "You are not authorized to perform this inventory operation."

    def has_permission(self, request, view):
        if get_active_staff(request.user) is None:
            return False

        permission = getattr(view, "required_permission", None)

        if not permission:
            return False

        if not user_has_staff_permission(request.user, permission):
            return False

        get_location = getattr(view, "get_operation_location", None)

        if not callable(get_location):
            return False

        location = get_location()

        if location is None:
            return False

        return user_can_access_location(
            request.user,
            location,
            allow_global_view=False,
        )
