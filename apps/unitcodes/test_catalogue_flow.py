from io import StringIO

from django.core.management import call_command

from apps.products.models import Product

from . import services
from .test_unit_codes import UnitCodeBase


class CatalogueFlowTests(UnitCodeBase):
    """Unit codes, sales and branch transfers using products from the imported catalogue."""

    def setUp(self):
        super().setUp()
        call_command(
            "import_product_catalog",
            created_by="tech@bofik.com",
            stdout=StringIO(),
        )
        self.product = Product.objects.get(sku="MP-IND-001")
        self.purchase.product = self.product
        self.purchase.unit_of_measure = self.product.base_unit
        self.purchase.save()

    def test_catalogue_product_is_raised_sold_and_transferred(self):
        code = self.create_code(quantity=300)
        self.assertEqual(code.product, self.product)
        self.assertEqual(code.location, self.branch_a)
        self.assertEqual(code.unit_of_measure.code, "CARTON")

        order = self.order(code, 10)
        services.release_sales_order(user=self.stock_a, reference=order.reference)
        code.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 290)

        target = services.move_stock(
            user=self.stock_a,
            unit_code_id=code.pk,
            quantity=100,
            to_location_id=self.branch_b.pk,
            reason="Restock Abulegba",
        )
        code.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 190)
        self.assertEqual(target.product, self.product)
        self.assertEqual(target.location, self.branch_b)
        self.assertEqual(target.quantity_remaining, 100)

    def test_catalogue_keg_product_can_be_raised_to_a_branch(self):
        keg = Product.objects.get(sku="MP-OIL-001")
        self.purchase.product = keg
        self.purchase.unit_of_measure = keg.base_unit
        self.purchase.save()

        code = self.create_code(quantity=40)

        self.assertEqual(code.product, keg)
        self.assertEqual(code.unit_of_measure.code, "KEG")
        self.assertEqual(code.quantity_remaining, 40)
