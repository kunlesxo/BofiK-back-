"""
Create development staff accounts: one Stock Officer per branch and six Sales Officers.

Development only. The command refuses to run unless DEBUG is on. It skips any
email that already exists, so it is safe to run again. Accounts are created
directly with an active site assignment, bypassing the sign-up code flow.
Passwords are printed once; they are for local testing only.
"""

import secrets
from datetime import date

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import StaffAuditLog, StaffProfile, User
from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.staff_invitations import new_employee_number
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment

BRANCH_COUNT = 6
EMAIL_DOMAIN = "bofik.com"
SEED_ADMIN_EMAIL = f"seed.admin@{EMAIL_DOMAIN}"

STOCK_OFFICERS = [
    ("Chinedu", "Okafor"),
    ("Ifeoma", "Nwankwo"),
    ("Emmanuel", "Adeyemi"),
    ("Aisha", "Bello"),
    ("Oluwaseun", "Balogun"),
    ("Kelechi", "Eze"),
]

SALES_OFFICERS = [
    ("Tunde", "Ogunleye"),
    ("Blessing", "Umeh"),
    ("Ibrahim", "Musa"),
    ("Chioma", "Obi"),
    ("Damilola", "Ajayi"),
    ("Halima", "Suleiman"),
]


class Command(BaseCommand):
    help = "Create development branches and Stock/Sales Officer accounts. Requires DEBUG=True."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_dev_staff only runs when DEBUG is on.")

        groups = {}
        for role_name in ("Stock Officer", "Sales Officer"):
            try:
                groups[role_name] = Group.objects.get(name=role_name)
            except Group.DoesNotExist:
                raise CommandError(
                    f"Role '{role_name}' is missing. Run setup_staff_roles first."
                )

        with transaction.atomic():
            admin = self._get_or_create_admin()
            branches = [
                self._get_or_create_branch(admin, number)
                for number in range(1, BRANCH_COUNT + 1)
            ]

            for index, (first, last) in enumerate(STOCK_OFFICERS):
                self._create_staff(
                    first, last, "Stock Officer", groups["Stock Officer"],
                    admin, branches[index],
                )

            for index, (first, last) in enumerate(SALES_OFFICERS):
                self._create_staff(
                    first, last, "Sales Officer", groups["Sales Officer"],
                    admin, branches[index],
                )

        self.stdout.write(self.style.SUCCESS("Development staff seed complete."))

    def _get_or_create_admin(self):
        user, created = User.objects.get_or_create(
            email=SEED_ADMIN_EMAIL,
            defaults={
                "first_name": "Seed",
                "last_name": "Admin",
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created:
            user.set_unusable_password()
            user.save()
        return user

    def _get_or_create_branch(self, admin, number):
        location, _ = OrganizationalLocation.objects.get_or_create(
            code=f"BR-{number:02d}",
            defaults={
                "name": f"Branch {number}",
                "location_type": OrganizationalLocation.LocationType.BRANCH,
                "address": "Placeholder address (development seed)",
                "city": "Lagos",
                "state": "Lagos",
                "created_by": admin,
            },
        )
        return location

    def _create_staff(self, first, last, role_name, group, admin, branch):
        email = f"{first.lower()}.{last.lower()}@{EMAIL_DOMAIN}"

        if User.objects.filter(email__iexact=email).exists():
            self.stdout.write(f"Skipped (exists): {email}")
            return

        role_config = ROLE_CONFIG[role_name]
        password = secrets.token_urlsafe(12)
        today = timezone.localdate()

        user = User.objects.create_user(
            email=email,
            password=password,
            first_name=first,
            last_name=last,
        )

        staff = StaffProfile.objects.create(
            user=user,
            employee_number=new_employee_number(),
            department=role_config["department"],
            job_title=role_config["job_title"],
            date_joined=today,
            created_by=admin,
        )

        user.groups.add(group)

        StaffLocationAssignment.objects.create(
            staff=staff,
            location=branch,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE,
            start_date=today,
            assigned_by=admin,
            approved_by=admin,
            approved_at=timezone.now(),
            reason="Development seed",
        )

        StaffAuditLog.objects.create(
            staff=staff,
            performed_by=admin,
            action=StaffAuditLog.Action.CREATED,
            details={
                "primary_role": role_name,
                "branch": branch.code,
                "seeded": True,
            },
        )

        self.stdout.write(
            f"Created: {email} | {role_name} | {branch.code} | "
            f"{staff.employee_number} | password: {password}"
        )
