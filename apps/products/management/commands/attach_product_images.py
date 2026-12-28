import re
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from apps.products.models import Product

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def match_key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


class Command(BaseCommand):
    help = (
        "Attach product images from a folder. Each file is matched to a product by its "
        "name or SKU, ignoring case, spaces and punctuation. For example, "
        "'Indomie Regular Chicken.jpg' matches the Indomie Regular Chicken product."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            required=True,
            help="Folder containing the image files.",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Replace images that are already attached.",
        )

    def handle(self, *args, **options):
        folder = Path(options["source"])
        if not folder.is_dir():
            raise CommandError(f"Folder not found: {folder}")

        index = {}
        for product in Product.objects.all():
            index.setdefault(match_key(product.name), product)
            index.setdefault(match_key(product.sku), product)

        attached, skipped, unmatched = 0, 0, []
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue

            product = index.get(match_key(path.stem))
            if product is None:
                unmatched.append(path.name)
                continue

            if product.image:
                if not options["overwrite"]:
                    skipped += 1
                    continue
                product.image.delete(save=False)

            with path.open("rb") as handle:
                product.image.save(path.name, File(handle), save=True)
            attached += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"{attached} images attached, {skipped} products already had one."
            )
        )
        if unmatched:
            self.stdout.write(
                self.style.WARNING("No product matched: " + ", ".join(unmatched))
            )
