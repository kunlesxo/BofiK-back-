import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import StaffInvitation, StaffProfile, User


def png_upload(name="photo.png"):
    buffer = BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


_media_root = tempfile.mkdtemp(prefix="bofik-test-media-")


@override_settings(MEDIA_ROOT=_media_root)
class StaffInvitationFlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_media_root, ignore_errors=True)

    def setUp(self):
        self.manager = User.objects.create_superuser(
            email="manager@bofik.test",
            password="a-long-password-1",
        )
        self.group, _ = Group.objects.get_or_create(name="General Manager")

        self.client = APIClient()
        self.client.force_authenticate(self.manager)

    def create_code(self, email="new.staff@bofik.test"):
        response = self.client.post(
            reverse("staff-invitation-list-create"),
            {"email": email, "role_id": self.group.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["token"]

    def verify(self, code):
        return APIClient().post(
            reverse("staff-invitation-verify"),
            {"token": code},
            format="json",
        )

    def accept(self, code, **extra):
        data = {
            "token": code,
            "first_name": "Ada",
            "last_name": "Okafor",
            "password": "a-long-password-2",
            **extra,
        }
        return APIClient().post(
            reverse("staff-invitation-accept"),
            data,
            format="multipart",
        )

    def test_code_is_returned_once_and_never_listed(self):
        code = self.create_code()

        self.assertRegex(code, r"^[A-Z2-9]{5}-[A-Z2-9]{5}$")

        listing = self.client.get(reverse("staff-invitation-list-create"))
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data), 1)
        self.assertNotIn("token", listing.data[0])
        self.assertEqual(listing.data[0]["status"], "PENDING")

    def test_verify_accepts_typed_variations_of_the_code(self):
        code = self.create_code()
        typed = code.replace("-", "").lower()

        response = self.verify(typed)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], "new.staff@bofik.test")
        self.assertEqual(response.data["role_name"], "General Manager")

    def test_accept_creates_one_staff_account_with_photo_and_uses_code_once(self):
        code = self.create_code()

        response = self.accept(code, photo=png_upload(), phone_number="08000000000")

        self.assertEqual(response.status_code, 201, response.data)

        user = User.objects.get(email="new.staff@bofik.test")
        self.assertTrue(user.check_password("a-long-password-2"))
        self.assertTrue(user.groups.filter(pk=self.group.pk).exists())

        staff = StaffProfile.objects.get(user=user)
        self.assertTrue(staff.employee_number.startswith("BFK"))
        self.assertEqual(staff.created_by, self.manager)
        self.assertTrue(staff.photo.name.startswith("profiles/staff/"))

        invitation = StaffInvitation.objects.get(email="new.staff@bofik.test")
        self.assertEqual(invitation.status, StaffInvitation.Status.ACCEPTED)
        self.assertEqual(invitation.accepted_user, user)

        again = self.accept(code)
        self.assertEqual(again.status_code, 400)
        self.assertEqual(User.objects.filter(email="new.staff@bofik.test").count(), 1)

    def test_expired_code_is_rejected(self):
        code = self.create_code()
        StaffInvitation.objects.update(
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        self.assertEqual(self.verify(code).status_code, 400)
        self.assertEqual(self.accept(code).status_code, 400)

    def test_revoked_code_is_rejected(self):
        code = self.create_code()
        invitation = StaffInvitation.objects.get()

        revoke = self.client.post(
            reverse("staff-invitation-revoke", args=[invitation.pk]),
        )
        self.assertEqual(revoke.status_code, 200)
        self.assertEqual(revoke.data["status"], "REVOKED")

        self.assertEqual(self.verify(code).status_code, 400)

    def test_only_one_pending_code_per_email(self):
        self.create_code()

        response = self.client.post(
            reverse("staff-invitation-list-create"),
            {"email": "new.staff@bofik.test", "role_id": self.group.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_anonymous_user_cannot_create_codes(self):
        response = APIClient().post(
            reverse("staff-invitation-list-create"),
            {"email": "x@bofik.test", "role_id": self.group.pk},
            format="json",
        )

        self.assertIn(response.status_code, (401, 403))

    def test_only_a_superuser_can_invite_an_owner(self):
        owner_group, _ = Group.objects.get_or_create(name="Owner / Director")

        manager = User.objects.create_user(
            email="ops@bofik.test",
            password="a-long-password-3",
        )
        StaffProfile.objects.create(
            user=manager,
            employee_number="BFK000001",
            department="Operations",
            job_title="Operations Manager",
            date_joined=timezone.localdate(),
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
            reverse("staff-invitation-list-create"),
            {"email": "boss@bofik.test", "role_id": owner_group.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("role_id", response.data)
