from django.contrib.auth.password_validation import validate_password
from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.director_auth.models import DirectorBootstrap
from apps.accounts.models import StaffProfile
from apps.accounts.role_catalog import ROLE_CONFIG
from apps.accounts.role_services import assign_primary_role

User = get_user_model()

class Command(BaseCommand):
    help = "Securely provision the first Bofik Owner / Director account."

    def add_arguments(self, parser):
        parser.add_argument("--email", type=str)
        parser.add_argument("--employee-number", type=str)
        parser.add_argument("--first-name", type=str)
        parser.add_argument("--last-name", type=str)

    def handle(self, *args, **options):
        email = (options["email"] or input("Director email: ")).strip()
        employee_number = (
            options["employee_number"]
            or input("Employee number: ")
        ).strip()
        first_name = (
            options["first_name"]
            or input("First name: ")
        ).strip()
        last_name = (
            options["last_name"]
            or input("Last name: ")
        ).strip()

        try:
            validate_email(email)
        except ValidationError:
            raise CommandError("Enter a valid email address.")

        if not all([employee_number, first_name, last_name]):
            raise CommandError(
                "Employee number, first name and last name are required."
            )

        if User.objects.filter(email__iexact=email).exists():
            raise CommandError("A user with this email already exists.")

        if StaffProfile.objects.filter(
            employee_number=employee_number
        ).exists():
            raise CommandError("This employee number is already in use.")

        role_config = ROLE_CONFIG.get("Owner / Director")
        if not role_config:
            raise CommandError(
                "Owner / Director is missing from ROLE_CONFIG."
            )

        try:
            role_group = Group.objects.get(name="Owner / Director")
        except Group.DoesNotExist:
            raise CommandError(
                "Owner / Director group does not exist. "
                "Run setup_staff_roles first."
            )

        password = getpass("Director password: ")
        password_confirmation = getpass("Confirm password: ")

        if not password:
            raise CommandError("Password cannot be empty.")

        if password != password_confirmation:
            raise CommandError("Passwords do not match.")

        if len(password) < 8:
            raise CommandError(
                "Password must contain at least 8 characters."
            )

        try:
            with transaction.atomic():
                if DirectorBootstrap.objects.filter(pk=1).exists():
                    raise CommandError(
                        "The initial Director has already been provisioned."
                    )

                user = User.objects.create_user(
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                    is_active=True,
                    is_staff=True,
                )

                staff = StaffProfile.objects.create(
                    user=user,
                    employee_number=employee_number,
                    department=role_config["department"],
                    job_title=role_config["job_title"],
                    date_joined=timezone.localdate(),
                    created_by=None,
                )

                # The initial account is the system's first
                # Director, so it is recorded as the actor
                # for its own initial role assignment.
                assign_primary_role(
                    staff=staff,
                    group=role_group,
                    performed_by=user,
                )

                DirectorBootstrap.objects.create(
                    id=1,
                    provisioned_user=user,
                )

        except IntegrityError:
            raise CommandError(
                "Director provisioning could not be completed. "
                "A conflicting account or bootstrap record may exist."
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Initial Bofik Director provisioned successfully."
            )
        )
        self.stdout.write(f"Email: {user.email}")
        self.stdout.write(f"Employee number: {staff.employee_number}")