
from rest_framework.permissions import BasePermission


class CustomerPermission(BasePermission):
    """Checks staff permissions for customer management."""

    required_permission = "customers.view_customer_records"

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superuser:
            return True

        if not hasattr(user, "staff_profile"):
            return False

        if user.staff_profile.status != "ACTIVE":
            return False

        required = getattr(
            view,
            "required_permission",
            self.required_permission,
        )

        return user.has_perm(required)
