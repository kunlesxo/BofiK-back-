from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.locations.assignment_services import (
    activate_due_assignments,
    approve_assignment,
    reject_assignment,
    request_assignment,
    revoke_assignment,
)
from apps.locations.models import OrganizationalLocation, StaffLocationAssignment as SLA
from apps.notifications.models import Notification


def perm(codename, app="locations"):
    return Permission.objects.get(content_type__app_label=app, codename=codename)


class AssignmentTestBase(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

        self.requester_user, self.requester = self.make_staff("ops.mgr@bofik.com", "BOF-OPS-1", "Operations")
        self.approver_user, self.approver = self.make_staff("gm@bofik.com", "BOF-GM-1", "Management")
        self.target_user, self.target = self.make_staff("sales.rep@bofik.com", "BOF-SR-1", "Sales")

        self.ops_group = Group.objects.create(name="Test Operations")
        self.ops_group.permissions.add(perm("manage_staff_assignments"))
        self.requester_user.groups.add(self.ops_group)

        self.gm_group = Group.objects.create(name="Test General Manager")
        self.gm_group.permissions.add(perm("approve_staff_assignments"))
        self.approver_user.groups.add(self.gm_group)

        self.branch_a = self.make_location("BR-A", "Branch A")
        self.branch_b = self.make_location("BR-B", "Branch B")

    def make_staff(self, email, number, department):
        user = User.objects.create_user(email=email, password="TestPassword123!")
        staff = StaffProfile.objects.create(
            user=user,
            employee_number=number,
            department=department,
            job_title="Staff",
            date_joined=self.today,
        )
        return user, staff

    def make_location(self, code, name):
        return OrganizationalLocation.objects.create(
            code=code,
            name=name,
            location_type=OrganizationalLocation.LocationType.BRANCH,
            status=OrganizationalLocation.Status.ACTIVE,
            address="Test Address",
            city="Lagos",
            state="Lagos",
            country="Nigeria",
            created_by=self.requester_user,
        )

    def request(self, **overrides):
        data = dict(
            user=self.requester_user,
            staff_id=self.target.pk,
            location_id=self.branch_a.pk,
            assignment_type=SLA.AssignmentType.PRIMARY,
            start_date=self.today,
            reason="Joined branch",
        )
        data.update(overrides)
        return request_assignment(**data)


class AssignmentWorkflowTests(AssignmentTestBase):
    def test_general_manager_is_notified_of_a_new_request(self):
        gm_group, _ = Group.objects.get_or_create(name="General Manager")
        self.approver_user.groups.add(gm_group)

        assignment = self.request()

        self.assertTrue(
            Notification.objects.filter(
                recipient=self.approver_user,
                event_type="staff_assignment_requested",
                object_id=str(assignment.id),
            ).exists()
        )
        # The requester acted, so they are never notified about their own request.
        self.assertFalse(
            Notification.objects.filter(recipient=self.requester_user).exists()
        )

    def test_general_manager_with_all_locations_sees_every_request(self):
        gm_group, _ = Group.objects.get_or_create(name="General Manager")
        gm_group.permissions.add(perm("view_all_locations"))
        self.approver_user.groups.add(gm_group)
        assignment = self.request()  # approver has no assignment at Branch A

        client = APIClient()
        client.force_authenticate(user=self.approver_user)
        response = client.get("/api/v1/locations/assignments/", {"status": "PENDING"})

        self.assertEqual(response.status_code, 200)
        self.assertIn(str(assignment.id), [row["id"] for row in response.json()])

    def test_general_manager_without_all_locations_misses_other_branches(self):
        assignment = self.request()  # approver has no assignment at Branch A

        client = APIClient()
        client.force_authenticate(user=self.approver_user)
        response = client.get("/api/v1/locations/assignments/", {"status": "PENDING"})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(str(assignment.id), [row["id"] for row in response.json()])

    def test_request_creates_pending_assignment(self):
        assignment = self.request()
        self.assertEqual(assignment.status, SLA.Status.PENDING)
        self.assertEqual(assignment.assigned_by, self.requester_user)

    def test_requester_cannot_approve_own_request(self):
        assignment = self.request()
        # Even if they are given the power to approve afterwards.
        self.requester_user.groups.add(self.gm_group)
        self.requester_user = User.objects.get(pk=self.requester_user.pk)
        with self.assertRaises(PermissionDenied):
            approve_assignment(user=self.requester_user, assignment_id=assignment.pk)

    def test_approval_of_today_activates_immediately(self):
        assignment = self.request()
        approve_assignment(user=self.approver_user, assignment_id=assignment.pk)
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, SLA.Status.ACTIVE)
        self.assertEqual(assignment.approved_by, self.approver_user)

    def test_user_without_permission_cannot_request(self):
        outsider_user, _ = self.make_staff("nobody@bofik.com", "BOF-X-1", "Sales")
        with self.assertRaises(PermissionDenied):
            self.request(user=outsider_user)

    def test_director_cannot_request_assignment_for_self(self):
        self.approver_user.groups.add(self.ops_group)
        with self.assertRaises(PermissionDenied):
            self.request(user=self.approver_user, staff_id=self.approver.pk)

    def test_past_start_date_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.request(start_date=self.today - timedelta(days=1))

    def test_duplicate_open_assignment_is_blocked(self):
        assignment = self.request()
        approve_assignment(user=self.approver_user, assignment_id=assignment.pk)
        with self.assertRaises(ValidationError):
            self.request(assignment_type=SLA.AssignmentType.ADDITIONAL)

    def test_only_one_primary_change_awaiting_decision(self):
        self.request()
        with self.assertRaises(ValidationError):
            self.request(location_id=self.branch_b.pk)

    def test_reject_pending_request(self):
        assignment = self.request()
        reject_assignment(
            user=self.approver_user, assignment_id=assignment.pk, reason="Not now"
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, SLA.Status.REJECTED)
        self.assertEqual(assignment.decision_notes, "Not now")

    def test_requester_can_withdraw_own_request(self):
        assignment = self.request()
        reject_assignment(
            user=self.requester_user, assignment_id=assignment.pk, reason="Withdrawn"
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, SLA.Status.REJECTED)

    def test_revoke_active_assignment_keeps_history(self):
        assignment = self.request()
        approve_assignment(user=self.approver_user, assignment_id=assignment.pk)
        revoke_assignment(
            user=self.requester_user, assignment_id=assignment.pk, reason="Left branch"
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, SLA.Status.REVOKED)
        self.assertEqual(assignment.end_date, self.today)
        self.assertTrue(SLA.objects.filter(pk=assignment.pk).exists())


