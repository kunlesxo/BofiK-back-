from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import StaffProfile, User
from apps.notifications.models import Notification
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment
from apps.notifications.models import Notification
from apps.products.models import Brand, Product, UnitOfMeasure

from . import procurement as proc
from .models import Purchase, PurchaseOrder, Supplier, SupplierInvoice


@override_settings(PROCUREMENT_APPROVAL_LIMIT=5000000.0, PROCUREMENT_PRICE_TOLERANCE=0.01, PROCUREMENT_QUANTITY_TOLERANCE=0.0)
class ProcurementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles")

    def setUp(self):
        self.today = timezone.localdate()
        self.unit, _ = UnitOfMeasure.objects.get_or_create(code="BAG", defaults={"name": "Bag"})
        self.procure = self.person("procure@bofik.com", "Procurement Officer", "P1")[0]
        self.finance = self.person("finance@bofik.com", "Finance Manager", "F1")[0]
        self.gm = self.person("gm@bofik.com", "General Manager", "G1")[0]
        self.stock, stock_profile = self.person("stock@bofik.com", "Stock Officer", "S1")
        self.branch = OrganizationalLocation.objects.create(
            code="EGB", name="Egbada", location_type=OrganizationalLocation.LocationType.BRANCH,
            status=OrganizationalLocation.Status.ACTIVE, address="x", city="Lagos",
            state="Lagos", country="Nigeria", created_by=self.procure,
        )
        StaffLocationAssignment.objects.create(
            staff=stock_profile, location=self.branch,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE, start_date=self.today,
            assigned_by=self.stock, approved_by=self.stock, approved_at=timezone.now(),
        )
        self.supplier = Supplier.objects.create(code="DNG", name="Dangote")
        brand = Brand.objects.create(code="DNG", name="Dangote", created_by=self.procure)
        self.salt = Product.objects.create(
            sku="DNG-SALT", name="Dangote Salt 50kg", brand=brand, base_unit=self.unit,
            wholesale_price=Decimal("1.00"), retail_price=Decimal("2.00"), created_by=self.procure,
        )

    def person(self, email, group, number):
        user = User.objects.create_user(email=email, password="TestPassword123!")
        profile = StaffProfile.objects.create(user=user, employee_number=number, department="Test",
                                              job_title=group, date_joined=self.today)
        user.groups.add(Group.objects.get(name=group))
        return user, profile

    def order(self, quantity=100, price="5000.00"):
        return proc.create_purchase_order(
            user=self.procure, supplier_id=self.supplier.pk, location_id=self.branch.pk,
            lines=[{"product_id": self.salt.pk, "unit_of_measure_id": self.unit.pk,
                    "quantity": quantity, "unit_price": price}],
        )

    def test_general_manager_can_approve_supplier_invoices(self):
        self.assertTrue(self.gm.has_perm("purchases.approve_supplier_invoice"))
        self.assertFalse(self.procure.has_perm("purchases.approve_supplier_invoice"))

    def test_small_order_is_approved_straight_away(self):
        self.assertEqual(self.order(quantity=10, price="5000").status, PurchaseOrder.Status.APPROVED)

    def test_large_order_needs_someone_else_to_approve(self):
        order = self.order(quantity=2000, price="5000")
        self.assertEqual(order.status, PurchaseOrder.Status.AWAITING_APPROVAL)
        with self.assertRaises(PermissionDenied):
            proc.approve_purchase_order(user=self.procure, order_id=order.pk)
        proc.approve_purchase_order(user=self.gm, order_id=order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, PurchaseOrder.Status.APPROVED)

    def test_technology_room_is_told_about_a_small_order_when_it_is_raised(self):
        tech, _ = self.person("tech@bofik.com", "Technology Room", "T1")
        order = self.order(quantity=10, price="5000")
        approved = Notification.objects.filter(recipient=tech, event_type="purchase_order_approved")
        self.assertEqual(approved.count(), 1)
        self.assertIn(order.reference, approved.get().message)

    def test_technology_room_is_told_when_a_large_order_is_approved_and_when_goods_arrive(self):
        tech, _ = self.person("tech2@bofik.com", "Technology Room", "T2")
        order = self.order(quantity=2000, price="5000")
        self.assertFalse(Notification.objects.filter(recipient=tech, event_type="purchase_order_approved").exists())
        proc.approve_purchase_order(user=self.gm, order_id=order.pk)
        approved = Notification.objects.filter(recipient=tech, event_type="purchase_order_approved")
        self.assertEqual(approved.count(), 1)
        self.assertIn(order.reference, approved.get().message)

        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 60}])
        received = Notification.objects.filter(recipient=tech, event_type="goods_received")
        self.assertEqual(received.count(), 1)
        self.assertEqual(received.get().title, "Goods part received")

    def test_goods_are_counted_in_at_the_site_and_order_tracks_partial_receipt(self):
        order = self.order(quantity=100)
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 60}])
        order.refresh_from_db()
        self.assertEqual(order.status, PurchaseOrder.Status.PARTLY_RECEIVED)
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 40}])
        order.refresh_from_db()
        self.assertEqual(order.status, PurchaseOrder.Status.RECEIVED)

    def test_cannot_receive_more_than_ordered(self):
        order = self.order(quantity=10)
        line = order.lines.get()
        with self.assertRaises(ValidationError):
            proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                      received=[{"order_line_id": str(line.pk), "quantity_received": 11}])

    def test_matching_invoice_is_approved_and_becomes_a_purchase(self):
        order = self.order(quantity=100, price="5000.00")
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 100}])
        invoice = proc.record_supplier_invoice(
            user=self.procure, order_id=order.pk, invoice_number="INV-001",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 100, "unit_price": "5000.00"}],
        )
        self.assertEqual(invoice.status, SupplierInvoice.Status.MATCHED)
        proc.approve_supplier_invoice(user=self.finance, invoice_id=invoice.pk)
        purchase = Purchase.objects.get(supplier=self.supplier)
        self.assertEqual(purchase.quantity, 100)
        self.assertEqual(purchase.total_cost, Decimal("500000.00"))

