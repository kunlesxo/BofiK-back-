import csv
import shutil
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.test.utils import override_settings
from PIL import Image

from apps.accounts.models import User
from apps.products.management.commands.import_product_catalog import DEFAULT_CATALOG
from apps.products.models import Product


def catalogue_row_count(path):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return sum(1 for row in csv.DictReader(handle) if any(row.values()))


class CatalogTestBase(TestCase):
    def setUp(self):
        self.creator = User.objects.create_user(
            email="ops@bofik.com",
            password="TestPassword123!",
        )
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def import_catalogue(self, **options):
        call_command(
            "import_product_catalog",
            created_by="ops@bofik.com",
            stdout=StringIO(),
            **options,
        )

    def write_csv(self, text):
        path = Path(self.tmp) / "catalog.csv"
        path.write_text(text, encoding="utf-8")
        return str(path)


class CatalogImportTests(CatalogTestBase):
    def test_full_catalogue_creates_one_product_per_row_without_prices(self):
        self.import_catalogue()

        self.assertEqual(Product.objects.count(), catalogue_row_count(DEFAULT_CATALOG))
        self.assertFalse(Product.objects.filter(retail_price__isnull=False).exists())
        self.assertFalse(Product.objects.filter(wholesale_price__isnull=False).exists())
        self.assertFalse(Product.objects.exclude(image="").exclude(image__isnull=True).exists())
        units = set(Product.objects.values_list("base_unit__code", flat=True))
        self.assertEqual(units, {"CARTON", "BAG", "KEG"})

    def test_running_the_import_twice_creates_no_duplicates(self):
        self.import_catalogue()
        first_count = Product.objects.count()

        self.import_catalogue()

        self.assertEqual(Product.objects.count(), first_count)

    def test_rerun_keeps_prices_already_entered(self):
        self.import_catalogue()
        product = Product.objects.get(sku="MP-IND-001")
        product.retail_price = Decimal("9500.00")
        product.save()

        self.import_catalogue()

        product.refresh_from_db()
        self.assertEqual(product.retail_price, Decimal("9500.00"))

    def test_unapproved_base_unit_stops_the_import(self):
        path = self.write_csv(
            "sku,brand,name,category,base_unit,pack_size,notes\n"
            "PO-25L,Power,Power Oil 25L,Cooking Oil,JERRYCAN,25L,25 litre jerrycan\n"
        )

        with self.assertRaisesMessage(CommandError, "not approved"):
            self.import_catalogue(file=path)

        self.assertEqual(Product.objects.count(), 0)

    def test_duplicate_product_name_stops_the_import(self):
        path = self.write_csv(
            "sku,brand,name,category,base_unit,pack_size,notes\n"
            "PO-1,Power,Power Oil,Cooking Oil,CARTON,4 x 5L,x\n"
            "PO-1,Power,Power Oil,Cooking Oil,CARTON,4 x 5L,y\n"
        )

        with self.assertRaisesMessage(CommandError, "appears twice"):
            self.import_catalogue(file=path)

    def test_sku_and_pack_size_come_from_the_catalogue(self):
        self.import_catalogue()

        product = Product.objects.get(sku="MP-OIL-001")
        self.assertEqual(product.name, "Power Oil Pure Vegetable Oil (25L Keg)")
        self.assertEqual(product.pack_size, "25L")
        self.assertEqual(product.base_unit.code, "KEG")

    def test_dry_run_keeps_nothing(self):
        self.import_catalogue(dry_run=True)

        self.assertEqual(Product.objects.count(), 0)

    def test_unknown_creator_is_rejected(self):
        with self.assertRaisesMessage(CommandError, "No user with email"):
            call_command(
                "import_product_catalog",
                created_by="nobody@bofik.com",
                stdout=StringIO(),
            )


class ProductImageTests(CatalogTestBase):
    def setUp(self):
        super().setUp()
        media = override_settings(MEDIA_ROOT=self.tmp)
        media.enable()
        self.addCleanup(media.disable)
        self.import_catalogue()
        self.folder = Path(self.tmp) / "images"
        self.folder.mkdir()

    def write_png(self, name):
        Image.new("RGB", (40, 40), "green").save(self.folder / name, "PNG")

    def test_images_are_matched_by_product_name_and_sku(self):
        self.write_png("Indomie Regular Chicken.png")
        self.write_png("indomie-hungryman.png")
        self.write_png("Not In Catalogue.png")

        out = StringIO()
        call_command("attach_product_images", source=str(self.folder), stdout=out)

        self.assertTrue(Product.objects.get(sku="MP-IND-001").image)
        self.assertTrue(Product.objects.get(sku="MP-IND-005").image)
        self.assertIn("Not In Catalogue.png", out.getvalue())
        self.assertIsNotNone(
            Product.objects.get(sku="MP-IND-001").image_url()
        )

    def test_existing_image_is_kept_unless_overwrite_is_given(self):
        self.write_png("Indomie Regular Chicken.png")
        call_command("attach_product_images", source=str(self.folder), stdout=StringIO())
        product = Product.objects.get(sku="MP-IND-001")
        first_name = product.image.name

        out = StringIO()
        call_command("attach_product_images", source=str(self.folder), stdout=out)
        product.refresh_from_db()
        self.assertEqual(product.image.name, first_name)
        self.assertIn("1 products already had one", out.getvalue())

        call_command(
            "attach_product_images",
            source=str(self.folder),
            overwrite=True,
            stdout=StringIO(),
        )
        product.refresh_from_db()
        self.assertTrue(product.image)

    def test_missing_folder_is_rejected(self):
        with self.assertRaisesMessage(CommandError, "Folder not found"):
            call_command(
                "attach_product_images",
                source=str(Path(self.tmp) / "missing"),
                stdout=StringIO(),
            )
