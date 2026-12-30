import secrets
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment
from apps.products.models import Brand, Product, UnitOfMeasure

from . import services
from apps.notifications.models import Notification

from apps.notifications.models import Notification

from .models import SalesOrder, UnitCode, UnitCodeEvent


class UnitCodeBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles")

    def setUp(self):
        self.today = timezone.localdate()
        self.unit, _ = UnitOfMeasure.objects.get_or_create(code="BAG", defaults={"name": "Bag"})
        self.tech_user, _ = self.make_staff("tech@bofik.com", "Technology Room", "BOF-T-1")
        self.ops_user, _ = self.make_staff("ops@bofik.com", "Operations Manager", "BOF-O-1")
        self.gm_user, _ = self.make_staff("gm@bofik.com", "General Manager", "BOF-G-1")
        stock_a_pair = self.make_staff("stock.a@bofik.com", "Stock Officer", "BOF-S-A")
        stock_b_pair = self.make_staff("stock.b@bofik.com", "Stock Officer", "BOF-S-B")
        sales_a_pair = self.make_staff("sales.a@bofik.com", "Sales Officer", "BOF-R-A")
        self.stock_a = stock_a_pair[0]
        self.stock_b = stock_b_pair[0]
        self.sales_a = sales_a_pair[0]
        self.branch_a = self.make_branch("EGB", "Egbada")
        self.branch_b = self.make_branch("ABL", "Abulegba")
        self.assign(stock_a_pair, self.branch_a)
        self.assign(stock_b_pair, self.branch_b)
        self.assign(sales_a_pair, self.branch_a)
        self.product = self.make_product()
        self.finance_user, _ = self.make_staff("finance@bofik.com", "Finance Manager", "BOF-F-1")
        self.purchase = self.make_purchase()

    def make_staff(self, email, group_name, number):
        from django.contrib.auth.models import Group
        user = User.objects.create_user(email=email, password="TestPassword123!")
        StaffProfile.objects.create(
            user=user, employee_number=number, department="Test",
            job_title=group_name, date_joined=self.today,
        )
        user.groups.add(Group.objects.get(name=group_name))
        return user, user.staff_profile

    def make_branch(self, code, name):
        return OrganizationalLocation.objects.create(
            code=code, name=name,
            location_type=OrganizationalLocation.LocationType.BRANCH,
            status=OrganizationalLocation.Status.ACTIVE,
            address="Test", city="Lagos", state="Lagos", country="Nigeria",
            created_by=self.tech_user,
        )

    def assign(self, user_and_profile, location):
        user, profile = user_and_profile
        StaffLocationAssignment.objects.create(
            staff=profile, location=location,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE,
            start_date=self.today, assigned_by=user, approved_by=user,
            approved_at=timezone.now(),
        )

    def make_product(self):
        brand = Brand.objects.create(code="GP", name="Golden Penny", created_by=self.tech_user)
        return Product.objects.create(
            sku="GP-SEMO-5", name="Golden Penny Semovita 5kg", brand=brand,
            base_unit=self.unit, wholesale_price=Decimal("900.00"),
            retail_price=Decimal("1000.00"), created_by=self.tech_user,
        )

    def make_purchase(self):
        from apps.purchases.models import Purchase, Supplier
        supplier = Supplier.objects.create(code="DNG", name="Dangote")
        return Purchase.objects.create(
            reference="PO-TEST-0001",
            supplier=supplier,
            product=self.product,
            unit_of_measure=self.unit,
            quantity=1000000,
            total_cost=Decimal("900000000.00"),
            purchase_date=self.today,
            recorded_by=self.tech_user,
        )

    def submit(self, price="1000.00", retail=None, wholesale=None):
        """Finance submits a price for the purchase and the operations manager approves it.

        Retail and wholesale default to the base price so base-price tests stay simple.
        """
        from apps.purchases import services as purchase_services
        from apps.purchases.models import PriceSubmission
        PriceSubmission.objects.filter(
            purchase=self.purchase, status=PriceSubmission.Status.SUBMITTED
        ).update(status=PriceSubmission.Status.WITHDRAWN)
        submission = purchase_services.submit_price(
            user=self.finance_user, purchase_id=self.purchase.pk, selling_price=price,
            retail_price=retail or price, wholesale_price=wholesale or price,
        )
        return purchase_services.approve_price(user=self.ops_user, submission_id=submission.pk)

    def create_code(self, quantity=1000, price="1000.00", location=None):
        submission = self.submit(price)
        code = services.create_unit_code(
            user=self.tech_user,
            purchase_id=self.purchase.pk,
            price_submission_id=submission.pk,
            location_id=(location or self.branch_a).pk,
            quantity=quantity,
        )
        counter = self.stock_b if location is not None and location.pk == self.branch_b.pk else self.stock_a
        services.confirm_receipt(user=counter, unit_code_id=code.pk, counted_quantity=quantity, driver_number="DRV-1", plate_number="ABC-123")
        code.refresh_from_db()
        return code

    def order_unpaid(self, code, quantity, user=None, location=None, customer="Mama Chidi"):
        return services.create_sales_order(
            user=user or self.sales_a,
            location_id=(location or self.branch_a).pk,
            customer_name=customer,
            lines=[{"unit_code_id": str(code.pk), "quantity": quantity}],
        )

    def pay_in_full(self, order, amount=None):
        from apps.payments import services as payment_services
        from apps.payments.models import VirtualAccount
        payment_services.issue_virtual_account(order)
        account = VirtualAccount.objects.get(order=order)
        return payment_services.process_bank_event({
            "type": "credit",
            "provider_reference": f"TX-{order.reference}-{secrets.token_hex(4)}",
            "account_number": account.account_number,
            "amount": str(amount or order.total_amount),
        })

    def order(self, code, quantity, user=None, location=None, customer="Mama Chidi"):
        order = self.order_unpaid(code, quantity, user=user, location=location, customer=customer)
        self.pay_in_full(order)
        order.refresh_from_db()
        return order