<<<<<<< HEAD
    def test_approved_invoice_asks_the_other_finance_managers_to_price_it(self):
        second_finance = self.person("finance2@bofik.com", "Finance Manager", "F2")[0]
=======
    def test_technology_room_is_told_when_an_approved_invoice_makes_stock_ready(self):
        tech, _ = self.person("tech@bofik.com", "Technology Room", "T1")
>>>>>>> origin/feat/po-tech-room-updates
        order = self.order(quantity=100, price="5000.00")
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 100}])
        invoice = proc.record_supplier_invoice(
<<<<<<< HEAD
            user=self.procure, order_id=order.pk, invoice_number="INV-NOTE-1",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 100, "unit_price": "5000.00"}],
        )
        proc.approve_supplier_invoice(user=self.finance, invoice_id=invoice.pk)
        note = Notification.objects.get(recipient=second_finance, event_type="purchase_needs_price")
        self.assertIn(order.reference, note.message)
        self.assertFalse(
            Notification.objects.filter(recipient=self.finance, event_type="purchase_needs_price").exists()
=======
            user=self.procure, order_id=order.pk, invoice_number="INV-010",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 100, "unit_price": "5000.00"}],
        )
        proc.approve_supplier_invoice(user=self.finance, invoice_id=invoice.pk)
        self.assertTrue(
            Notification.objects.filter(recipient=tech, event_type="stock_ready",
                                        object_id=str(invoice.pk)).exists()
>>>>>>> origin/feat/po-tech-room-updates
        )

    def test_invoice_for_a_different_quantity_is_disputed_and_cannot_be_approved(self):
        order = self.order(quantity=100)
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 90}])
        invoice = proc.record_supplier_invoice(
            user=self.procure, order_id=order.pk, invoice_number="INV-002",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 100, "unit_price": "5000.00"}],
        )
        self.assertEqual(invoice.status, SupplierInvoice.Status.DISPUTED)
        with self.assertRaises(ValidationError):
            proc.approve_supplier_invoice(user=self.finance, invoice_id=invoice.pk)

    def test_price_beyond_tolerance_is_disputed(self):
        order = self.order(quantity=10, price="5000.00")
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 10}])
        invoice = proc.record_supplier_invoice(
            user=self.procure, order_id=order.pk, invoice_number="INV-003",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 10, "unit_price": "5200.00"}],
        )
        self.assertEqual(invoice.status, SupplierInvoice.Status.DISPUTED)

    def test_same_invoice_number_is_refused_for_the_same_supplier(self):
        order = self.order(quantity=10)
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 10}])
        lines = [{"order_line_id": str(line.pk), "quantity_invoiced": 10, "unit_price": "5000.00"}]
        proc.record_supplier_invoice(user=self.procure, order_id=order.pk, invoice_number="DUP", lines=lines)
        with self.assertRaises(ValidationError):
            proc.record_supplier_invoice(user=self.procure, order_id=order.pk, invoice_number="DUP", lines=lines)

    def test_person_who_recorded_the_invoice_cannot_approve_it(self):
        order = self.order(quantity=10)
        line = order.lines.get()
        proc.record_goods_receipt(user=self.stock, order_id=order.pk,
                                  received=[{"order_line_id": str(line.pk), "quantity_received": 10}])
        invoice = proc.record_supplier_invoice(
            user=self.procure, order_id=order.pk, invoice_number="SELF",
            lines=[{"order_line_id": str(line.pk), "quantity_invoiced": 10, "unit_price": "5000.00"}],
        )
        self.procure.groups.add(Group.objects.get(name="Finance Manager"))
        with self.assertRaises(PermissionDenied):
            proc.approve_supplier_invoice(user=self.procure, invoice_id=invoice.pk)


class ProcurementApiTests(ProcurementTests):
    def test_order_raised_received_and_invoiced_over_api(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.procure)
        created = client.post("/api/v1/purchases/orders/", {
            "supplier_id": str(self.supplier.pk), "location_id": str(self.branch.pk),
            "lines": [{"product_id": str(self.salt.pk), "unit_of_measure_id": self.unit.pk,
                       "quantity": 10, "unit_price": "5000.00"}],
        }, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        body = created.json()
        line_id = body["lines"][0]["id"]
        client.force_authenticate(user=self.stock)
        received = client.post(f"/api/v1/purchases/orders/{body['id']}/receive/",
                               {"lines": [{"order_line_id": line_id, "quantity_received": 10}]}, format="json")
        self.assertEqual(received.status_code, 200, received.content)
        client.force_authenticate(user=self.procure)
        invoice = client.post(f"/api/v1/purchases/orders/{body['id']}/invoices/", {
            "invoice_number": "API-1",
            "lines": [{"order_line_id": line_id, "quantity_invoiced": 10, "unit_price": "5000.00"}],
        }, format="json")
        self.assertEqual(invoice.status_code, 201, invoice.content)
        self.assertEqual(invoice.json()["status"], "MATCHED")
