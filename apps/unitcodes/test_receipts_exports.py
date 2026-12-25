import io
from datetime import timedelta

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from .exports import build_daily_workbook
from .models import SalesOrder
from .receipts import receipt_pdf
from .test_unit_codes import UnitCodeBase

EXPORT_URL = "/api/v1/unitcodes/reports/daily-sales-export/"


def receipt_url(reference):
    return f"/api/v1/unitcodes/sales-orders/{reference}/receipt/"


class ReceiptTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.code = self.create_code(quantity=100, price="1000.00")

    def test_an_unpaid_order_gives_a_pdf_invoice(self):
        order = self.order_unpaid(self.code, 2)
        self.assertTrue(receipt_pdf(order).startswith(b"%PDF"))

    def test_a_paid_order_gives_a_pdf_receipt(self):
        order = self.order(self.code, 2)
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.PAID)
        self.assertTrue(receipt_pdf(order).startswith(b"%PDF"))

    def test_the_branch_that_made_the_sale_can_open_its_receipt(self):
        order = self.order_unpaid(self.code, 2)
        self.client.force_authenticate(user=self.sales_a)
        response = self.client.get(receipt_url(order.reference))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_another_branch_cannot_open_the_receipt(self):
        order = self.order_unpaid(self.code, 2)
        self.client.force_authenticate(user=self.stock_b)
        response = self.client.get(receipt_url(order.reference))
        self.assertEqual(response.status_code, 404)

    def test_orders_can_be_found_by_reference_regardless_of_case(self):
        order = self.order_unpaid(self.code, 2)
        self.order_unpaid(self.code, 1)
        self.client.force_authenticate(user=self.sales_a)
        response = self.client.get("/api/v1/unitcodes/sales-orders/", {"reference": order.reference.lower()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["reference"] for row in response.json()], [order.reference])


class DailyExportTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.code = self.create_code(quantity=100, price="1000.00")

    def test_a_stock_officer_cannot_download_the_company_export(self):
        self.client.force_authenticate(user=self.stock_a)
        response = self.client.get(EXPORT_URL)
        self.assertEqual(response.status_code, 403)

    def test_the_export_has_the_expected_sheets_and_is_protected(self):
        self.order(self.code, 3)
        self.client.force_authenticate(user=self.gm_user)
        response = self.client.get(EXPORT_URL)
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])

        workbook = load_workbook(io.BytesIO(response.content))
        self.assertEqual(workbook.sheetnames, ["Summary", "Sales copy", "Units sold", "Products", "Remittance"])
        for sheet in workbook.worksheets:
            self.assertTrue(sheet.protection.sheet, sheet.title)
        self.assertFalse(workbook["Remittance"]["D2"].protection.locked)

    def test_the_export_counts_orders_paid_that_day(self):
        order = self.order(self.code, 3)
        self.order_unpaid(self.code, 2)
        workbook = load_workbook(io.BytesIO(build_daily_workbook(timezone.localdate())))

        self.assertEqual(workbook["Summary"]["B5"].value, 1)  # Successful orders
        self.assertEqual(workbook["Summary"]["B6"].value, 3)  # Units sold
        self.assertEqual(workbook["Sales copy"]["A2"].value, order.reference)
        self.assertEqual(workbook["Units sold"]["D2"].value, 3)

    def test_a_sale_paid_on_another_day_is_left_out(self):
        order = self.order(self.code, 2)
        SalesOrder.objects.filter(pk=order.pk).update(paid_at=timezone.now() - timedelta(days=1))
        workbook = load_workbook(io.BytesIO(build_daily_workbook(timezone.localdate())))
        self.assertEqual(workbook["Summary"]["B5"].value, 0)

    def test_a_day_with_no_sales_still_builds_a_workbook(self):
        workbook = load_workbook(io.BytesIO(build_daily_workbook(timezone.localdate() - timedelta(days=30))))
        self.assertEqual(workbook["Summary"]["B5"].value, 0)
        self.assertEqual(workbook["Sales copy"]["A1"].value, "No successful sales on this day.")


class ReceiptEmailTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.code = self.create_code(quantity=100, price="1000.00")

    @override_settings(COMPANY_SALES_EMAIL="sales@bofik.test")
    def test_paying_in_full_emails_the_receipt_to_the_sales_mailbox(self):
        order = self.order_unpaid(self.code, 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.pay_in_full(order)

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["sales@bofik.test"])
        name, content, mime = message.attachments[0]
        self.assertEqual(name, f"receipt-{order.reference}.pdf")
        self.assertTrue(content.startswith(b"%PDF"))

    @override_settings(COMPANY_SALES_EMAIL="sales@bofik.test")
    def test_a_part_payment_sends_no_receipt(self):
        order = self.order_unpaid(self.code, 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.pay_in_full(order, amount="1.00")
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(COMPANY_SALES_EMAIL="sales@bofik.test")
    def test_the_receipt_is_sent_once_even_if_more_money_arrives(self):
        order = self.order_unpaid(self.code, 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.pay_in_full(order)
        with self.captureOnCommitCallbacks(execute=True):
            self.pay_in_full(order, amount="1.00")
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(COMPANY_SALES_EMAIL="")
    def test_nothing_is_emailed_until_the_sales_mailbox_is_set(self):
        order = self.order_unpaid(self.code, 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.pay_in_full(order)
        self.assertEqual(len(mail.outbox), 0)


class DailyExportCommandTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.code = self.create_code(quantity=100, price="1000.00")

    @override_settings(COMPANY_SALES_EMAIL="sales@bofik.test")
    def test_the_daily_command_emails_the_export_as_a_workbook(self):
        self.order(self.code, 2)
        mail.outbox = []
        call_command("send_daily_sales_export")

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["sales@bofik.test"])
        name, content, mime = message.attachments[0]
        self.assertTrue(name.endswith(".xlsx"))
        self.assertEqual(load_workbook(io.BytesIO(content)).sheetnames[0], "Summary")

    @override_settings(COMPANY_SALES_EMAIL="")
    def test_the_daily_command_refuses_to_run_without_a_mailbox(self):
        with self.assertRaises(CommandError):
            call_command("send_daily_sales_export")