class CreationAndPricingTests(UnitCodeBase):
    def test_technology_room_creates_code_with_full_stock_and_history(self):
        code = self.create_code(quantity=1000)
        self.assertEqual(code.quantity_remaining, 1000)
        self.assertEqual(code.available_quantity, 1000)
        self.assertEqual(code.status, UnitCode.Status.OPEN)
        self.assertRegex(code.code, r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
        self.assertEqual(code.events.get(event_type=UnitCodeEvent.EventType.CREATED).quantity_change, 1000)

    def test_stock_officer_cannot_create_code(self):
        submission = self.submit("1000.00")
        with self.assertRaises(PermissionDenied):
            services.create_unit_code(
                user=self.stock_a, purchase_id=self.purchase.pk,
                price_submission_id=submission.pk, location_id=self.branch_a.pk, quantity=10,
            )

    def test_price_change_waits_for_approval_then_placed_orders_keep_their_price(self):
        from apps.purchases import services as purchase_services
        from apps.purchases.models import PriceSubmission
        code = self.create_code(quantity=100, price="1000.00")
        first = self.order(code, 1)
        services.set_price(user=self.finance_user, unit_code_id=code.pk, price="1050.00", reason="Supplier rise")
        code.refresh_from_db()
        self.assertEqual(code.price, Decimal("1000.00"))  # not until approved
        pending = PriceSubmission.objects.get(purchase=self.purchase, status=PriceSubmission.Status.SUBMITTED)
        purchase_services.approve_price(user=self.ops_user, submission_id=pending.pk)
        second = self.order(code, 1)

        self.assertEqual(first.lines.get().unit_price, Decimal("1000.00"))
        self.assertEqual(second.lines.get().unit_price, Decimal("1050.00"))
        change = code.events.get(event_type=UnitCodeEvent.EventType.PRICE_CHANGED)
        self.assertEqual((change.old_value, change.new_value), ("1000.00", "1050.00"))
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.PRICE_SUBMITTED).exists())

    def test_quantity_sets_the_tier_price(self):
        code = self.create_code(quantity=500, price="1000.00")
        from apps.purchases import services as purchase_services
        from apps.purchases.models import PriceSubmission
        pending = purchase_services.submit_price(
            user=self.finance_user, purchase_id=self.purchase.pk, selling_price="1000.00",
            retail_price="900.00", wholesale_price="800.00",
        )
        purchase_services.approve_price(user=self.ops_user, submission_id=pending.pk)
        small = self.order(code, 9)
        retail = self.order(code, 10)
        wholesale = self.order(code, 50)
        self.assertEqual(small.lines.get().unit_price, Decimal("1000.00"))
        self.assertEqual(small.lines.get().pricing_tier, "BASE")
        self.assertEqual(retail.lines.get().unit_price, Decimal("900.00"))
        self.assertEqual(retail.lines.get().pricing_tier, "RETAIL")
        self.assertEqual(wholesale.lines.get().unit_price, Decimal("800.00"))
        self.assertEqual(wholesale.lines.get().pricing_tier, "WHOLESALE")

    def test_operations_cannot_set_price(self):
        code = self.create_code()
        with self.assertRaises(PermissionDenied):
            services.set_price(user=self.ops_user, unit_code_id=code.pk, price="1200.00")


