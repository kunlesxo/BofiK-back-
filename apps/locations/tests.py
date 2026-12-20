
from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.locations.models import (
    LocationAuditLog,
    OrganizationalLocation,
    StaffLocationAssignment,
)


class LocationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.today = timezone.localdate()

        self.user = User.objects.create_user(
            email="location.api@bofik.com",
            password="TestPassword123!",
        )

        self.staff = StaffProfile.objects.create(
            user=self.user,
            employee_number="BOF-API-LOC-001",
            department="Operations",
            job_title="Location Manager",
            date_joined=self.today,
        )

        self.group = Group.objects.create(
            name="Location API Test Manager",
        )
        self.user.groups.add(self.group)

        self.permissions = Permission.objects.filter(
            content_type__app_label="locations",
            codename__in=[
                "manage_locations",
                "manage_branches",
                "manage_warehouses",
            ],
        )
        self.group.permissions.add(*self.permissions)

        self.branch = self.create_location(
            code="API-BR-001",
            name="API Test Branch",
        )

        self.other_branch = self.create_location(
            code="API-BR-002",
            name="Other API Branch",
        )

        self.assign_location(self.branch)

        self.client.force_authenticate(user=self.user)

    def create_location(
        self,
        code,
        name,
        location_type="BRANCH",
        created_by=None,
    ):
        return OrganizationalLocation.objects.create(
            code=code,
            name=name,
            location_type=location_type,
            address="Test Address",
            city="Lagos",
            state="Lagos",
            country="Nigeria",
            created_by=created_by or self.user,
        )

    def assign_location(self, location):
        return StaffLocationAssignment.objects.create(
            staff=self.staff,
            location=location,
            assignment_type="PRIMARY",
            status="ACTIVE",
            start_date=self.today,
            assigned_by=self.user,
        )

    def location_url(self, location):
        return reverse(
            "location-detail",
            kwargs={"pk": location.pk},
        )

    def test_list_returns_only_accessible_locations(self):
        response = self.client.get(
            reverse("location-list-create"),
        )

        self.assertEqual(response.status_code, 200)

        returned_ids = {
            item["id"] for item in response.data
        }

        self.assertEqual(
            returned_ids,
            {str(self.branch.id)},
        )

    def test_retrieve_accessible_location(self):
        response = self.client.get(
            self.location_url(self.branch),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["code"], self.branch.code)

    def test_cannot_retrieve_unassigned_location(self):
        response = self.client.get(
            self.location_url(self.other_branch),
        )

        self.assertEqual(response.status_code, 404)

    def test_create_branch(self):
        # A branch must belong to a head office (a real business rule).
        head_office = self.create_location(
            "API-HO-001", "API Head Office", "HEAD_OFFICE"
        )

        # Creating under a head office requires access to it.
        StaffLocationAssignment.objects.create(
            staff=self.staff,
            location=head_office,
            assignment_type="ADDITIONAL",
            status="ACTIVE",
            start_date=self.today,
            assigned_by=self.user,
        )

        payload = {
            "parent_id": str(head_office.pk),
            "code": "API-BR-003",
            "name": "New API Branch",
            "location_type": "BRANCH",
            "address": "New Address",
            "city": "Ikorodu",
            "state": "Lagos",
            "country": "Nigeria",
        }

        response = self.client.post(
            reverse("location-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        self.assertTrue(
            OrganizationalLocation.objects.filter(
                code="API-BR-003",
            ).exists()
        )

        self.assertTrue(
            LocationAuditLog.objects.filter(
                reference="API-BR-003",
                action=LocationAuditLog.Action.LOCATION_CREATED,
            ).exists()
        )

    def test_create_branch_without_general_permission_is_forbidden(self):
        self.group.permissions.remove(
            *self.permissions.filter(
                codename="manage_locations",
            )
        )

        payload = {
            "code": "API-BR-004",
            "name": "Forbidden Branch",
            "location_type": "BRANCH",
            "address": "Address",
            "city": "Lagos",
            "state": "Lagos",
        }

        response = self.client.post(
            reverse("location-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_create_branch_without_branch_permission_is_forbidden(self):
        self.group.permissions.remove(
            *self.permissions.filter(
                codename="manage_branches",
            )
        )

        payload = {
            "code": "API-BR-005",
            "name": "Forbidden Branch Type",
            "location_type": "BRANCH",
            "address": "Address",
            "city": "Lagos",
            "state": "Lagos",
        }

        response = self.client.post(
            reverse("location-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_update_accessible_location(self):
        response = self.client.patch(
            self.location_url(self.branch),
            {"name": "Updated Branch Name"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.branch.refresh_from_db()
        self.assertEqual(
            self.branch.name,
            "Updated Branch Name",
        )

    def test_cannot_update_unassigned_location(self):
        response = self.client.patch(
            self.location_url(self.other_branch),
            {"name": "Unauthorized Update"},
            format="json",
        )

        self.assertEqual(response.status_code, 404)

    def test_deactivate_accessible_location(self):
        response = self.client.post(
            reverse(
                "location-deactivate",
                kwargs={"pk": self.branch.pk},
            ),
        )

        # The active assignment must first be revoked.
        self.assertEqual(response.status_code, 400)

        self.branch.refresh_from_db()
        self.assertEqual(
            self.branch.status,
            OrganizationalLocation.Status.ACTIVE,
        )

    def test_cannot_deactivate_unassigned_location(self):
        response = self.client.post(
            reverse(
                "location-deactivate",
                kwargs={"pk": self.other_branch.pk},
            ),
        )

        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_user_cannot_list_locations(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(
            reverse("location-list-create"),
        )

        # Signed-out requests are 401 with JWT authentication.
        self.assertEqual(response.status_code, 401)

    def test_inactive_staff_cannot_access_location_api(self):
        self.staff.status = "SUSPENDED"
        self.staff.save(update_fields=["status"])

        response = self.client.get(
            reverse("location-list-create"),
        )

        self.assertEqual(response.status_code, 403)

    def test_staff_without_profile_cannot_access_location_api(self):
        customer = User.objects.create_user(
            email="notstaff@bofik.com",
            password="TestPassword123!",
        )

        self.client.force_authenticate(user=customer)

        response = self.client.get(
            reverse("location-list-create"),
        )

        self.assertEqual(response.status_code, 403)

    def test_create_location_under_inaccessible_parent_is_forbidden(self):
        payload = {
            "code": "API-BR-006",
            "name": "Child Branch",
            "location_type": "BRANCH",
            "address": "Address",
            "city": "Lagos",
            "state": "Lagos",
            "parent_id": str(self.other_branch.id),
        }

        response = self.client.post(
            reverse("location-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_manager_id_returns_validation_error(self):
        import uuid

        payload = {
            "code": "API-BR-007",
            "name": "Invalid Manager Branch",
            "location_type": "BRANCH",
            "address": "Address",
            "city": "Lagos",
            "state": "Lagos",
            "manager_id": str(uuid.uuid4()),
        }

        response = self.client.post(
            reverse("location-list-create"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 400)
