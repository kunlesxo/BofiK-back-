import hashlib
import hmac
import json
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment
from apps.products.models import Brand, Product, UnitOfMeasure
from apps.purchases import services as purchase_services
from apps.purchases.models import Purchase, Supplier
from apps.unitcodes import services as unit_services
from apps.unitcodes.models import SalesOrder

from . import services
from .models import Payment, ReconciliationRun, VirtualAccount

SECRET = "test-webhook-secret"


def sign(body: bytes) -> str:
    return hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


@override_settings(PAYMENT_WEBHOOK_SECRET=SECRET, PAYMENT_PROVIDER="sandbox")
class PaymentBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles")

    def setUp(self):
        self.today = timezone.localdate()
        self.unit, _ = UnitOfMeasure.objects.get_or_create(code="BAG", defaults={"name": "Bag"})
        self.tech = self.make_staff("tech@bofik.com", "Technology Room", "T1")[0]
        self.finance = self.make_staff("finance@bofik.com", "Finance Manager", "F1")[0]
        self.ops = self.make_staff("ops@bofik.com", "Operations Manager", "O1")[0]
        self.procure = self.make_staff("procure@bofik.com", "Procurement Officer", "P1")[0]
        self.sales, sales_profile = self.make_staff("sales@bofik.com", "Sales Officer", "R1")
        self.stock, stock_profile = self.make_staff("stock@bofik.com", "Stock Officer", "S1")
        self.branch = self.make_branch("EGB", "Egbada")
        self.assign(self.sales, sales_profile)
        self.assign(self.stock, stock_profile)
        self.supplier = Supplier.objects.create(code="DNG", name="Dangote")
        self.semo = self.make_code("Golden Penny Semovita 5kg", "1000.00", 300)
        self.sugar = self.make_code("Dangote Sugar 50kg", "50000.00", 10)
        self.client = APIClient()

    def make_staff(self, email, group_name, number):
        from django.contrib.auth.models import Group
        user = User.objects.create_user(email=email, password="TestPassword123!")
        StaffProfile.objects.create(user=user, employee_number=number, department="Test",
                                    job_title=group_name, date_joined=self.today)
        user.groups.add(Group.objects.get(name=group_name))
        return user, user.staff_profile

    def make_branch(self, code, name):
        return OrganizationalLocation.objects.create(
            code=code, name=name, location_type=OrganizationalLocation.LocationType.BRANCH,
            status=OrganizationalLocation.Status.ACTIVE, address="x", city="Lagos",
            state="Lagos", country="Nigeria", created_by=self.tech,
        )

    def assign(self, user, profile):
        StaffLocationAssignment.objects.create(
            staff=profile, location=self.branch,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE, start_date=self.today,
            assigned_by=user, approved_by=user, approved_at=timezone.now(),
        )

    def make_code(self, name, price, quantity, location=None):
        brand, _ = Brand.objects.get_or_create(code=name[:4].upper(), defaults={"name": name, "created_by": self.tech})
        product = Product.objects.create(
            sku=name[:10].upper().replace(" ", "-") + str(Product.objects.count()),
            name=name, brand=brand, base_unit=self.unit,
            wholesale_price=Decimal("1.00"), retail_price=Decimal("2.00"), created_by=self.tech,
        )
        purchase = Purchase.objects.create(
            reference=f"PO-{product.sku}", supplier=self.supplier, product=product,
            unit_of_measure=self.unit, quantity=quantity, total_cost=Decimal("1000000.00"),
            purchase_date=self.today, recorded_by=self.procure,
        )
        submission = purchase_services.submit_price(
            user=self.finance, purchase_id=purchase.pk, selling_price=price,
            retail_price=price, wholesale_price=price,
        )
        submission = purchase_services.approve_price(user=self.ops, submission_id=submission.pk)
        code = unit_services.create_unit_code(
            user=self.tech, purchase_id=purchase.pk, price_submission_id=submission.pk,
            location_id=(location or self.branch).pk, quantity=quantity,
        )
        if location is None:
            unit_services.confirm_receipt(user=self.stock, unit_code_id=code.pk, counted_quantity=quantity, driver_number="DRV-1", plate_number="ABC-123")
            code.refresh_from_db()
        return code

    def checkout(self, lines):
        cart = unit_services.open_cart(user=self.sales, location_id=self.branch.pk, customer_name="Mama Chidi")
        for code, qty in lines:
            unit_services.add_to_cart(user=self.sales, cart_id=cart.pk, product_id=code.product_id, quantity=qty)
        return unit_services.checkout_cart(user=self.sales, cart_id=cart.pk)

    def credit(self, order, amount=None, reference=None):
        account = VirtualAccount.objects.get(order=order)
        return services.process_bank_event({
            "type": "credit",
            "provider_reference": reference or f"BANK-{order.reference}-{Payment.objects.count()}",
            "account_number": account.account_number,
            "amount": str(amount or order.total_amount),
        })

    def post_event(self, event, signature=None):
        body = json.dumps(event).encode()
        return self.client.post(
            "/api/v1/payments/webhooks/bank/", data=body, content_type="application/json",
            HTTP_X_BOFIK_SIGNATURE=signature if signature is not None else sign(body),
        )


