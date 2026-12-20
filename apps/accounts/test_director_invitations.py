import re
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.core.mail.backends.base import BaseEmailBackend
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.director_auth.models import DirectorInvitation
from apps.accounts.models import StaffAuditLog, StaffProfile, User
from apps.accounts.tests import PASSWORD, DirectorTestBase

STRONG_PASSWORD = "Bofik-Director-2026!"


class BrokenEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise OSError("SMTP is down")


class DirectorInvitationTests(DirectorTestBase):
    def setUp(self):
        super().setUp()
        cache.clear()  # throttle counters live in the cache

        self.superuser = User.objects.create_superuser(
            email="root@bofik.com", password=PASSWORD
        )

    # ---------- helpers ----------

    def issue(self, email="ceo@bofik.com", as_user=None):
        self.client.force_authenticate(user=as_user or self.superuser)

        return self.client.post(
            reverse("director-invitation-list-create"),
            {"email": email},
            format="json",
        )

    def last_token(self):
        body = mail.outbox[-1].body
        return re.search(r"token=([\w-]+)", body).group(1)

    def accept(self, token, **overrides):
        self.client.force_authenticate(user=None)

        payload = {
            "token": token,
            "password": STRONG_PASSWORD,
            "first_name": "Ada",
            "last_name": "Obi",
        }
        payload.update(overrides)

        return self.client.post(
            reverse("director-invitation-accept"),
            payload,
            format="json",
        )

    def verify(self, token, **extra):
        self.client.force_authenticate(user=None)

        return self.client.post(
            reverse("director-invitation-verify"),
            {"token": token},
            format="json",
            **extra,
        )

    # ---------- issuing ----------

    def test_superuser_issues_invitation_and_email_is_sent(self):
        response = self.issue()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "PENDING")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ceo@bofik.com"])
        self.assertIn("/executive/accept-invite?token=", mail.outbox[0].body)

    def test_token_is_never_stored_or_returned(self):
        response = self.issue()
        token = self.last_token()

        self.assertNotIn(token, str(response.data))

        invitation = DirectorInvitation.objects.get()
        self.assertNotEqual(invitation.token_hash, token)
        self.assertEqual(len(invitation.token_hash), 64)

    def test_staff_manager_cannot_issue_invitations(self):
        manager = self.make_staff("General Manager")
        user = User.objects.get(pk=manager.user_id)

        self.assertEqual(self.issue(as_user=user).status_code, 403)
        self.assertEqual(DirectorInvitation.objects.count(), 0)

    def test_anonymous_cannot_issue_invitations(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            reverse("director-invitation-list-create"),
            {"email": "x@bofik.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_existing_director_can_invite_the_second_director(self):
        director = self.make_staff("Owner / Director")
        user = User.objects.get(pk=director.user_id)

        self.assertEqual(self.issue(as_user=user).status_code, 201)

    def test_cannot_invite_an_email_that_already_has_an_account(self):
        User.objects.create_user(email="taken@bofik.com", password=PASSWORD)

        response = self.issue(email="taken@bofik.com")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    # ---------- the two-Director cap ----------

    def test_cap_counts_active_directors(self):
        self.make_staff("Owner / Director")
        self.make_staff("Owner / Director")

        response = self.issue()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(DirectorInvitation.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_cap_counts_pending_invitations(self):
        self.make_staff("Owner / Director")

        self.assertEqual(self.issue(email="a@bofik.com").status_code, 201)
        self.assertEqual(self.issue(email="b@bofik.com").status_code, 409)

    def test_reinviting_same_email_replaces_the_old_invitation(self):
        self.make_staff("Owner / Director")

        self.issue(email="a@bofik.com")
        old_token = self.last_token()

        # Still allowed at the cap: it replaces, it does not add.
        self.assertEqual(self.issue(email="a@bofik.com").status_code, 201)
        new_token = self.last_token()

        self.assertEqual(self.verify(old_token).status_code, 400)
        self.assertEqual(self.verify(new_token).status_code, 200)
        self.assertEqual(
            DirectorInvitation.objects.filter(status="PENDING").count(), 1
        )

    def test_email_failure_rolls_the_invitation_back(self):
        with override_settings(
            EMAIL_BACKEND=(
                "apps.accounts.test_director_invitations."
                "BrokenEmailBackend"
            )
        ):
            response = self.issue()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(DirectorInvitation.objects.count(), 0)

    # ---------- verify ----------

    def test_verify_returns_the_invited_email(self):
        self.issue()

        response = self.verify(self.last_token())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], "ceo@bofik.com")

    def test_invalid_and_expired_codes_give_the_same_message(self):
        self.issue()
        token = self.last_token()
        DirectorInvitation.objects.update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        expired = self.verify(token)
        unknown = self.verify("not-a-real-code")

        self.assertEqual(expired.status_code, 400)
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(expired.data["detail"], unknown.data["detail"])

    def test_public_endpoints_ignore_a_stale_bearer_token(self):
        self.issue()

        response = self.verify(
            self.last_token(),
            HTTP_AUTHORIZATION="Bearer expired.garbage.token",
        )

        self.assertEqual(response.status_code, 200)

    def test_verify_is_rate_limited(self):
        for _ in range(20):
            self.verify("guess")

        self.assertEqual(self.verify("guess").status_code, 429)

    # ---------- accept ----------

    def test_accept_creates_the_director_account(self):
        self.issue()

        response = self.accept(self.last_token())

        self.assertEqual(response.status_code, 201)

        user = User.objects.get(email="ceo@bofik.com")
        self.assertTrue(user.check_password(STRONG_PASSWORD))
        self.assertTrue(user.groups.filter(name="Owner / Director").exists())
        self.assertFalse(user.is_superuser)

        profile = StaffProfile.objects.get(user=user)
        self.assertEqual(profile.status, StaffProfile.Status.ACTIVE)
        self.assertEqual(profile.job_title, "Owner / Director")
        self.assertTrue(profile.employee_number.startswith("BOF-DIR-"))

        invitation = DirectorInvitation.objects.get()
        self.assertEqual(invitation.status, "ACCEPTED")
        self.assertEqual(invitation.accepted_user, user)

        log = StaffAuditLog.objects.get(staff=profile)
        self.assertEqual(log.details["created_via"], "director_invitation")
        self.assertEqual(log.performed_by, self.superuser)

    def test_new_director_can_sign_in_with_email_and_password_only(self):
        self.issue()
        self.accept(self.last_token())

        self.client.force_authenticate(user=None)
        response = self.client.post(
            reverse("token_obtain_pair"),
            {
                "email": "ceo@bofik.com",
                "password": STRONG_PASSWORD,
                "portal": "executive",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertEqual(len(mail.outbox), 1)  # no second email at login

    def test_a_code_works_only_once(self):
        self.issue()
        token = self.last_token()

        self.assertEqual(self.accept(token).status_code, 201)
        self.assertEqual(self.accept(token).status_code, 400)
        self.assertEqual(User.objects.filter(email="ceo@bofik.com").count(), 1)

    def test_weak_password_is_rejected_and_invitation_stays_usable(self):
        self.issue()
        token = self.last_token()

        for bad in ("short", "password1234", "1234567890123"):
            response = self.accept(token, password=bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("password", response.data)

        self.assertFalse(User.objects.filter(email="ceo@bofik.com").exists())
        self.assertEqual(self.accept(token).status_code, 201)

    def test_missing_names_are_rejected(self):
        self.issue()

        response = self.accept(self.last_token(), first_name="", last_name="")

        self.assertEqual(response.status_code, 400)
        self.assertIn("first_name", response.data)
        self.assertIn("last_name", response.data)

    def test_duplicate_employee_number_is_rejected(self):
        existing = self.make_staff("Stock Officer")
        self.issue()

        response = self.accept(
            self.last_token(), employee_number=existing.employee_number
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("employee_number", response.data)

    def test_accept_is_refused_if_two_directors_became_active_meanwhile(self):
        self.make_staff("Owner / Director")
        self.issue()
        token = self.last_token()

        self.make_staff("Owner / Director")  # created another way

        response = self.accept(token)

        self.assertEqual(response.status_code, 409)
        self.assertFalse(User.objects.filter(email="ceo@bofik.com").exists())

    # ---------- revoke ----------

    def test_revoked_invitation_cannot_be_used(self):
        self.issue()
        token = self.last_token()
        invitation = DirectorInvitation.objects.get()

        self.client.force_authenticate(user=self.superuser)
        response = self.client.post(
            reverse("director-invitation-revoke", args=[invitation.id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "REVOKED")
        self.assertEqual(self.verify(token).status_code, 400)
        self.assertEqual(self.accept(token).status_code, 400)

        self.client.force_authenticate(user=self.superuser)
        again = self.client.post(
            reverse("director-invitation-revoke", args=[invitation.id])
        )
        self.assertEqual(again.status_code, 400)

    def test_list_shows_invitations_to_directors_only(self):
        self.issue()

        manager = self.make_staff("General Manager")
        self.client.force_authenticate(
            user=User.objects.get(pk=manager.user_id)
        )
        url = reverse("director-invitation-list-create")
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_authenticate(user=self.superuser)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