class DirectAssignmentTests(AssignmentTestBase):
    """Holding both permissions, as the Operations Manager does."""

    def setUp(self):
        super().setUp()
        self.ops_group.permissions.add(perm("approve_staff_assignments"))

    def test_assignment_for_today_is_active_at_once(self):
        assignment = self.request()
        self.assertEqual(assignment.status, SLA.Status.ACTIVE)
        self.assertEqual(assignment.approved_by, self.requester_user)

    def test_future_assignment_is_scheduled(self):
        assignment = self.request(start_date=self.today + timedelta(days=2))
        self.assertEqual(assignment.status, SLA.Status.APPROVED)

    def test_still_cannot_assign_self(self):
        with self.assertRaises(PermissionDenied):
            self.request(staff_id=self.requester.pk)

    def test_sees_assignments_at_other_locations(self):
        self.request()
        client = APIClient()
        client.force_authenticate(user=self.requester_user)
        response = client.get("/api/v1/locations/assignments/")
        self.assertEqual(len(response.json()), 1)


class PrimaryTransferTests(AssignmentTestBase):
    def test_future_transfer_waits_then_closes_old_branch(self):
        old = self.request(location_id=self.branch_a.pk)
        approve_assignment(user=self.approver_user, assignment_id=old.pk)

        future = self.today + timedelta(days=3)
        new = self.request(location_id=self.branch_b.pk, start_date=future)
        approve_assignment(user=self.approver_user, assignment_id=new.pk)
        new.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(new.status, SLA.Status.APPROVED)
        self.assertEqual(old.status, SLA.Status.ACTIVE)  # old branch still valid

        self.assertEqual(activate_due_assignments(today=future - timedelta(days=1)), 0)
        self.assertEqual(activate_due_assignments(today=future), 1)

        new.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(new.status, SLA.Status.ACTIVE)
        self.assertEqual(old.status, SLA.Status.EXPIRED)
        self.assertEqual(old.end_date, future - timedelta(days=1))

    def test_one_active_primary_after_transfer(self):
        old = self.request(location_id=self.branch_a.pk)
        approve_assignment(user=self.approver_user, assignment_id=old.pk)
        new = self.request(location_id=self.branch_b.pk)
        approve_assignment(user=self.approver_user, assignment_id=new.pk)
        active_primaries = SLA.objects.filter(
            staff=self.target,
            assignment_type=SLA.AssignmentType.PRIMARY,
            status=SLA.Status.ACTIVE,
        )
        self.assertEqual(list(active_primaries.values_list("location_id", flat=True)), [self.branch_b.pk])

    def test_expiry_command_closes_past_end_dates(self):
        assignment = self.request(
            assignment_type=SLA.AssignmentType.TEMPORARY,
            end_date=self.today,
        )
        approve_assignment(user=self.approver_user, assignment_id=assignment.pk)
        activate_due_assignments(today=self.today + timedelta(days=2))
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, SLA.Status.EXPIRED)

    def test_management_command_runs(self):
        call_command("activate_staff_assignments")