class CheckoutAndAccountTests(PaymentBase):
    def test_checkout_builds_one_order_with_every_product_and_its_own_account(self):
        order = self.checkout([(self.semo, 10), (self.sugar, 2)])
        self.assertEqual(order.lines.count(), 2)
        self.assertEqual(order.total_amount, Decimal("110000.00"))
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.UNPAID)
        self.assertTrue(VirtualAccount.objects.filter(order=order, status="ACTIVE").exists())

    def test_checkout_uses_the_price_at_checkout_time(self):
        cart = unit_services.open_cart(user=self.sales, location_id=self.branch.pk, customer_name="A")
        unit_services.add_to_cart(user=self.sales, cart_id=cart.pk, product_id=self.semo.product_id, quantity=5)
        self.semo.price = Decimal("1200.00")
        self.semo.save()
        order = unit_services.checkout_cart(user=self.sales, cart_id=cart.pk)
        self.assertEqual(order.lines.get().unit_price, Decimal("1200.00"))

    def test_cart_refuses_a_code_from_another_branch(self):
        other = self.make_branch("ABL", "Abulegba")
        far = self.make_code("Other Semovita", "1000.00", 5, location=other)
        cart = unit_services.open_cart(user=self.sales, location_id=self.branch.pk, customer_name="A")
        with self.assertRaises(ValidationError):
            unit_services.add_to_cart(user=self.sales, cart_id=cart.pk, product_id=far.product_id, quantity=1)

    def test_checked_out_cart_cannot_be_checked_out_again(self):
        cart = unit_services.open_cart(user=self.sales, location_id=self.branch.pk, customer_name="A")
        unit_services.add_to_cart(user=self.sales, cart_id=cart.pk, product_id=self.semo.product_id, quantity=1)
        unit_services.checkout_cart(user=self.sales, cart_id=cart.pk)
        with self.assertRaises(ValidationError):
            unit_services.checkout_cart(user=self.sales, cart_id=cart.pk)


class BankWebhookTests(PaymentBase):
    def test_signed_credit_pays_the_order_and_releases_goods(self):
        order = self.checkout([(self.semo, 10)])
        response = self.post_event({
            "type": "credit", "provider_reference": "BANK-1",
            "account_number": VirtualAccount.objects.get(order=order).account_number,
            "amount": str(order.total_amount),
        })
        self.assertEqual(response.status_code, 200, response.content)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.PAID)
        unit_services.release_sales_order(user=self.stock, reference=order.reference)
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.RELEASED)

    def test_bad_or_missing_signature_is_refused(self):
        order = self.checkout([(self.semo, 1)])
        event = {"type": "credit", "provider_reference": "BANK-X",
                 "account_number": VirtualAccount.objects.get(order=order).account_number, "amount": "1000"}
        self.assertEqual(self.post_event(event, signature="deadbeef").status_code, 403)
        self.assertEqual(self.post_event(event, signature="").status_code, 403)
        self.assertFalse(Payment.objects.exists())

    @override_settings(PAYMENT_WEBHOOK_SECRET="")
    def test_webhooks_are_rejected_when_no_secret_is_configured(self):
        order = self.checkout([(self.semo, 1)])
        event = {"type": "credit", "provider_reference": "BANK-Y",
                 "account_number": VirtualAccount.objects.get(order=order).account_number, "amount": "1000"}
        self.assertEqual(self.post_event(event, signature=sign(json.dumps(event).encode())).status_code, 403)

    def test_duplicate_bank_message_is_not_counted_twice(self):
        order = self.checkout([(self.semo, 10)])
        first = self.credit(order, amount="1000.00", reference="DUP-1")
        second = self.credit(order, amount="1000.00", reference="DUP-1")
        self.assertEqual(first["result"], "matched")
        self.assertEqual(second["result"], "duplicate")
        order.refresh_from_db()
        self.assertEqual(order.amount_paid, Decimal("1000.00"))


