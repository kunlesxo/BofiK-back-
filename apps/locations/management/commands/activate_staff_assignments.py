from django.core.management.base import BaseCommand

from apps.locations.assignment_services import activate_due_assignments


class Command(BaseCommand):
    help = (
        "Activate approved staff assignments whose start date has arrived and "
        "expire active assignments past their end date. Run daily, e.g. by cron."
    )

    def handle(self, *args, **options):
        count = activate_due_assignments()
        self.stdout.write(self.style.SUCCESS(f"Activated {count} assignment(s)."))
