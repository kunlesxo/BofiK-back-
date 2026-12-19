from datetime import date

from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import StaffProfile, User
from apps.accounts.staff_access import DIRECTOR_ROLE

PASSWORD = "correct-horse-battery-1"
LOGIN_URL = "/api/v1/accounts/token/"
REFRESH_URL = "/api/v1/accounts/token/refresh/"


def status_url(profile):
    return f"/api/v1/accounts/staff/{profile.pk}/status/"


def role_url(profile):
    return f"/api/v1/accounts/staff/{profile.pk}/roles/"


class AuthHardeningTests(TestCase):
    def setUp(self):
        # The sign-in rate limit is kept in the cache, so start each test fresh.
        cache.clear()

        self.client = APIClient()

        manage_staff = Permission.objects.get(codename="manage_staff")

        self.director_group, _ = Group.objects.get_or_create(name=DIRECTOR_ROLE)
        self.gm_group, _ = Group.objects.get_or_create(name="General Manager")

        for group in (self.director_group, self.gm_group):
            group.permissions.add(manage_staff)

    # ----- helpers -------------------------------------------------------

    def make_user(self, email, *, is_superuser=False):
        if is_superuser:
            return User.objects.create_superuser(
                email=email,
                password=PASSWORD,
                first_name="Super",
                last_name="User",
            )

        return User.objects.create_user(
            email=email,
            password=PASSWORD,
            first_name="Test",
            last_name="User",
        )

    def make_staff(self, email, group, employee_number):
        user = self.make_user(email)
        user.groups.add(group)

        return StaffProfile.objects.create(
            user=user,
            employee_number=employee_number,
            department="Test",
            job_title=group.name,
            date_joined=date(2026, 1, 1),
        )

    def login(self, email, portal=None):
        payload = {"email": email, "password": PASSWORD}

        if portal:
            payload["portal"] = portal

        return self.client.post(LOGIN_URL, payload, format="json")

    def sign_in(self, email, portal=None):
        response = self.login(email, portal)

        self.assertEqual(response.status_code, 200, response.content)

        return response.data

    def act_as(self, email, portal=None):
        """Sign in and send the access token on every later request."""
        tokens = self.sign_in(email, portal)

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
        )

        return tokens

    def act_anonymously(self):
        self.client.credentials()

    # ----- portal and status at sign-in ----------------------------------

    def test_suspended_staff_cannot_sign_in_without_a_portal(self):
        profile = self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        # A status change made outside the API, such as in the Django admin,
        # leaves is_active unchanged. Sign-in must still refuse.
        StaffProfile.objects.filter(pk=profile.pk).update(
            status=StaffProfile.Status.SUSPENDED,
        )

        self.assertEqual(self.login("gm@example.com").status_code, 400)
        self.assertEqual(self.login("gm@example.com", portal="staff").status_code, 400)

    def test_staff_must_use_the_portal_for_their_role(self):
        self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        self.assertEqual(
            self.login("gm@example.com", portal="executive").status_code,
            400,
        )
        self.assertEqual(
            self.login("gm@example.com", portal="staff").status_code,
            200,
        )

    def test_customer_account_cannot_use_a_staff_portal(self):
        self.make_user("customer@example.com")

        self.assertEqual(
            self.login("customer@example.com", portal="staff").status_code,
            400,
        )
        self.assertEqual(self.login("customer@example.com").status_code, 200)

    def test_repeated_failed_sign_ins_are_rate_limited(self):
        self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        for _ in range(10):
            response = self.client.post(
                LOGIN_URL,
                {"email": "gm@example.com", "password": "wrong-password"},
                format="json",
            )
            self.assertEqual(response.status_code, 401)

        response = self.client.post(
            LOGIN_URL,
            {"email": "gm@example.com", "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(response.status_code, 429)

    # ----- refresh and suspension ----------------------------------------

    def test_suspended_staff_cannot_refresh_a_session(self):
        profile = self.make_staff("gm@example.com", self.gm_group, "EMP-2")
        tokens = self.sign_in("gm@example.com", portal="staff")

        StaffProfile.objects.filter(pk=profile.pk).update(
            status=StaffProfile.Status.SUSPENDED,
        )

        response = self.client.post(
            REFRESH_URL,
            {"refresh": tokens["refresh"]},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_suspending_staff_revokes_their_refresh_tokens(self):
        director = self.make_staff("dir@example.com", self.director_group, "EMP-1")
        gm = self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        gm_tokens = self.sign_in("gm@example.com", portal="staff")

        self.act_as("dir@example.com", portal="executive")
        response = self.client.post(
            status_url(gm),
            {"action": "SUSPEND"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

        self.act_anonymously()
        response = self.client.post(
            REFRESH_URL,
            {"refresh": gm_tokens["refresh"]},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

        # The Director is unaffected.
        self.assertEqual(director.status, StaffProfile.Status.ACTIVE)

    # ----- Director protection -------------------------------------------

    def test_general_manager_cannot_suspend_a_director(self):
        director = self.make_staff("dir@example.com", self.director_group, "EMP-1")
        self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        self.act_as("gm@example.com", portal="staff")
        response = self.client.post(
            status_url(director),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

        director.refresh_from_db()
        self.assertEqual(director.status, StaffProfile.Status.ACTIVE)

    def test_a_director_cannot_suspend_themselves(self):
        director = self.make_staff("dir@example.com", self.director_group, "EMP-1")
        self.make_staff("dir2@example.com", self.director_group, "EMP-3")

        self.act_as("dir@example.com", portal="executive")
        response = self.client.post(
            status_url(director),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_the_last_active_director_cannot_be_suspended(self):
        director = self.make_staff("dir@example.com", self.director_group, "EMP-1")
        self.make_user("root@example.com", is_superuser=True)

        self.act_as("root@example.com")
        response = self.client.post(
            status_url(director),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        director.refresh_from_db()
        self.assertEqual(director.status, StaffProfile.Status.ACTIVE)

    def test_a_director_can_suspend_the_other_director_while_two_are_active(self):
        self.make_staff("dir1@example.com", self.director_group, "EMP-1")
        dir2 = self.make_staff("dir2@example.com", self.director_group, "EMP-3")

        self.act_as("dir1@example.com", portal="executive")
        response = self.client.post(
            status_url(dir2),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)

    def test_general_manager_cannot_change_a_directors_role(self):
        director = self.make_staff("dir@example.com", self.director_group, "EMP-1")
        self.make_staff("gm@example.com", self.gm_group, "EMP-2")

        self.act_as("gm@example.com", portal="staff")
        response = self.client.put(
            role_url(director),
            {"role_id": self.gm_group.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(director.user.groups.filter(name=DIRECTOR_ROLE).exists())