class PaymentStatusTests(PaymentBase):
    def test_underpayment_is_part_paid_and_release_is_blocked(self):
        order = self.checkout([(self.semo, 10)])
        self.credit(order, amount="5000.00")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.PARTIAL)
        with self.assertRaises(ValidationError):
            unit_services.release_sales_order(user=self.stock, reference=order.reference)

    def test_overpayment_is_paid_and_the_extra_is_shown(self):
        order = self.checkout([(self.semo, 1)])
        self.credit(order, amount="1500.00")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.PAID)
        self.client.force_authenticate(user=self.finance)
        listed = self.client.get("/api/v1/unitcodes/sales-orders/").json()
        self.assertEqual(listed[0]["overpaid"], "500.00")

    def test_paid_order_cannot_be_cancelled_here(self):
        order = self.checkout([(self.semo, 3)])
        self.credit(order)
        with self.assertRaises(ValidationError):
            unit_services.cancel_sales_order(user=self.sales, reference=order.reference, reason="Changed mind")

    def test_reversal_after_release_is_recorded_and_order_is_flagged(self):
        order = self.checkout([(self.semo, 4)])
        self.credit(order, reference="PAY-R1")
        unit_services.release_sales_order(user=self.stock, reference=order.reference)
        result = services.process_bank_event({"type": "reversal", "provider_reference": "REV-1",
                                              "original_provider_reference": "PAY-R1"})
        self.assertEqual(result["result"], "reversed")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.UNPAID)
        self.assertEqual(order.amount_paid, Decimal("0.00"))
        self.assertEqual(Payment.objects.get(provider_reference="PAY-R1").status, Payment.Status.REVERSED)


class FinanceQueueTests(PaymentBase):
    def test_unknown_account_waits_for_finance_and_can_be_matched(self):
        order = self.checkout([(self.semo, 2)])
        result = services.process_bank_event({"type": "credit", "provider_reference": "ORPHAN-1",
                                              "account_number": "999999999", "amount": str(order.total_amount)})
        self.assertEqual(result["result"], "unmatched")
        payment = Payment.objects.get(provider_reference="ORPHAN-1")

        services.match_payment(user=self.finance, payment_id=payment.pk, sales_order_reference=order.reference)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, SalesOrder.PaymentStatus.PAID)

    def test_only_finance_can_match_payments(self):
        services.process_bank_event({"type": "credit", "provider_reference": "ORPHAN-2",
                                     "account_number": "888888888", "amount": "100"})
        payment = Payment.objects.get(provider_reference="ORPHAN-2")
        order = self.checkout([(self.semo, 1)])
        with self.assertRaises(PermissionDenied):
            services.match_payment(user=self.sales, payment_id=payment.pk, sales_order_reference=order.reference)

    def test_sales_officer_cannot_see_the_bank_queue(self):
        self.client.force_authenticate(user=self.sales)
        self.assertEqual(self.client.get("/api/v1/payments/unmatched/").status_code, 403)


class ReconciliationTests(PaymentBase):
    def test_statement_is_compared_with_matched_payments(self):
        order = self.checkout([(self.semo, 10)])
        self.credit(order, amount="1000.00", reference="R-OK")
        self.credit(order, amount="2000.00", reference="R-SHORT")
        run = services.reconcile(
            user=self.finance, run_date=timezone.localdate(),
            statement_lines=[
                {"provider_reference": "R-OK", "amount": "1000.00"},
                {"provider_reference": "R-SHORT", "amount": "1500.00"},
                {"provider_reference": "R-EXTRA", "amount": "700.00"},
            ],
        )
        self.assertEqual(run.missing_in_system, ["R-EXTRA"])
        self.assertEqual(run.missing_in_statement, [])
        self.assertEqual(run.amount_mismatches[0]["provider_reference"], "R-SHORT")
        self.assertEqual(run.difference, Decimal("-500.00") + Decimal("700.00"))

    def test_accountant_can_reconcile_but_sales_cannot(self):
        accountant = self.make_staff("acct@bofik.com", "Accountant", "A1")[0]
        services.reconcile(user=accountant, run_date=timezone.localdate(), statement_lines=[])
        with self.assertRaises(PermissionDenied):
            services.reconcile(user=self.sales, run_date=timezone.localdate(), statement_lines=[])
        self.assertEqual(ReconciliationRun.objects.count(), 1)


class StockKeeperAlertTests(PaymentBase):
    def test_stock_keeper_at_branch_is_alerted_when_order_is_placed(self):
        from apps.notifications.models import Notification
        self.checkout([(self.semo, 2)])
        self.assertTrue(Notification.objects.filter(
            recipient=self.stock, event_type="order_awaiting_payment").exists())

    def test_stock_keeper_is_alerted_when_payment_makes_order_ready(self):
        from apps.notifications.models import Notification
        order = self.checkout([(self.semo, 2)])
        self.credit(order)
        self.assertTrue(Notification.objects.filter(
            recipient=self.stock, event_type="order_paid_ready_for_release").exists())

    def test_stock_keeper_at_another_branch_is_not_alerted(self):
        from apps.notifications.models import Notification
        other = self.make_branch("ABL", "Abulegba")
        other_stock, other_profile = self.make_staff("stock2@bofik.com", "Stock Officer", "S2")
        StaffLocationAssignment.objects.create(
            staff=other_profile, location=other,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE, start_date=self.today,
            assigned_by=other_stock, approved_by=other_stock, approved_at=timezone.now(),
        )
        self.checkout([(self.semo, 2)])
        self.assertFalse(Notification.objects.filter(recipient=other_stock).exists())

    def test_sale_stays_with_the_rep_who_made_it(self):
        order = self.checkout([(self.semo, 2)])
        self.assertEqual(order.created_by, self.sales)
