from decimal import Decimal

from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import override_settings
from rest_framework.test import APIClient

from apps.payments.models import Payment

from . import services
from .models import SalesOrder
from .serializers import UnitCodeRecordSerializer
from .test_unit_codes import UnitCodeBase

DEV_CODE = "200110"


@override_settings(SALES_CONFIRM_DEV_CODE=DEV_CODE)
class DevSalesConfirmationTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.code = self.create_code(quantity=100)
        self.sale = self.order_unpaid(self.code, 10)

    def confirm(self, code=DEV_CODE, user=None):
        return services.confirm_sales_payment(
            user=user or self.sales_a,
            reference=self.sale.reference,
            confirmation_code=code,
        )

    def test_correct_code_marks_the_sale_paid_and_records_a_matched_payment(self):
        self.confirm()
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.PAID)
        self.assertEqual(self.sale.amount_paid, self.sale.total_amount)
        self.assertIsNotNone(self.sale.paid_at)

        payment = Payment.objects.get(order=self.sale)
        self.assertEqual(payment.status, Payment.Status.MATCHED)
        self.assertEqual(payment.amount, self.sale.total_amount)
        self.assertEqual(payment.matched_by, self.sales_a)
        self.assertTrue(payment.provider_reference.startswith(f"DEV-{self.sale.reference}-"))

    def test_goods_can_be_released_after_dev_confirmation(self):
        self.confirm()
        services.release_sales_order(user=self.stock_a, reference=self.sale.reference)
        self.sale.refresh_from_db()
        self.code.refresh_from_db()
        self.assertEqual(self.sale.status, SalesOrder.Status.RELEASED)
        self.assertEqual(self.code.quantity_remaining, 90)

    def test_unit_code_record_lists_the_successful_transaction(self):
        self.assertEqual(UnitCodeRecordSerializer(self.code).data["transactions"], [])

        self.confirm()
        transactions = UnitCodeRecordSerializer(self.code).data["transactions"]
        self.assertEqual(len(transactions), 1)
        self.assertEqual(transactions[0]["order"], self.sale.reference)
        self.assertEqual(transactions[0]["source"], "dev_confirmation")
        self.assertEqual(Decimal(transactions[0]["amount"]), self.sale.total_amount)

    def test_wrong_code_is_rejected_and_nothing_is_recorded(self):
        with self.assertRaises(ValidationError):
            self.confirm(code="000000")
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.UNPAID)
        self.assertFalse(Payment.objects.filter(order=self.sale).exists())

    def test_five_wrong_codes_pause_the_step_even_for_the_right_code(self):
        for _ in range(5):
            with self.assertRaises(ValidationError):
                self.confirm(code="000000")
        with self.assertRaises(ValidationError) as paused:
            self.confirm()
        self.assertIn("Too many wrong codes", str(paused.exception))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.UNPAID)
        self.assertFalse(Payment.objects.filter(order=self.sale).exists())

    def test_a_correct_code_clears_the_wrong_code_count(self):
        for _ in range(3):
            with self.assertRaises(ValidationError):
                self.confirm(code="000000")
        self.confirm()
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.PAID)

        # The count started again from zero, so four more wrong codes do not pause it.
        other = self.order_unpaid(self.create_code(quantity=10), 1)
        for _ in range(4):
            with self.assertRaises(ValidationError):
                services.confirm_sales_payment(
                    user=self.sales_a, reference=other.reference, confirmation_code="000000",
                )
        services.confirm_sales_payment(
            user=self.sales_a, reference=other.reference, confirmation_code=DEV_CODE,
        )
        other.refresh_from_db()
        self.assertEqual(other.payment_status, SalesOrder.PaymentStatus.PAID)

    def test_confirming_twice_records_only_one_payment(self):
        self.confirm()
        self.confirm()
        self.assertEqual(Payment.objects.filter(order=self.sale).count(), 1)

    def test_user_without_sales_permission_cannot_confirm(self):
        with self.assertRaises(PermissionDenied):
            self.confirm(user=self.finance_user)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.UNPAID)

    @override_settings(SALES_CONFIRM_DEV_CODE="")
    def test_confirmation_is_switched_off_when_no_code_is_configured(self):
        with self.assertRaises(PermissionDenied):
            self.confirm()
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.payment_status, SalesOrder.PaymentStatus.UNPAID)

    def test_api_confirms_with_the_dev_code(self):
        client = APIClient()
        client.force_authenticate(user=self.sales_a)
        response = client.post(
            f"/api/v1/unitcodes/sales-orders/{self.sale.reference}/confirm-payment/",
            {"confirmation_code": DEV_CODE},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["payment_status"], "PAID")

    def test_api_returns_400_for_a_wrong_code(self):
        client = APIClient()
        client.force_authenticate(user=self.sales_a)
        response = client.post(
            f"/api/v1/unitcodes/sales-orders/{self.sale.reference}/confirm-payment/",
            {"confirmation_code": "123456"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("confirmation_code", response.data["detail"])
