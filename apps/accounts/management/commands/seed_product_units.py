from django.core.management.base import BaseCommand

from apps.products.models import UnitOfMeasure

class Command(BaseCommand):
    help = "Create the approved Bofik product units."

    def handle(self, *args, **options):
        units = [
            {
                "code": "CARTON",
                "name": "Carton",
                "symbol": "CTN",
                "decimal_places": 0,
            },
            {
                "code": "BAG",
                "name": "Bag",
                "symbol": "BAG",
                "decimal_places": 0,
            },
            {
                "code": "KEG",
                "name": "Keg",
                "symbol": "KEG",
                "decimal_places": 0,
            },
        ]

        for unit in units:
            UnitOfMeasure.objects.update_or_create(
                code=unit["code"],
                defaults={
                    **unit,
                    "is_active": True,
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Carton, Bag and Keg units are ready."
            )
        )