class AssignmentApiTests(AssignmentTestBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()

    def test_request_via_api_returns_201(self):
        self.client.force_authenticate(user=self.requester_user)
        response = self.client.post(
            "/api/v1/locations/assignments/",
            {
                "staff_id": str(self.target.pk),
                "location_id": str(self.branch_a.pk),
                "assignment_type": "PRIMARY",
                "start_date": str(self.today),
                "reason": "New posting",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["status"], "PENDING")

    def test_api_request_without_permission_is_forbidden(self):
        outsider_user, _ = self.make_staff("outsider@bofik.com", "BOF-Y-1", "Sales")
        self.client.force_authenticate(user=outsider_user)
        response = self.client.post(
            "/api/v1/locations/assignments/",
            {
                "staff_id": str(self.target.pk),
                "location_id": str(self.branch_a.pk),
                "assignment_type": "PRIMARY",
                "start_date": str(self.today),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_options_need_manage_permission_and_list_everything(self):
        self.client.force_authenticate(user=self.requester_user)
        response = self.client.get("/api/v1/locations/assignments/options/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn(self.target.employee_number, [s["employee_number"] for s in body["staff"]])
        self.assertEqual({l["code"] for l in body["locations"]}, {"BR-A", "BR-B"})

        outsider_user, _ = self.make_staff("plain@bofik.com", "BOF-P-1", "Sales")
        self.client.force_authenticate(user=outsider_user)
        self.assertEqual(
            self.client.get("/api/v1/locations/assignments/options/").status_code, 403
        )

    def test_list_hides_assignments_outside_my_locations(self):
        assignment = self.request()
        approve_assignment(user=self.approver_user, assignment_id=assignment.pk)

        self.client.force_authenticate(user=self.target_user)
        mine = self.client.get("/api/v1/locations/assignments/")
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(len(mine.json()), 1)  # own record

        other_user, _ = self.make_staff("other@bofik.com", "BOF-Z-1", "Sales")
        self.client.force_authenticate(user=other_user)
        others = self.client.get("/api/v1/locations/assignments/")
        self.assertEqual(others.json(), [])

    def test_approve_and_reject_endpoints(self):
        assignment = self.request()
        self.client.force_authenticate(user=self.approver_user)
        response = self.client.post(
            f"/api/v1/locations/assignments/{assignment.pk}/approve/",
            {"notes": "Approved"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ACTIVE")