class SalesAndReleaseTests(UnitCodeBase):
    def test_order_reserves_stock_and_release_reduces_remaining(self):
        code = self.create_code(quantity=200)
        order = self.order(code, 50)
        code.refresh_from_db()
        self.assertEqual((code.quantity_remaining, code.quantity_reserved, code.available_quantity), (200, 50, 150))
        self.assertEqual(order.total_amount, Decimal("50000.00"))

        services.release_sales_order(user=self.stock_a, reference=order.reference)
        code.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual((code.quantity_remaining, code.quantity_reserved), (150, 0))
        self.assertEqual(order.status, SalesOrder.Status.RELEASED)
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.SALE_RELEASED, quantity_change=-50).exists())

    def test_cannot_sell_more_than_available(self):
        code = self.create_code(quantity=100)
        self.order(code, 80)
        with self.assertRaises(ValidationError):
            self.order(code, 30)

    def test_code_from_another_branch_cannot_be_sold_here(self):
        code = self.create_code(quantity=100, location=self.branch_b)
        with self.assertRaises(ValidationError):
            self.order(code, 5)

    def test_stock_officer_at_other_branch_cannot_release(self):
        code = self.create_code(quantity=100)
        order = self.order(code, 5)
        with self.assertRaises(PermissionDenied):
            services.release_sales_order(user=self.stock_b, reference=order.reference)

    def test_code_closes_when_it_sells_out(self):
        code = self.create_code(quantity=100)
        order = self.order(code, 100)
        services.release_sales_order(user=self.stock_a, reference=order.reference)
        code.refresh_from_db()
        self.assertEqual(code.status, UnitCode.Status.CLOSED)
        self.assertIsNotNone(code.closed_at)
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.CLOSED).exists())

    def test_closing_prompts_technology_room_for_next_code(self):
        code = self.create_code(quantity=40)
        order = self.order(code, 40)
        services.release_sales_order(user=self.stock_a, reference=order.reference)
        prompt = Notification.objects.get(recipient=self.tech_user, event_type="unit_code_next_due")
        self.assertIn(code.code, prompt.message)
        self.assertFalse(Notification.objects.filter(recipient=self.stock_a, event_type="unit_code_next_due").exists())

    def test_cancelling_an_order_frees_its_reservation(self):
        code = self.create_code(quantity=100)
        order = self.order_unpaid(code, 60)
        services.cancel_sales_order(user=self.sales_a, reference=order.reference, reason="Customer changed mind")
        code.refresh_from_db()
        self.assertEqual((code.quantity_remaining, code.quantity_reserved), (100, 0))
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.CANCELLED)

    def test_sales_officer_cannot_release_goods(self):
        code = self.create_code(quantity=100)
        order = self.order(code, 5)
        with self.assertRaises(PermissionDenied):
            services.release_sales_order(user=self.sales_a, reference=order.reference)


