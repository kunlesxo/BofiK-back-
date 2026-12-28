from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify
from openpyxl import load_workbook

from apps.products.models import Brand, Product, UnitOfMeasure

# Longest prefix wins, so "Crown Premium" is matched before "Crown".
BRANDS = [
    "Golden Penny", "Devon King's", "Mama Gold", "Mama's Pride", "Mama's Choice", "Royal Stallion",
    "Pure Flour", "Pure Prima", "Power Oil", "Power Pasta", "Mix & Bake", "Munch It", "Auntie B",
    "Amaizing Day", "Indomie", "Minimie", "Dangote", "DanQ", "Crown", "Supreme", "Bakewell",
    "Honeywell", "BUA", "IRS", "Kellogg's", "Dano", "Hypo", "Colgate", "Mamador", "Canoe", "Zip",
    "Emperor", "Chickun", "Ultima", "Sauce", "Royal", "Golden Bites",
]


class Command(BaseCommand):
    help = "Add brands, units and products from the product list workbook. Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--by", required=True, help="Email of the person adding them.")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(email__iexact=options["by"]).first()
        if not user:
            raise CommandError("No user has that email.")
        rows = load_workbook(options["path"], read_only=True, data_only=True)["Products"]
        added = skipped = 0
        for row in rows.iter_rows(min_row=2, values_only=True):
            name, unit_name = (str(v or "").strip() for v in row[1:3])
            if not name or not unit_name:
                continue
            if Product.objects.filter(name__iexact=name).exists():
                skipped += 1
                continue
            unit = (UnitOfMeasure.objects.filter(name__iexact=unit_name).first()
                    or UnitOfMeasure.objects.filter(code__iexact=slugify(unit_name)).first()
                    or UnitOfMeasure.objects.create(code=slugify(unit_name).upper(), name=unit_name))
            brand_name = next((b for b in BRANDS if name.startswith(b)), None)
            brand = None
            if brand_name:
                brand = Brand.objects.filter(name__iexact=brand_name).first() or Brand.objects.create(
                    name=brand_name, code=slugify(brand_name).upper()[:40], created_by=user)
            stem = slugify(name).upper()[:55]
            sku, n = stem, 1
            while Product.objects.filter(sku=sku).exists():
                n += 1
                sku = f"{stem}-{n}"
            Product.objects.create(name=name, sku=sku, brand=brand, base_unit=unit, created_by=user)
            added += 1
        if options["dry_run"]:
            transaction.set_rollback(True)
        note = " (dry run, nothing saved)" if options["dry_run"] else ""
        self.stdout.write(f"Added {added}, already there {skipped}{note}")
