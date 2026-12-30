from decimal import Decimal

from apps.products.models import Product
from apps.purchases import services as purchase_services
from apps.purchases.models import Purchase, Supplier

from . import services
from .serializers import UnitCodeRecordSerializer
from .test_unit_codes import UnitCodeBase


class UnitTrailTests(UnitCodeBase):
    def test_record_shows_order_customer_and_payments(self):
        code = self.create_code(quantity=10, location=self.branch_a)
        order = self.order_unpaid(code, 2)
        data = UnitCodeRecordSerializer(code).data
        self.assertEqual(data["sales"][0]["order"], order.reference)
        self.assertEqual(data["sales"][0]["other_items"], [])
        self.assertEqual(data["sales"][0]["payments"], [])
        self.assertEqual(data["transactions"], [])

    def test_paid_order_shows_its_payment_on_the_code(self):
        code = self.create_code(quantity=10, location=self.branch_a)
        order = self.order(code, 2)
        data = UnitCodeRecordSerializer(code).data
        self.assertEqual(len(data["sales"][0]["payments"]), 1)
        self.assertEqual(data["sales"][0]["payments"][0]["amount"], str(order.total_amount))
        self.assertEqual(len(data["transactions"]), 1)
        self.assertEqual(data["transactions"][0]["order"], order.reference)
        self.assertEqual(data["transactions"][0]["source"], "bank")

    def test_other_items_on_the_same_order_are_listed(self):
        code = self.create_code(quantity=10, location=self.branch_a)
        supplier = Supplier.objects.create(code="GP-SUP-2", name="Golden Penny Mills")
        pepper = Product.objects.create(
            sku="GP-PEPPER-1", name="Golden Penny Pepper 1kg", brand=self.product.brand,
            base_unit=self.unit, wholesale_price=Decimal("500.00"),
            retail_price=Decimal("600.00"), created_by=self.tech_user,
        )
        purchase = Purchase.objects.create(
            reference="PO-TEST-0002", supplier=supplier, product=pepper, unit_of_measure=self.unit,
            quantity=100, total_cost=Decimal("40000.00"), purchase_date=self.today,
            recorded_by=self.tech_user,
        )
        submission = purchase_services.submit_price(
            user=self.finance_user, purchase_id=purchase.pk, selling_price="600.00",
        )
        submission = purchase_services.approve_price(user=self.ops_user, submission_id=submission.pk)
        pepper_code = services.create_unit_code(
            user=self.tech_user, purchase_id=purchase.pk, price_submission_id=submission.pk,
            location_id=self.branch_a.pk, quantity=10,
        )
        services.confirm_receipt(
            user=self.stock_a, unit_code_id=pepper_code.pk, counted_quantity=10,
            driver_number="DRV-1", plate_number="ABC-123",
        )
        order = services.create_sales_order(
            user=self.sales_a, location_id=self.branch_a.pk, customer_name="Mama Chidi",
            lines=[{"unit_code_id": str(code.pk), "quantity": 2},
                   {"unit_code_id": str(pepper_code.pk), "quantity": 1}],
        )
        sale = UnitCodeRecordSerializer(code).data["sales"][0]
        self.assertEqual(sale["order"], order.reference)
        self.assertEqual(sale["other_items"], [{
            "product": "Golden Penny Pepper 1kg",
            "unit_code": pepper_code.code,
            "quantity": 1,
            "line_total": str(order.lines.get(unit_code=pepper_code).line_total),
        }])
