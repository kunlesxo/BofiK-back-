"""
Email the day's sales export to the company sales mailbox.

Run it at 18:00 Lagos time, for example with cron:

    CRON_TZ=Africa/Lagos
    0 18 * * * cd /path/to/bofik && venv/bin/python manage.py send_daily_sales_export

It needs no signed-in user, so it skips the staff permission check that the
download endpoint applies. Nothing is sent while COMPANY_SALES_EMAIL is empty.
"""

from datetime import date

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.unitcodes.exports import XLSX_MIME, build_daily_workbook


class Command(BaseCommand):
    help = "Email the day's sales export to COMPANY_SALES_EMAIL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            help="Day to export as YYYY-MM-DD. Defaults to today in Lagos time.",
        )

    def handle(self, *args, **options):
        recipient = settings.COMPANY_SALES_EMAIL
        if not recipient:
            raise CommandError("COMPANY_SALES_EMAIL is not set, so there is nowhere to send the export.")

        if options["date"]:
            try:
                day = date.fromisoformat(options["date"])
            except ValueError:
                raise CommandError("Use the date format YYYY-MM-DD.")
        else:
            day = timezone.localdate()

        content = build_daily_workbook(day)
        message = EmailMessage(
            subject=f"{settings.COMPANY_NAME} sales export {day.isoformat()}",
            body=f"The sales export for {day:%d %B %Y} is attached.",
            to=[recipient],
        )
        message.attach(f"bofik-sales-{day.isoformat()}.xlsx", content, XLSX_MIME)
        message.send(fail_silently=False)
        self.stdout.write(self.style.SUCCESS(f"Sent the sales export for {day.isoformat()} to {recipient}."))