class StopAndRestartTests(UnitCodeBase):
    def test_stop_blocks_new_orders_but_placed_orders_still_release(self):
        code = self.create_code(quantity=100)
        placed = self.order(code, 20)
        services.stop_sales(user=self.ops_user, unit_code_id=code.pk, reason="Quality hold")
        with self.assertRaises(ValidationError):
            self.order(code, 5)
        services.release_sales_order(user=self.stock_a, reference=placed.reference)
        code.refresh_from_db()
        self.assertEqual(code.status, UnitCode.Status.STOPPED)
        self.assertEqual(code.quantity_remaining, 80)

    def test_stop_requires_a_reason(self):
        code = self.create_code()
        with self.assertRaises(ValidationError):
            services.stop_sales(user=self.ops_user, unit_code_id=code.pk, reason=" ")

    def test_only_operations_can_stop(self):
        code = self.create_code()
        with self.assertRaises(PermissionDenied):
            services.stop_sales(user=self.stock_a, unit_code_id=code.pk, reason="Because")

    def test_restart_needs_a_request_and_a_different_approver(self):
        code = self.create_code()
        services.stop_sales(user=self.ops_user, unit_code_id=code.pk, reason="Hold")
        with self.assertRaises(ValidationError):
            services.approve_restart(user=self.gm_user, unit_code_id=code.pk)

        services.request_restart(user=self.ops_user, unit_code_id=code.pk, reason="Checked")
        with self.assertRaises(PermissionDenied):
            services.approve_restart(user=self.ops_user, unit_code_id=code.pk)

        services.approve_restart(user=self.gm_user, unit_code_id=code.pk)
        code.refresh_from_db()
        self.assertEqual(code.status, UnitCode.Status.OPEN)
        self.assertEqual(code.restart_approved_by, self.gm_user)


class MovementTests(UnitCodeBase):
    def test_transfer_creates_linked_code_at_receiving_branch(self):
        source = self.create_code(quantity=300)
        target = services.move_stock(
            user=self.stock_a, unit_code_id=source.pk,
            quantity=120, to_location_id=self.branch_b.pk, reason="Restock Abulegba",
        )
        source.refresh_from_db()
        self.assertEqual(source.quantity_remaining, 180)
        self.assertEqual(target.location, self.branch_b)
        self.assertEqual(target.source_code, source)
        self.assertEqual(target.origin, UnitCode.Origin.TRANSFER_IN)
        self.assertEqual(target.quantity_remaining, 120)
        self.assertEqual(target.price, source.price)
        self.assertTrue(source.events.filter(event_type=UnitCodeEvent.EventType.SENT_OUT, quantity_change=-120).exists())
        self.assertTrue(target.events.filter(event_type=UnitCodeEvent.EventType.RECEIVED_IN, quantity_change=120).exists())

    def test_cannot_move_more_than_available(self):
        source = self.create_code(quantity=100)
        self.order(source, 90)
        with self.assertRaises(ValidationError):
            services.move_stock(user=self.stock_a, unit_code_id=source.pk,
                                quantity=20, to_location_id=self.branch_b.pk)

    def test_moving_all_stock_closes_the_source(self):
        source = self.create_code(quantity=50)
        services.move_stock(user=self.stock_a, unit_code_id=source.pk,
                            quantity=50, to_location_id=self.branch_b.pk)
        source.refresh_from_db()
        self.assertEqual(source.status, UnitCode.Status.CLOSED)

    def test_stock_officer_cannot_move_from_another_branch(self):
        source = self.create_code(quantity=50)
        with self.assertRaises(PermissionDenied):
            services.move_stock(user=self.stock_b, unit_code_id=source.pk,
                                quantity=10, to_location_id=self.branch_b.pk)


