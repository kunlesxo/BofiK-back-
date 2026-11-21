
from rest_framework.permissions import BasePermission


class CanManageStaff(BasePermission):
    message = "You do not have permission to manage Bofik staff."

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

        return user.has_perm("accounts.manage_staff")
