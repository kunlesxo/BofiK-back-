
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import Group, Permission


PRODUCT_PERMISSION_CODES = {
    "view_product",
    "add_product",
    "change_product",
    "view_productcategory",
    "add_productcategory",
    "change_productcategory",
    "view_brand",
    "add_brand",
    "change_brand",
}

CUSTOMER_PERMISSION_CODES = {
    "view_customer_records",
    "manage_customer_records",
    "view_customer_purchase_history",
    "view_customer_financial_records",
    "manage_customer_accounts",
    "manage_customer_complaints",
    "restrict_customer_accounts",
    "export_customer_records",
}

LOCATION_PERMISSION_CODES = {
    "manage_locations",
    "view_all_locations",
    "manage_branches",
    "manage_warehouses",
}


def get_permission_app_label(codename):
    if codename in CUSTOMER_PERMISSION_CODES:
        return "customers"

    if codename in LOCATION_PERMISSION_CODES:
        return "locations"

    if codename in PRODUCT_PERMISSION_CODES:
        return "products"

    return "accounts"


ROLE_PERMISSIONS = {
    "Owner / Director": [
        "view_company_dashboard",
        "manage_staff",
        "view_sales",
        "manage_sales",
        "approve_discounts",
        "view_inventory",
        "receive_stock",
        "issue_stock",
        "initiate_stock_transfers",
        "approve_stock_transfers",
        "manage_stock_counts",
        "initiate_stock_adjustments",
        "approve_stock_adjustments",
        "view_procurement",
        "manage_procurement",
        "view_financial_records",
        "manage_financial_records",
        "reconcile_payments",
        "approve_expenses",
        "approve_refunds",
        "approve_credit",
        "view_reports",
        "manage_deliveries",
        "view_assigned_deliveries",
        "update_delivery_status",
        "manage_system_settings",
        "manage_suppliers",
        "view_customer_records",
        "manage_customer_records",
        "view_customer_purchase_history",
        "view_customer_financial_records",
        "manage_customer_accounts",
        "manage_customer_complaints",
        "restrict_customer_accounts",
        "export_customer_records",
        "manage_locations",
        "view_all_locations",
        "manage_branches",
        "manage_warehouses",
        "view_product",
        "view_productcategory",
        "view_brand",
        "add_brand",
        "change_brand",
    ],

    "General Manager": [
        "view_company_dashboard",
        "manage_staff",
        "view_sales",
        "manage_sales",
        "view_inventory",
        "view_procurement",
        "view_reports",
        "manage_deliveries",
        "view_customer_records",
        "manage_customer_records",
        "view_customer_purchase_history",
        "view_customer_financial_records",
        "manage_customer_accounts",
        "manage_customer_complaints",
        "restrict_customer_accounts",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Finance Manager": [
        "view_company_dashboard",
        "view_sales",
        "view_financial_records",
        "manage_financial_records",
        "reconcile_payments",
        "approve_expenses",
        "approve_refunds",
        "approve_credit",
        "view_reports",
        "view_customer_financial_records",
    ],

    "Accountant": [
        "view_company_dashboard",
        "view_sales",
        "view_financial_records",
        "reconcile_payments",
        "view_reports",
        "view_customer_financial_records",
    ],

    "Operations Manager": [
        "view_company_dashboard",
        "view_sales",
        "view_inventory",
        "approve_stock_transfers",
        "approve_stock_adjustments",
        "view_procurement",
        "manage_deliveries",
        "view_reports",
        "view_customer_records",
        "view_customer_purchase_history",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Inventory Manager": [
        "view_company_dashboard",
        "view_inventory",
        "receive_stock",
        "issue_stock",
        "initiate_stock_transfers",
        "approve_stock_transfers",
        "manage_stock_counts",
        "initiate_stock_adjustments",
        "approve_stock_adjustments",
        "view_reports",
        "view_product",
        "add_product",
        "change_product",
        "view_productcategory",
        "add_productcategory",
        "change_productcategory",
        "view_brand",
        "add_brand",
        "change_brand",
    ],

    "Warehouse Manager": [
        "view_inventory",
        "receive_stock",
        "issue_stock",
        "initiate_stock_transfers",
        "manage_stock_counts",
        "initiate_stock_adjustments",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Branch Manager": [
        "view_company_dashboard",
        "view_sales",
        "manage_sales",
        "view_inventory",
        "receive_stock",
        "issue_stock",
        "manage_stock_counts",
        "initiate_stock_adjustments",
        "view_reports",
        "view_customer_records",
        "view_customer_purchase_history",
        "manage_customer_complaints",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Sales Manager": [
        "view_company_dashboard",
        "view_sales",
        "manage_sales",
        "approve_discounts",
        "view_inventory",
        "view_reports",
        "view_customer_records",
        "view_customer_purchase_history",
    ],

    "Sales Officer": [
        "view_sales",
        "manage_sales",
        "view_customer_records",
        "view_customer_purchase_history",
    ],

    "Customer Service Manager": [
        "view_customer_records",
        "manage_customer_records",
        "view_customer_purchase_history",
        "manage_customer_accounts",
        "manage_customer_complaints",
        "restrict_customer_accounts",
        "view_reports",
    ],

    "Customer Service Officer": [
        "view_customer_records",
        "view_customer_purchase_history",
        "manage_customer_complaints",
    ],

    "Procurement Officer": [
        "view_inventory",
        "view_procurement",
        "manage_procurement",
        "manage_suppliers",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Stock Officer": [
        "view_inventory",
        "receive_stock",
        "issue_stock",
        "manage_stock_counts",
        "initiate_stock_adjustments",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Driver / Rider": [
        "view_assigned_deliveries",
        "update_delivery_status",
    ],
}


class Command(BaseCommand):
    help = "Create or update Bofik staff roles and permissions."

    def handle(self, *args, **options):
        permission_map = {}
        missing_permissions = []

        for role_name, permission_codes in ROLE_PERMISSIONS.items():
            for codename in permission_codes:
                app_label = get_permission_app_label(codename)

                try:
                    permission = Permission.objects.select_related(
                        "content_type"
                    ).get(
                        codename=codename,
                        content_type__app_label=app_label,
                    )

                    permission_map[(app_label, codename)] = permission

                except Permission.DoesNotExist:
                    missing_permissions.append(
                        f"{app_label}.{codename} (role: {role_name})"
                    )

        if missing_permissions:
            for item in missing_permissions:
                self.stderr.write(
                    self.style.ERROR(f"Missing permission: {item}")
                )

            raise CommandError(
                "Role setup aborted. Resolve the missing permissions first."
            )

        for role_name, permission_codes in ROLE_PERMISSIONS.items():
            group, created = Group.objects.get_or_create(
                name=role_name
            )

            resolved_permissions = []

            for codename in permission_codes:
                app_label = get_permission_app_label(codename)

                resolved_permissions.append(
                    permission_map[(app_label, codename)]
                )

            group.permissions.set(resolved_permissions)

            action = "Created" if created else "Updated"

            self.stdout.write(
                self.style.SUCCESS(
                    f"{action}: {role_name} "
                    f"({len(resolved_permissions)} permissions)"
                )
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Bofik staff roles updated successfully."
            )
        )