class NextCodePromptTests(UnitCodeBase):
    def test_closing_a_code_prompts_the_technology_room(self):
        code = self.create_code(quantity=40)
        services.report_loss(user=self.stock_a, unit_code_id=code.pk, quantity=40,
                             kind="DAMAGE", reason="Whole consignment spoiled")
        code.refresh_from_db()
        self.assertEqual(code.status, UnitCode.Status.CLOSED)
        prompt = Notification.objects.filter(
            recipient=self.tech_user, event_type="unit_code_next_due"
        )
        self.assertEqual(prompt.count(), 1)
        self.assertIn(code.code, prompt.get().message)

    def test_stock_keeper_who_closed_the_code_is_not_prompted_twice(self):
        code = self.create_code(quantity=10)
        services.report_loss(user=self.stock_a, unit_code_id=code.pk, quantity=10,
                             kind="SHORTAGE", reason="Count short")
        self.assertFalse(
            Notification.objects.filter(recipient=self.stock_a, event_type="unit_code_next_due").exists()
        )


class ShortageTests(UnitCodeBase):
    def test_stock_keeper_reports_damage_and_stock_drops(self):
        code = self.create_code(quantity=100)
        services.report_loss(user=self.stock_a, unit_code_id=code.pk, quantity=4,
                             kind="DAMAGE", reason="Torn bags on pallet 3")
        code.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 96)
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.DAMAGE).exists())

    def test_sales_officer_cannot_report_shortage(self):
        code = self.create_code(quantity=100)
        with self.assertRaises(PermissionDenied):
            services.report_loss(user=self.sales_a, unit_code_id=code.pk, quantity=1,
                                 kind="SHORTAGE", reason="Missing")

    def test_shortage_cannot_exceed_unreserved_stock(self):
        code = self.create_code(quantity=100)
        self.order(code, 95)
        with self.assertRaises(ValidationError):
            services.report_loss(user=self.stock_a, unit_code_id=code.pk, quantity=10,
                                 kind="SHORTAGE", reason="Missing")


class HistoryIntegrityTests(UnitCodeBase):
    def test_events_cannot_be_edited_or_deleted(self):
        code = self.create_code()
        event = code.events.first()
        event.reason = "rewritten"
        with self.assertRaises(RuntimeError):
            event.save()
        with self.assertRaises(RuntimeError):
            event.delete()


class UnitCodeApiTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()

    def test_technology_room_creates_code_over_api(self):
        self.client.force_authenticate(user=self.tech_user)
        submission = self.submit("1000.00")
        response = self.client.post(
            "/api/v1/unitcodes/codes/",
            {
                "purchase_id": str(self.purchase.pk),
                "price_submission_id": str(submission.pk),
                "location_id": str(self.branch_a.pk),
                "quantity": 300,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["available_quantity"], 300)

    def test_detail_includes_event_history(self):
        code = self.create_code()
        self.client.force_authenticate(user=self.tech_user)
        body = self.client.get(f"/api/v1/unitcodes/codes/{code.pk}/").json()
        self.assertEqual(body["events"][0]["event_type"], "CREATED")

    def test_stock_officer_only_sees_codes_at_their_branch(self):
        self.create_code(location=self.branch_a)
        self.create_code(location=self.branch_b)
        self.client.force_authenticate(user=self.stock_b)
        codes = self.client.get("/api/v1/unitcodes/codes/").json()
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["location"]["code"], "ABL")

    def test_sales_order_api_round_trip(self):
        code = self.create_code(quantity=100)
        self.client.force_authenticate(user=self.sales_a)
        created = self.client.post(
            "/api/v1/unitcodes/sales-orders/",
            {
                "location_id": str(self.branch_a.pk),
                "customer_name": "Mama Chidi",
                "lines": [{"unit_code_id": str(code.pk), "quantity": 10}],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        reference = created.json()["reference"]

        self.client.force_authenticate(user=self.stock_a)
        released = self.client.post(f"/api/v1/unitcodes/sales-orders/{reference}/release/")
        self.assertEqual(released.status_code, 400)
        order = SalesOrder.objects.get(reference=reference)
        self.pay_in_full(order)
        released = self.client.post(f"/api/v1/unitcodes/sales-orders/{reference}/release/")
        self.assertEqual(released.status_code, 200, released.content)
        self.assertEqual(released.json()["status"], "RELEASED")
