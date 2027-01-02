from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import StaffProfile, User
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment
from apps.notifications.models import Notification
from apps.products.models import Brand, Product, UnitOfMeasure
from apps.unitcodes import services as unit_services
from apps.unitcodes.models import UnitCode

from . import services
from .models import PriceSubmission, Purchase, Supplier


class PurchaseBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles")

    def setUp(self):
        self.today = timezone.localdate()
        self.unit, _ = UnitOfMeasure.objects.get_or_create(code="BAG", defaults={"name": "Bag"})
        self.procurement, _ = self.make_staff("procure@bofik.com", "Procurement Officer", "BOF-P-1")
        self.finance, _ = self.make_staff("finance@bofik.com", "Finance Manager", "BOF-F-1")
        self.ops, _ = self.make_staff("ops@bofik.com", "Operations Manager", "BOF-O-1")
        self.tech, _ = self.make_staff("tech@bofik.com", "Technology Room", "BOF-T-1")
        stock_user, stock_profile = self.make_staff("stock@bofik.com", "Stock Officer", "BOF-S-1")
        self.stock = stock_user
        self.branch_a = self.make_branch("EGB", "Egbada")
        self.branch_b = self.make_branch("ABL", "Abulegba")
        self.assign(stock_user, stock_profile, self.branch_a)
        brand = Brand.objects.create(code="DNG", name="Dangote", created_by=self.tech)
        self.product = Product.objects.create(
            sku="DNG-SALT-100", name="Dangote Salt 100g", brand=brand, base_unit=self.unit,
            wholesale_price=Decimal("300.00"), retail_price=Decimal("350.00"), created_by=self.tech,
        )
        self.supplier = Supplier.objects.create(code="DNG-SUP", name="Dangote Industries")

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
            created_by=self.tech,
        )

    def assign(self, user, profile, location):
        StaffLocationAssignment.objects.create(
            staff=profile, location=location,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE,
            start_date=self.today, assigned_by=user, approved_by=user,
            approved_at=timezone.now(),
        )

    def record(self, quantity=100, total="90000.00"):
        return services.record_purchase(
            user=self.procurement,
            supplier_id=self.supplier.pk,
            product_id=self.product.pk,
            unit_of_measure_id=self.unit.pk,
            quantity=quantity,
            total_cost=total,
        )


class PurchaseTests(PurchaseBase):
    def test_unit_cost_is_total_divided_by_quantity(self):
        purchase = self.record(quantity=100, total="90000.00")
        self.assertEqual(purchase.unit_cost, Decimal("900.0000"))
        self.assertEqual(purchase.quantity_unallocated, 100)

    def test_only_procurement_records_purchases(self):
        with self.assertRaises(PermissionDenied):
            services.record_purchase(
                user=self.finance, supplier_id=self.supplier.pk, product_id=self.product.pk,
                unit_of_measure_id=self.unit.pk, quantity=10, total_cost="9000",
            )

    def test_zero_or_negative_values_are_refused(self):
        with self.assertRaises(ValidationError):
            self.record(quantity=0)
        with self.assertRaises(ValidationError):
            self.record(total="-5")

    def test_inactive_supplier_cannot_be_used(self):
        self.supplier.is_active = False
        self.supplier.save()
        with self.assertRaises(ValidationError):
            self.record()


