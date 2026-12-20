
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import StaffProfile, User
from apps.locations.models import (
    LocationAuditLog,
    OrganizationalLocation,
    StaffLocationAssignment,
)
from apps.locations.services import (
    create_location,
    update_location,
    deactivate_location,
)


class LocationServiceTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

        self.user = User.objects.create_user(
            email="location.service@bofik.com",
            password="TestPassword123!",
        )

        self.staff = StaffProfile.objects.create(
            user=self.user,
            employee_number="BOF-SVC-LOC-001",
            department="Operations",
            job_title="Location Manager",
            date_joined=self.today,
        )

        self.group = Group.objects.create(
            name="Location Service Test Manager",
        )
        self.user.groups.add(self.group)

        self.manage_locations_permission = Permission.objects.get(
            content_type__app_label="locations",
            codename="manage_locations",
        )
        self.manage_branches_permission = Permission.objects.get(
            content_type__app_label="locations",
            codename="manage_branches",
        )
        self.manage_warehouses_permission = Permission.objects.get(
            content_type__app_label="locations",
            codename="manage_warehouses",
        )

        self.group.permissions.add(
            self.manage_locations_permission,
            self.manage_branches_permission,
            self.manage_warehouses_permission,
        )

    def make_location(
        self,
        code="SVC-BR-001",
        name="Service Test Branch",
        location_type=OrganizationalLocation.LocationType.BRANCH,
        status=OrganizationalLocation.Status.ACTIVE,
        parent=None,
    ):
        return OrganizationalLocation.objects.create(
            code=code,
            name=name,
            location_type=location_type,
            status=status,
            parent=parent,
            address="Test Address",
            city="Lagos",
            state="Lagos",
            country="Nigeria",
            created_by=self.user,
        )

    def create_branch(self, **kwargs):
        # A branch must belong to a head office (a real business rule).
        head_office, _ = OrganizationalLocation.objects.get_or_create(
            code="SVC-HO-TEST",
            defaults={
                "name": "Service Test Head Office",
                "location_type": (
                    OrganizationalLocation.LocationType.HEAD_OFFICE
                ),
                "address": "Test Address",
                "city": "Lagos",
                "state": "Lagos",
                "country": "Nigeria",
                "created_by": self.user,
            },
        )

        defaults = {
            "parent_id": head_office.pk,
            "user": self.user,
            "code": "SVC-BR-NEW",
            "name": "New Service Branch",
            "location_type": OrganizationalLocation.LocationType.BRANCH,
            "address": "Test Address",
            "city": "Lagos",
            "state": "Lagos",
            "country": "Nigeria",
        }
        defaults.update(kwargs)
        return create_location(**defaults)

    def test_create_location_creates_location_and_audit_log(self):
        location = self.create_branch()

        self.assertTrue(
            OrganizationalLocation.objects.filter(pk=location.pk).exists()
        )
        self.assertEqual(location.code, "SVC-BR-NEW")

        self.assertTrue(
            LocationAuditLog.objects.filter(
                location=location,
                performed_by=self.user,
                action=LocationAuditLog.Action.LOCATION_CREATED,
            ).exists()
        )

    def test_create_location_requires_general_permission(self):
        self.group.permissions.remove(
            self.manage_locations_permission
        )

        with self.assertRaises(PermissionDenied):
            self.create_branch()

        self.assertFalse(
            OrganizationalLocation.objects.filter(
                code="SVC-BR-NEW"
            ).exists()
        )

    def test_create_branch_requires_branch_permission(self):
        self.group.permissions.remove(
            self.manage_branches_permission
        )

        with self.assertRaises(PermissionDenied):
            self.create_branch()

    def test_create_location_rejects_invalid_location_type(self):
        with self.assertRaises(ValidationError):
            self.create_branch(location_type="INVALID_TYPE")

    def test_create_location_rejects_inactive_parent(self):
        parent = self.make_location(
            code="SVC-PARENT-001",
            name="Inactive Parent",
            location_type=OrganizationalLocation.LocationType.HEAD_OFFICE,
            status=OrganizationalLocation.Status.INACTIVE,
        )

        with self.assertRaises(ValidationError):
            self.create_branch(parent_id=parent.pk)

    def test_create_location_rejects_inactive_manager(self):
        manager_user = User.objects.create_user(
            email="inactive.manager@bofik.com",
            password="TestPassword123!",
        )

        inactive_manager = StaffProfile.objects.create(
            user=manager_user,
            employee_number="BOF-SVC-LOC-002",
            department="Operations",
            job_title="Branch Manager",
            status=StaffProfile.Status.SUSPENDED,
            date_joined=self.today,
        )

        with self.assertRaises(ValidationError):
            self.create_branch(manager_id=inactive_manager.pk)

    def test_update_location_updates_fields_and_creates_audit_log(self):
        location = self.make_location()

        updated = update_location(
            user=self.user,
            location_id=location.pk,
            name="Updated Branch Name",
            city="Abuja",
        )

        self.assertEqual(updated.name, "Updated Branch Name")
        self.assertEqual(updated.city, "Abuja")

        audit_log = LocationAuditLog.objects.get(
            location=location,
            action=LocationAuditLog.Action.LOCATION_UPDATED,
        )

        self.assertEqual(audit_log.performed_by, self.user)
        self.assertIn("before", audit_log.details)
        self.assertIn("after", audit_log.details)

    def test_update_location_rejects_unsupported_field(self):
        location = self.make_location()

        with self.assertRaises(ValidationError):
            update_location(
                user=self.user,
                location_id=location.pk,
                status=OrganizationalLocation.Status.INACTIVE,
            )

        location.refresh_from_db()
        self.assertEqual(
            location.status,
            OrganizationalLocation.Status.ACTIVE,
        )

    def test_deactivate_location_rejects_active_assignments(self):
        location = self.make_location()

        StaffLocationAssignment.objects.create(
            staff=self.staff,
            location=location,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE,
            start_date=self.today,
            assigned_by=self.user,
        )

        with self.assertRaises(ValidationError):
            deactivate_location(
                user=self.user,
                location_id=location.pk,
            )

        location.refresh_from_db()
        self.assertEqual(
            location.status,
            OrganizationalLocation.Status.ACTIVE,
        )

    def test_deactivate_location_updates_status_and_audit_log(self):
        location = self.make_location()

        deactivated = deactivate_location(
            user=self.user,
            location_id=location.pk,
        )

        self.assertEqual(
            deactivated.status,
            OrganizationalLocation.Status.INACTIVE,
        )

        self.assertTrue(
            LocationAuditLog.objects.filter(
                location=location,
                performed_by=self.user,
                action=LocationAuditLog.Action.LOCATION_DEACTIVATED,
            ).exists()
        )
