import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APIClient

from apps.accounts.director_auth.models import DirectorInvitation
from apps.accounts.models import StaffProfile, User


def token_from_outbox() -> str:
    body = mail.outbox[-1].body
    match = re.search(r"token=([A-Za-z0-9_\-]+)", body)
    assert match, body
    return match.group(1)


class DirectorInvitationFlowTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser(
            email="root@bofik.test",
            password="a-long-password-1",
        )
        self.director_group, _ = Group.objects.get_or_create(
            name="Owner / Director",
        )

        self.client = APIClient()
        self.client.force_authenticate(self.superuser)

    def invite(self, email="new.director@bofik.test"):
        return self.client.post(
            reverse("director-invitation-list-create"),
            {"email": email},
            format="json",
        )

    def accept(self, token, **extra):
        data = {
            "token": token,
            "password": "a-long-password-2",
            "first_name": "Tunde",
            "last_name": "Bello",
            **extra,
        }
        return APIClient().post(
            reverse("director-invitation-accept"),
            data,
            format="json",
        )

    def test_superuser_invites_and_link_is_emailed_not_returned(self):
        response = self.invite()

        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("token", response.data)
        self.assertEqual(response.data["status"], "PENDING")

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["new.director@bofik.test"])
        self.assertIn("/executive/accept-invite?token=", mail.outbox[0].body)

    def test_verify_then_accept_creates_director_once(self):
        self.invite()
        token = token_from_outbox()

        verify = APIClient().post(
            reverse("director-invitation-verify"),
            {"token": token},
            format="json",
        )
        self.assertEqual(verify.status_code, 200)
        self.assertEqual(verify.data["email"], "new.director@bofik.test")

        response = self.accept(token)
        self.assertEqual(response.status_code, 201, response.data)

        user = User.objects.get(email="new.director@bofik.test")
        self.assertTrue(user.check_password("a-long-password-2"))
        self.assertTrue(user.groups.filter(pk=self.director_group.pk).exists())

        staff = StaffProfile.objects.get(user=user)
        self.assertEqual(staff.department, "Executive")
        self.assertEqual(staff.job_title, "Owner / Director")

        invitation = DirectorInvitation.objects.get()
        self.assertEqual(invitation.status, DirectorInvitation.Status.ACCEPTED)
        self.assertEqual(invitation.accepted_user, user)

        again = self.accept(token)
        self.assertEqual(again.status_code, 400)
        self.assertEqual(
            User.objects.filter(email="new.director@bofik.test").count(),
            1,
        )

    def test_revoked_link_is_rejected(self):
        self.invite()
        token = token_from_outbox()
        invitation = DirectorInvitation.objects.get()

        revoke = self.client.post(
            reverse("director-invitation-revoke", args=[invitation.pk]),
        )
        self.assertEqual(revoke.status_code, 200)
        self.assertEqual(revoke.data["status"], "REVOKED")

        verify = APIClient().post(
            reverse("director-invitation-verify"),
            {"token": token},
            format="json",
        )
        self.assertEqual(verify.status_code, 400)
        self.assertEqual(self.accept(token).status_code, 400)

    def test_expired_link_is_rejected(self):
        self.invite()
        token = token_from_outbox()
        DirectorInvitation.objects.update(
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        self.assertEqual(self.accept(token).status_code, 400)

    def test_only_one_pending_invitation_per_email(self):
        self.invite()

        response = self.invite()

        self.assertEqual(response.status_code, 400)
        self.assertEqual(DirectorInvitation.objects.count(), 1)

    def test_email_failure_leaves_no_invitation_behind(self):
        with mock.patch(
            "apps.accounts.director_invitations.send_mail",
            side_effect=OSError("smtp down"),
        ):
            response = self.invite()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(DirectorInvitation.objects.count(), 0)

    def test_manager_with_staff_permission_cannot_invite_directors(self):
        manager = User.objects.create_user(
            email="ops@bofik.test",
            password="a-long-password-3",
        )
        manager.user_permissions.add(
            Permission.objects.get(
                codename="manage_staff",
                content_type__app_label="accounts",
            ),
        )

        client = APIClient()
        client.force_authenticate(manager)

        response = client.post(
            reverse("director-invitation-list-create"),
            {"email": "boss@bofik.test"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(DirectorInvitation.objects.count(), 0)
