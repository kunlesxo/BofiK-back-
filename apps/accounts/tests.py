from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User

PASSWORD = "TestPassword123!"


class DirectorTestBase(TestCase):
    """Shared helpers: real roles are created by setup_staff_roles."""

    @classmethod
    def setUpTestData(cls):
        call_command("setup_staff_roles", stdout=StringIO())

    def setUp(self):
        self.client = APIClient()
        self.today = timezone.localdate()
        self._counter = 0

    def make_staff(self, role_name, email=None):
        self._counter += 1
        email = email or f"staff{self._counter}@bofik.com"

        user = User.objects.create_user(email=email, password=PASSWORD)
        profile = StaffProfile.objects.create(
            user=user,
            employee_number=f"BOF-T-{self._counter:03d}",
            department="Test",
            job_title=role_name,
            date_joined=self.today,
        )
        user.groups.add(Group.objects.get(name=role_name))

        return profile

    def act_as(self, profile):
        user = User.objects.get(pk=profile.user_id)
        self.client.force_authenticate(user=user)

    def status_url(self, profile):
        return reverse("staff-status", args=[profile.id])


class DirectorPermissionTests(DirectorTestBase):
    def test_director_can_manage_products_and_categories(self):
        director = self.make_staff("Owner / Director")
        user = User.objects.get(pk=director.user_id)

        for codename in [
            "products.add_product",
            "products.change_product",
            "products.add_productcategory",
            "products.change_productcategory",
            "products.add_brand",
            "products.change_brand",
        ]:
            self.assertTrue(user.has_perm(codename), codename)


class SalesPriceListPermissionTests(DirectorTestBase):
    """Sales staff quote from the catalogue, so they can read it (and only read it)."""

    def test_sales_roles_can_view_but_not_change_the_catalogue(self):
        for role in ("Sales Manager", "Sales Officer"):
            user = User.objects.get(
                pk=self.make_staff(role).user_id
            )

            for codename in ("products.view_product", "products.view_brand"):
                self.assertTrue(user.has_perm(codename), (role, codename))

            for codename in (
                "products.add_product",
                "products.change_product",
                "products.add_brand",
                "products.change_brand",
            ):
                self.assertFalse(user.has_perm(codename), (role, codename))


class DirectorProtectionTests(DirectorTestBase):
    def setUp(self):
        super().setUp()
        self.director_a = self.make_staff("Owner / Director")
        self.director_b = self.make_staff("Owner / Director")
        self.manager = self.make_staff("General Manager")
        self.officer = self.make_staff("Stock Officer")

    def test_staff_manager_cannot_suspend_or_terminate_director(self):
        self.act_as(self.manager)

        for action in ("SUSPEND", "TERMINATE"):
            response = self.client.post(
                self.status_url(self.director_a),
                {"action": action},
                format="json",
            )
            self.assertEqual(response.status_code, 403, action)

        self.director_a.refresh_from_db()
        self.assertEqual(
            self.director_a.status, StaffProfile.Status.ACTIVE
        )

    def test_staff_manager_cannot_edit_director_profile(self):
        self.act_as(self.manager)

        response = self.client.patch(
            reverse("staff-detail", args=[self.director_a.id]),
            {"job_title": "Cleaner"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.director_a.refresh_from_db()
        self.assertNotEqual(self.director_a.job_title, "Cleaner")

    def test_staff_manager_cannot_change_director_role(self):
        self.act_as(self.manager)
        group = Group.objects.get(name="Stock Officer")

        response = self.client.put(
            reverse("staff-role-assignment", args=[self.director_a.id]),
            {"role_id": group.id},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            User.objects.get(pk=self.director_a.user_id)
            .groups.filter(name="Owner / Director")
            .exists()
        )

    def test_director_can_suspend_and_reactivate_other_director(self):
        self.act_as(self.director_a)

        response = self.client.post(
            self.status_url(self.director_b),
            {"action": "SUSPEND"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)

        self.director_b.refresh_from_db()
        self.assertEqual(
            self.director_b.status, StaffProfile.Status.SUSPENDED
        )

        response = self.client.post(
            self.status_url(self.director_b),
            {"action": "REACTIVATE"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)

    def test_director_cannot_suspend_or_terminate_self(self):
        self.act_as(self.director_a)

        for action in ("SUSPEND", "TERMINATE"):
            response = self.client.post(
                self.status_url(self.director_a),
                {"action": action},
                format="json",
            )
            self.assertEqual(response.status_code, 400, action)

        self.director_a.refresh_from_db()
        self.assertEqual(
            self.director_a.status, StaffProfile.Status.ACTIVE
        )

    def test_last_active_director_cannot_be_removed_even_by_superuser(self):
        # Leave exactly one active Director.
        self.director_b.status = StaffProfile.Status.SUSPENDED
        self.director_b.save(update_fields=["status"])
        User.objects.filter(pk=self.director_b.user_id).update(
            is_active=False
        )

        superuser = User.objects.create_superuser(
            email="root@bofik.com", password=PASSWORD
        )
        self.client.force_authenticate(user=superuser)

        response = self.client.post(
            self.status_url(self.director_a),
            {"action": "TERMINATE"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.director_a.refresh_from_db()
        self.assertEqual(
            self.director_a.status, StaffProfile.Status.ACTIVE
        )

    def test_staff_manager_can_still_manage_ordinary_staff(self):
        self.act_as(self.manager)

        response = self.client.post(
            self.status_url(self.officer),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.officer.refresh_from_db()
        self.assertEqual(
            self.officer.status, StaffProfile.Status.SUSPENDED
        )
