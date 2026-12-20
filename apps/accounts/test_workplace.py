from datetime import date

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment


class WorkplaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles")

    def setUp(self):
        self.user = User.objects.create_user(email="ops.hq@bofik.com", password="TestPassword123!")
        self.profile = StaffProfile.objects.create(
            user=self.user, employee_number="HQ-1", department="Operations",
            job_title="Operations Manager", date_joined=date.today(),
        )
        self.user.groups.add(Group.objects.get(name="Operations Manager"))
        self.hq = OrganizationalLocation.objects.create(
            code="HQ", name="Head Office", location_type=OrganizationalLocation.LocationType.HEAD_OFFICE,
            status=OrganizationalLocation.Status.ACTIVE, address="x", city="Lagos",
            state="Lagos", country="Nigeria", created_by=self.user,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_me_reports_no_workplace_when_unassigned(self):
        self.assertIsNone(self.client.get("/api/v1/accounts/staff/me/").json()["workplace"])

    def test_me_reports_head_office_for_a_head_office_assignment(self):
        StaffLocationAssignment.objects.create(
            staff=self.profile, location=self.hq,
            assignment_type=StaffLocationAssignment.AssignmentType.PRIMARY,
            status=StaffLocationAssignment.Status.ACTIVE, start_date=timezone.localdate(),
            assigned_by=self.user, approved_by=self.user, approved_at=timezone.now(),
        )
        workplace = self.client.get("/api/v1/accounts/staff/me/").json()["workplace"]
        self.assertEqual(workplace["location_type"], "HEAD_OFFICE")
        self.assertEqual(workplace["code"], "HQ")
