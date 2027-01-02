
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
    "manage_staff_assignments",
    "approve_staff_assignments",
}


UNIT_CODE_PERMISSION_CODES = {
    "confirm_receipt",
    "request_stock_adjustment",
    "approve_stock_adjustment",
    "create_unit_code",
    "set_unit_price",
    "stop_unit_sales",
    "approve_unit_restart",
    "move_unit_stock",
    "report_unit_shortage",
    "view_unit_codes",
    "view_all_unit_codes",
    "create_sales_order",
    "release_sales_order",
}


PAYMENT_PERMISSION_CODES = {
    "view_payments",
    "match_payments",
    "reconcile_payments",
}


PURCHASE_PERMISSION_CODES = {
    "create_purchase_order",
    "approve_purchase_order",
    "record_goods_receipt",
    "record_supplier_invoice",
    "approve_supplier_invoice",
    "create_supplier",
    "create_purchase",
    "submit_price",
    "approve_price_submission",
    "view_purchases",
}


def get_permission_app_label(codename):
    if codename in PAYMENT_PERMISSION_CODES:
        return "payments"

    if codename in PURCHASE_PERMISSION_CODES:
        return "purchases"

    if codename in UNIT_CODE_PERMISSION_CODES:
        return "unitcodes"

    if codename in CUSTOMER_PERMISSION_CODES:
        return "customers"

    if codename in LOCATION_PERMISSION_CODES:
        return "locations"

    if codename in PRODUCT_PERMISSION_CODES:
        return "products"

    return "accounts"


ROLE_PERMISSIONS = {
    "Technology Room": [
        "view_all_locations",
        "view_product",
        "view_productcategory",
        "view_brand",
        "create_unit_code",
        "view_purchases",
        "view_all_unit_codes",
        "view_unit_codes",
    ],
    "Owner / Director": [
        "approve_purchase_order",
        "approve_supplier_invoice",
        "create_purchase_order",
        "record_supplier_invoice",
        "record_goods_receipt",
        "approve_stock_adjustment",
        "view_payments",
        "match_payments",
        "reconcile_payments",
        "create_supplier",
        "create_purchase",
        "submit_price",
        "view_purchases",
        "set_unit_price",
        "view_all_unit_codes",
        "view_unit_codes",
        "create_unit_code",
        "set_unit_price",
        "stop_unit_sales",
        "approve_unit_restart",
        "move_unit_stock",
        "report_unit_shortage",
        "create_sales_order",
        "release_sales_order",
        "manage_staff_assignments",
        "approve_staff_assignments",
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
        "add_product",
        "change_product",
        "view_productcategory",
        "add_productcategory",
        "change_productcategory",
        "view_brand",
        "add_brand",
        "change_brand",
    ],

    "General Manager": [
        "approve_purchase_order",
        "approve_supplier_invoice",
        "approve_stock_adjustment",
        "view_all_locations",
        "view_all_unit_codes",
        "view_unit_codes",
        "approve_unit_restart",
        "approve_staff_assignments",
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
        "approve_purchase_order",
        "approve_supplier_invoice",
        "view_payments",
        "match_payments",
        "reconcile_payments",
        "submit_price",
        "set_unit_price",
        "view_purchases",
        "view_all_unit_codes",
        "view_unit_codes",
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
        "view_payments",
        "reconcile_payments",
        "view_purchases",
        "view_all_unit_codes",
        "view_unit_codes",
        "view_company_dashboard",
        "view_sales",
        "view_financial_records",
        "reconcile_payments",
        "view_reports",
        "view_customer_financial_records",
    ],

    "Operations Manager": [
        "approve_price_submission",
        "view_purchases",
        "approve_stock_adjustment",
        "view_all_unit_codes",
        "view_unit_codes",
        "stop_unit_sales",
        "manage_staff_assignments",
        "approve_staff_assignments",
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
        "view_all_unit_codes",
        "view_unit_codes",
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
        "record_goods_receipt",
        "confirm_receipt",
        "request_stock_adjustment",
        "view_unit_codes",
        "move_unit_stock",
        "report_unit_shortage",
        "release_sales_order",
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
        "view_unit_codes",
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
        "view_unit_codes",
        "create_sales_order",
        "view_company_dashboard",
        "view_sales",
        "manage_sales",
        "approve_discounts",
        "view_inventory",
        "view_reports",
        "view_customer_records",
        "view_customer_purchase_history",
        "view_product",
        "view_brand",
    ],

    "Sales Officer": [
        "view_unit_codes",
        "create_sales_order",
        "view_sales",
        "manage_sales",
        "view_customer_records",
        "view_customer_purchase_history",
        "view_product",
        "view_brand",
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
        "view_all_locations",
        "create_purchase_order",
        "record_supplier_invoice",
        "create_supplier",
        "create_purchase",
        "view_purchases",
        "view_inventory",
        "view_unit_codes",
        "view_procurement",
        "manage_procurement",
        "manage_suppliers",
        "view_product",
        "view_productcategory",
        "view_brand",
    ],

    "Stock Officer": [
        "record_goods_receipt",
        "confirm_receipt",
        "request_stock_adjustment",
        "view_unit_codes",
        "move_unit_stock",
        "report_unit_shortage",
        "release_sales_order",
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
