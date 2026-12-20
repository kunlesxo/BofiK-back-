
from rest_framework.permissions import BasePermission


class ProductCataloguePermission(BasePermission):
    message = "You do not have permission to access the product catalogue."

    permission_by_method = {
        "GET": "view_product",
        "HEAD": "view_product",
        "OPTIONS": "view_product",
        "POST": "add_product",
        "PUT": "change_product",
        "PATCH": "change_product",
    }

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

        codename = self.permission_by_method.get(request.method)

        return bool(codename and user.has_perm(f"products.{codename}"))


class ProductCategoryPermission(BasePermission):
    message = "You do not have permission to manage product categories."

    permission_by_method = {
        "GET": "view_productcategory",
        "HEAD": "view_productcategory",
        "OPTIONS": "view_productcategory",
        "POST": "add_productcategory",
        "PUT": "change_productcategory",
        "PATCH": "change_productcategory",
    }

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

        codename = self.permission_by_method.get(request.method)

        return bool(codename and user.has_perm(f"products.{codename}"))


class BrandPermission(BasePermission):
    message = "You do not have permission to manage brands."

    permission_by_method = {
        "GET": "view_brand",
        "HEAD": "view_brand",
        "OPTIONS": "view_brand",
        "POST": "add_brand",
        "PUT": "change_brand",
        "PATCH": "change_brand",
    }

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

        codename = self.permission_by_method.get(request.method)

        return bool(codename and user.has_perm(f"products.{codename}"))
