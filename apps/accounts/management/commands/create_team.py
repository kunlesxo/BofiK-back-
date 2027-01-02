"""Create the department team accounts, with no branch, ready for Operations to assign.

Development only. Safe to run again: existing emails are skipped.
"""
import secrets

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import StaffAuditLog, StaffProfile, User
from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.staff_invitations import new_employee_number

TEAM = {
    "Sales Officer": ["Funke Adebayo", "Chidi Okonkwo", "Zainab Lawal", "Segun Afolabi", "Ngozi Anyanwu"],
    "Stock Officer": ["Yusuf Garba", "Amaka Nnadi", "Femi Oyelaran", "Grace Effiong", "Uche Nwosu"],
    "Accountant": ["Bukola Fashola", "Obinna Ibe", "Maryam Sani"],
    "Operations Manager": ["Kayode Ogundipe"],
    "Inventory Manager": ["Adaeze Okeke"],
}


class Command(BaseCommand):
    help = "Create the team accounts without a branch. Requires DEBUG=True."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("create_team only runs when DEBUG is on.")
        admin = User.objects.filter(is_superuser=True, is_active=True).first()
        if not admin:
            raise CommandError("Create a director account first.")
        for role, names in TEAM.items():
            group = Group.objects.filter(name=role).first()
            if not group:
                raise CommandError(f"Role '{role}' is missing. Run setup_staff_roles first.")
            for full in names:
                first, last = full.split(" ", 1)
                email = f"{first}.{last}@bofik.com".lower()
                if User.objects.filter(email__iexact=email).exists():
                    self.stdout.write(f"Skipped (exists): {email}")
                    continue
                password = secrets.token_urlsafe(9)
                user = User.objects.create_user(email=email, password=password, first_name=first, last_name=last)
                staff = StaffProfile.objects.create(
                    user=user, employee_number=new_employee_number(),
                    department=ROLE_CONFIG[role]["department"], job_title=ROLE_CONFIG[role]["job_title"],
                    date_joined=timezone.localdate(), created_by=admin,
                )
                user.groups.add(group)
                StaffAuditLog.objects.create(
                    staff=staff, performed_by=admin, action=StaffAuditLog.Action.CREATED,
                    details={"primary_role": role, "seeded": True},
                )
                self.stdout.write(f"{full:20} {role:20} {email:34} password: {password}")
