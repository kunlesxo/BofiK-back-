import csv
import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import Brand, Product, ProductCategory, UnitOfMeasure

DEFAULT_CATALOG = Path(__file__).resolve().parents[2] / "data" / "product_catalog.csv"
REQUIRED_COLUMNS = {"sku", "brand", "name", "category", "base_unit", "pack_size", "notes"}
APPROVED_UNITS = {"CARTON": "Carton", "BAG": "Bag", "KEG": "Keg"}


def code_for(text, max_length):
    code = re.sub(r"[^A-Za-z0-9]+", "-", text.replace("'", "")).strip("-").upper()
    return code[:max_length].rstrip("-")


class Command(BaseCommand):
    help = (
        "Import the product catalogue CSV. Creates brands, categories and products. "
        "Prices and images are left empty. Running it again updates names and "
        "categories without touching prices or images."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            default=str(DEFAULT_CATALOG),
            help="Path to the catalogue CSV.",
        )
        parser.add_argument(
            "--created-by",
            required=True,
            help="Email of the staff user recorded as creator of new records.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Run the import and roll it back.",
        )

    def handle(self, *args, **options):
        creator = self._creator(options["created_by"])
        rows = self._read(Path(options["file"]))
        totals = {"created": 0, "updated": 0, "brands": 0, "categories": 0}

        with transaction.atomic():
            for row in rows:
                brand, brand_new = Brand.objects.get_or_create(
                    name=row["brand"],
                    defaults={"code": code_for(row["brand"], 40), "created_by": creator},
                )
                category, category_new = ProductCategory.objects.get_or_create(
                    name=row["category"],
                    defaults={"code": code_for(row["category"], 30)},
                )
                unit, _ = UnitOfMeasure.objects.get_or_create(
                    code=row["base_unit"],
                    defaults={
                        "name": APPROVED_UNITS[row["base_unit"]],
                        "symbol": row["base_unit"],
                    },
                )
                totals["brands"] += int(brand_new)
                totals["categories"] += int(category_new)

                product = Product.objects.filter(sku=row["sku"]).first()
                if product is None:
                    Product.objects.create(
                        sku=row["sku"],
                        name=row["name"],
                        brand=brand,
                        category=category,
                        base_unit=unit,
                        description=row["notes"],
                        pack_size=row["pack_size"],
                        created_by=creator,
                    )
                    totals["created"] += 1
                else:
                    product.name = row["name"]
                    product.brand = brand
                    product.category = category
                    product.base_unit = unit
                    product.description = row["notes"]
                    product.pack_size = row["pack_size"]
                    product.save()
                    totals["updated"] += 1

            if options["dry_run"]:
                transaction.set_rollback(True)

        prefix = "Dry run, nothing kept: " if options["dry_run"] else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}{totals['created']} products created, "
                f"{totals['updated']} updated, {totals['brands']} brands and "
                f"{totals['categories']} categories added."
            )
        )

    def _creator(self, email):
        User = get_user_model()
        try:
            return User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            raise CommandError(f"No user with email {email}.")

    def _read(self, path):
        if not path.is_file():
            raise CommandError(f"Catalogue file not found: {path}")

        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
            if missing:
                raise CommandError(
                    f"Catalogue is missing columns: {', '.join(sorted(missing))}."
                )

            rows, seen = [], set()
            for line_number, raw in enumerate(reader, start=2):
                row = {key: (value or "").strip() for key, value in raw.items() if key}
                if not any(row.values()):
                    continue

                row["base_unit"] = row["base_unit"].upper()
                if row["base_unit"] not in APPROVED_UNITS:
                    raise CommandError(
                        f"Line {line_number}: base unit '{row['base_unit']}' is not "
                        "approved. Use CARTON, BAG or KEG."
                    )

                row["sku"] = row["sku"].upper()
                if not row["sku"]:
                    raise CommandError(f"Line {line_number}: '{row['name']}' has no SKU.")
                if row["sku"] in seen:
                    raise CommandError(
                        f"Line {line_number}: SKU '{row['sku']}' appears twice in the catalogue."
                    )
                seen.add(row["sku"])
                rows.append(row)

        return rows