class PriceSubmissionTests(PurchaseBase):
    def test_finance_submits_price_and_operations_manager_is_asked_to_approve(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        self.assertEqual(submission.status, PriceSubmission.Status.SUBMITTED)
        self.assertTrue(
            Notification.objects.filter(recipient=self.ops, event_type="price_awaiting_approval").exists()
        )

    def test_price_is_not_active_until_approved(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        self.assertEqual(services.approve_price(user=self.ops, submission_id=submission.pk).status,
                         PriceSubmission.Status.APPROVED)

    def test_submitter_cannot_approve_own_price(self):
        from django.contrib.auth.models import Group
        purchase = self.record()
        self.ops.groups.add(Group.objects.get(name="Finance Manager"))  # can submit as well as approve
        submission = services.submit_price(user=self.ops, purchase_id=purchase.pk, selling_price="1000.00")
        with self.assertRaises(ValidationError):
            services.approve_price(user=self.ops, submission_id=submission.pk)

    def test_approving_a_new_price_supersedes_the_old_one(self):
        purchase = self.record()
        first = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.approve_price(user=self.ops, submission_id=first.pk)
        second = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1100.00")
        services.approve_price(user=self.ops, submission_id=second.pk)
        first.refresh_from_db()
        self.assertEqual(first.status, PriceSubmission.Status.SUPERSEDED)

    def test_rejected_price_needs_a_reason_and_never_becomes_active(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        with self.assertRaises(ValidationError):
            services.reject_price(user=self.ops, submission_id=submission.pk, reason="")
        rejected = services.reject_price(user=self.ops, submission_id=submission.pk, reason="Cost is wrong")
        self.assertEqual(rejected.status, PriceSubmission.Status.REJECTED)
        with self.assertRaises(ValidationError):
            services.approve_price(user=self.ops, submission_id=submission.pk)

    def test_technology_room_cannot_submit_price(self):
        purchase = self.record()
        with self.assertRaises(PermissionDenied):
            services.submit_price(user=self.tech, purchase_id=purchase.pk, selling_price="1000.00")

    def test_only_one_active_price_per_purchase(self):
        purchase = self.record()
        services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        with self.assertRaises(ValidationError):
            services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1100.00")

    def test_withdrawn_price_can_be_replaced(self):
        purchase = self.record()
        first = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.withdraw_price(user=self.finance, submission_id=first.pk, reason="Wrong cost used")
        second = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1050.00")
        self.assertEqual(second.status, PriceSubmission.Status.SUBMITTED)


def approved_price(test, purchase, price="1000.00"):
    """Finance submits a price for the purchase and the operations manager approves it."""
    submission = services.submit_price(user=test.finance, purchase_id=purchase.pk, selling_price=price)
    return services.approve_price(user=test.ops, submission_id=submission.pk)


class UnitCodeFromPurchaseTests(PurchaseBase):
    def test_unit_code_takes_cost_and_price_from_purchase_and_submission(self):
        purchase = self.record(quantity=100, total="90000.00")
        price = approved_price(self, purchase)
        code = unit_services.create_unit_code(
            user=self.tech, purchase_id=purchase.pk, price_submission_id=price.pk,
            location_id=self.branch_a.pk, quantity=40,
        )
        self.assertEqual(code.product, self.product)
        self.assertEqual(code.price, Decimal("1000.00"))
        self.assertEqual(code.cost_per_unit, Decimal("900.0000"))
        self.assertEqual(code.total_cost, Decimal("36000.00"))
        self.assertEqual(code.purchase, purchase)
        purchase.refresh_from_db()
        self.assertEqual(purchase.quantity_unallocated, 60)

    def test_cannot_allocate_more_than_the_purchase(self):
        purchase = self.record(quantity=100)
        price = approved_price(self, purchase)
        with self.assertRaises(ValidationError):
            unit_services.create_unit_code(
                user=self.tech, purchase_id=purchase.pk, price_submission_id=price.pk,
                location_id=self.branch_a.pk, quantity=101,
            )

    def test_code_cannot_use_a_withdrawn_price(self):
        purchase = self.record()
        price = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.withdraw_price(user=self.finance, submission_id=price.pk, reason="Recalculated")
        with self.assertRaises(ValidationError):
            unit_services.create_unit_code(
                user=self.tech, purchase_id=purchase.pk, price_submission_id=price.pk,
                location_id=self.branch_a.pk, quantity=10,
            )

    def test_two_branches_share_one_purchase_and_keep_its_cost(self):
        purchase = self.record(quantity=100, total="90000.00")
        price = approved_price(self, purchase)
        a = unit_services.create_unit_code(user=self.tech, purchase_id=purchase.pk,
                                           price_submission_id=price.pk, location_id=self.branch_a.pk, quantity=60)
        b = unit_services.create_unit_code(user=self.tech, purchase_id=purchase.pk,
                                           price_submission_id=price.pk, location_id=self.branch_b.pk, quantity=40)
        self.assertEqual({a.cost_per_unit, b.cost_per_unit}, {Decimal("900.0000")})
        purchase.refresh_from_db()
        self.assertEqual(purchase.quantity_unallocated, 0)

    def test_transfer_carries_purchase_link_and_cost_forward(self):
        purchase = self.record(quantity=100, total="90000.00")
        price = approved_price(self, purchase)
        source = unit_services.create_unit_code(user=self.tech, purchase_id=purchase.pk,
                                                price_submission_id=price.pk, location_id=self.branch_a.pk, quantity=50)
        unit_services.confirm_receipt(user=self.stock, unit_code_id=source.pk, counted_quantity=50, driver_number="DRV-1", plate_number="ABC-123")
        target = unit_services.move_stock(user=self.stock, unit_code_id=source.pk,
                                          quantity=20, to_location_id=self.branch_b.pk)
        self.assertEqual(target.purchase, purchase)
        self.assertEqual(target.cost_per_unit, Decimal("900.0000"))
        self.assertEqual(target.total_cost, Decimal("18000.00"))


class PurchaseApiTests(PurchaseBase):
    def setUp(self):
        super().setUp()
        from rest_framework.test import APIClient
        self.client = APIClient()

    def test_procurement_records_purchase_over_api(self):
        self.client.force_authenticate(user=self.procurement)
        response = self.client.post(
            "/api/v1/purchases/purchases/",
            {
                "supplier_id": str(self.supplier.pk),
                "product_id": str(self.product.pk),
                "unit_of_measure_id": self.unit.pk,
                "quantity": 100,
                "total_cost": "90000.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["unit_cost"], "900.0000")

    def test_finance_price_appears_on_purchase(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.approve_price(user=self.ops, submission_id=submission.pk)
        self.client.force_authenticate(user=self.finance)
        body = self.client.get("/api/v1/purchases/purchases/").json()
        self.assertEqual(body[0]["active_price"]["selling_price"], "1000.00")

    def test_stock_officer_cannot_see_purchases(self):
        self.record()
        self.client.force_authenticate(user=self.stock)
        self.assertEqual(self.client.get("/api/v1/purchases/purchases/").status_code, 403)
