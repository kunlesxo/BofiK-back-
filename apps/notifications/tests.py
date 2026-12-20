from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StaffProfile, User
from apps.accounts.tests import PASSWORD, DirectorTestBase
from apps.inventory.models import (
    InventoryBalance,
    InventoryTransfer,
    InventoryTransferDispatch,
)
from apps.locations.models import (
    OrganizationalLocation,
    StaffLocationAssignment,
)
from apps.notifications.models import Notification
from apps.products.models import Brand, Product, UnitOfMeasure


class NotificationTestBase(DirectorTestBase):
    def setUp(self):
        super().setUp()
        cache.clear()

        self.director_a = self.make_staff("Owner / Director")
        self.director_b = self.make_staff("Owner / Director")
        self.user_a = self.director_a.user
        self.user_b = self.director_b.user

    def inbox(self, user):
        return Notification.objects.filter(recipient=user)

    def make_product(self, wholesale="1000.00", retail="1200.00"):
        unit, _ = UnitOfMeasure.objects.get_or_create(
            code="CARTON", defaults={"name": "Carton"}
        )
        brand = Brand.objects.create(
            code="GP", name="Golden Penny", created_by=self.user_a
        )

        return Product.objects.create(
            sku="GP-FLOUR-50",
            name="Golden Penny Flour 50kg",
            brand=brand,
            base_unit=unit,
            wholesale_price=Decimal(wholesale),
            retail_price=Decimal(retail),
            created_by=self.user_a,
        )

    def patch_product(self, product, payload):
        return self.client.patch(
            reverse("product-detail", args=[product.pk]),
            payload,
            format="json",
        )


class ProductNotificationTests(NotificationTestBase):
    def test_price_change_by_staff_reaches_both_directors(self):
        manager = self.make_staff("Inventory Manager")
        product = self.make_product()
        self.act_as(manager)

        response = self.patch_product(
            product, {"wholesale_price": "1100.00"}
        )

        self.assertEqual(response.status_code, 200)

        for user in (self.user_a, self.user_b):
            note = self.inbox(user).get()
            self.assertEqual(note.event_type, "product.price_changed")
            self.assertEqual(note.severity, "IMPORTANT")
            self.assertEqual(note.category, "PRODUCTS")
            self.assertIn("₦1,000.00", note.message)
            self.assertIn("₦1,100.00", note.message)
            self.assertIn("Golden Penny Flour 50kg", note.message)
            self.assertEqual(note.actor_id, manager.user_id)
            self.assertEqual(
                note.metadata["wholesale_price"],
                {"old": "1000.00", "new": "1100.00"},
            )

    def test_director_is_not_notified_about_their_own_change(self):
        product = self.make_product()
        self.act_as(self.director_a)

        self.patch_product(product, {"retail_price": "1300.00"})

        self.assertEqual(self.inbox(self.user_a).count(), 0)
        self.assertEqual(self.inbox(self.user_b).count(), 1)

    def test_update_without_price_or_status_change_is_silent(self):
        manager = self.make_staff("Inventory Manager")
        product = self.make_product()
        self.act_as(manager)

        response = self.patch_product(
            product,
            {"description": "Now with a new description"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Notification.objects.count(), 0)

    def test_same_price_resubmitted_is_silent(self):
        manager = self.make_staff("Inventory Manager")
        product = self.make_product()
        self.act_as(manager)

        self.patch_product(product, {"wholesale_price": "1000.00"})

        self.assertEqual(Notification.objects.count(), 0)

    def test_status_change_is_notified(self):
        manager = self.make_staff("Inventory Manager")
        product = self.make_product()
        self.act_as(manager)

        self.patch_product(product, {"status": "INACTIVE"})

        self.assertEqual(
            self.inbox(self.user_a).get().event_type,
            "product.status_changed",
        )

    def test_new_product_and_brand_are_notified(self):
        manager = self.make_staff("Inventory Manager")
        unit, _ = UnitOfMeasure.objects.get_or_create(
            code="BAG", defaults={"name": "Bag"}
        )
        self.act_as(manager)

        brand = self.client.post(
            reverse("brand-list"),
            {"code": "DG", "name": "Dangote"},
            format="json",
        )
        self.assertEqual(brand.status_code, 201, brand.data)

        product = self.client.post(
            reverse("product-list"),
            {
                "sku": "DG-SUGAR-50",
                "name": "Dangote Sugar 50kg",
                "brand": brand.data["id"],
                "base_unit": unit.pk,
                "wholesale_price": "5000.00",
                "retail_price": "5500.00",
            },
            format="json",
        )
        self.assertEqual(product.status_code, 201, product.data)

        types = set(
            self.inbox(self.user_a).values_list("event_type", flat=True)
        )
        self.assertEqual(types, {"brand.created", "product.created"})

    def test_notification_failure_never_breaks_the_price_change(self):
        manager = self.make_staff("Inventory Manager")
        product = self.make_product()
        self.act_as(manager)

        with mock.patch.object(
            Notification.objects,
            "bulk_create",
            side_effect=RuntimeError("boom"),
        ):
            response = self.patch_product(
                product, {"wholesale_price": "1500.00"}
            )

        self.assertEqual(response.status_code, 200)
        product.refresh_from_db()
        self.assertEqual(product.wholesale_price, Decimal("1500.00"))
        self.assertEqual(Notification.objects.count(), 0)


class StaffAndSecurityNotificationTests(NotificationTestBase):
    def test_staff_suspension_notifies_directors(self):
        manager = self.make_staff("General Manager")
        officer = self.make_staff("Stock Officer")
        self.act_as(manager)

        response = self.client.post(
            self.status_url(officer), {"action": "SUSPEND"}, format="json"
        )

        self.assertEqual(response.status_code, 200)

        note = self.inbox(self.user_a).get()
        self.assertEqual(note.event_type, "staff.suspended")
        self.assertEqual(note.severity, "IMPORTANT")
        self.assertEqual(note.category, "STAFF")

    def test_blocked_attempt_on_a_director_alerts_both_directors(self):
        manager = self.make_staff("General Manager")
        self.act_as(manager)

        response = self.client.post(
            self.status_url(self.director_a),
            {"action": "SUSPEND"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

        for user in (self.user_a, self.user_b):
            note = self.inbox(user).get()
            self.assertEqual(
                note.event_type, "security.director_change_blocked"
            )
            self.assertEqual(note.severity, "CRITICAL")
            self.assertEqual(note.category, "SECURITY")

    def test_director_invitation_events(self):
        # Director A invites someone: the other Director is told.
        self.director_b.status = StaffProfile.Status.SUSPENDED
        self.director_b.save(update_fields=["status"])
        self.user_b.is_active = False
        self.user_b.save(update_fields=["is_active"])

        # With B inactive there is room for a new Director; reactivate B
        # later so there is someone to receive the alerts.
        self.client.force_authenticate(user=self.user_a)
        response = self.client.post(
            reverse("director-invitation-list-create"),
            {"email": "new@bofik.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)

        # B comes back; now the join event has two recipients to check.
        self.director_b.status = StaffProfile.Status.ACTIVE
        self.director_b.save(update_fields=["status"])
        self.user_b.is_active = True
        self.user_b.save(update_fields=["is_active"])
        self.user_b = User.objects.get(pk=self.user_b.pk)

    def test_new_director_joining_alerts_the_existing_director(self):
        import re

        from apps.accounts.test_director_invitations import STRONG_PASSWORD

        # Only A is active, so there is room for one more Director.
        self.director_b.delete()
        self.user_b.delete()

        self.client.force_authenticate(user=self.user_a)
        self.client.post(
            reverse("director-invitation-list-create"),
            {"email": "new@bofik.com"},
            format="json",
        )
        token = re.search(r"token=([\w-]+)", mail.outbox[-1].body).group(1)

        self.client.force_authenticate(user=None)
        response = self.client.post(
            reverse("director-invitation-accept"),
            {
                "token": token,
                "password": STRONG_PASSWORD,
                "first_name": "Ada",
                "last_name": "Obi",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)

        joined = self.inbox(self.user_a).get(event_type="director.joined")
        self.assertEqual(joined.severity, "CRITICAL")
        self.assertIn("Ada Obi", joined.message)

        new_user = User.objects.get(email="new@bofik.com")
        self.assertFalse(self.inbox(new_user).exists())


class LocationNotificationTests(NotificationTestBase):
    def test_new_head_office_notifies_the_other_director(self):
        self.act_as(self.director_a)

        response = self.client.post(
            reverse("location-list-create"),
            {
                "code": "HO-001",
                "name": "Bofik Head Office",
                "location_type": "HEAD_OFFICE",
                "address": "1 Marina",
                "city": "Lagos",
                "state": "Lagos",
                "country": "Nigeria",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.inbox(self.user_a).count(), 0)

        note = self.inbox(self.user_b).get()
        self.assertEqual(note.event_type, "location.created")
        self.assertEqual(note.category, "LOCATIONS")
        self.assertIn("Bofik Head Office", note.message)


class TransferNotificationTests(NotificationTestBase):
    def setUp(self):
        super().setUp()

        self.act_as(self.director_a)
        self.head_office = self._create_location(
            "HO-001", "Head Office", "HEAD_OFFICE"
        )
        self.warehouse = self._create_location(
            "WH-001", "Lagos Warehouse", "WAREHOUSE"
        )
        self.branch = self._create_location(
            "BR-001", "Ikeja Branch", "BRANCH"
        )
        Notification.objects.all().delete()

        self.keeper = self.make_staff("Warehouse Manager")

        for location, kind in (
            (self.warehouse, "PRIMARY"),
            (self.branch, "ADDITIONAL"),
        ):
            StaffLocationAssignment.objects.create(
                staff=self.keeper,
                location=location,
                assignment_type=kind,
                status="ACTIVE",
                start_date=self.today,
                assigned_by=self.user_a,
            )

    def _create_location(self, code, name, location_type):
        payload = {
            "code": code,
            "name": name,
            "location_type": location_type,
            "address": "Address",
            "city": "Lagos",
            "state": "Lagos",
            "country": "Nigeria",
        }

        if location_type != "HEAD_OFFICE":
            payload["parent_id"] = str(self.head_office.pk)

        response = self.client.post(
            reverse("location-list-create"), payload, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)

        return OrganizationalLocation.objects.get(code=code)

    def test_creating_a_transfer_notifies_both_directors(self):
        product = self.make_product()

        # Stock is normally entered by a later feature (procurement /
        # opening stock); seed a balance directly for this test.
        InventoryBalance.objects.create(
            product=product,
            location=self.warehouse,
            quantity_on_hand=Decimal("100"),
        )

        self.act_as(self.keeper)

        response = self.client.post(
            reverse("inventory:transfer-list-create"),
            {
                "source_location": str(self.warehouse.pk),
                "destination_location": str(self.branch.pk),
                "lines": [
                    {"product": str(product.pk), "quantity": "10"}
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)

        for user in (self.user_a, self.user_b):
            note = self.inbox(user).get()
            self.assertEqual(note.event_type, "transfer.created")
            self.assertEqual(note.category, "INVENTORY")
            self.assertIn("Lagos Warehouse", note.message)
            self.assertIn("Ikeja Branch", note.message)


    # ---------- full lifecycle ----------

    def _create_and_dispatch(self, quantity="10"):
        product = self.make_product()
        InventoryBalance.objects.create(
            product=product,
            location=self.warehouse,
            quantity_on_hand=Decimal("100"),
        )
        self.act_as(self.keeper)

        created = self.client.post(
            reverse("inventory:transfer-list-create"),
            {
                "source_location": str(self.warehouse.pk),
                "destination_location": str(self.branch.pk),
                "lines": [
                    {"product": str(product.pk), "quantity": quantity}
                ],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)

        transfer = InventoryTransfer.objects.get(
            pk=created.data["transfer_id"]
        )
        line = transfer.transaction.lines.get()

        dispatched = self.client.post(
            reverse(
                "inventory:transfer-dispatch", args=[transfer.pk]
            ),
            {
                "lines": [
                    {
                        "transaction_line": str(line.pk),
                        "quantity_dispatched": quantity,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(dispatched.status_code, 201, dispatched.data)

        dispatch = InventoryTransferDispatch.objects.get(
            pk=dispatched.data["dispatch_id"]
        )

        return transfer, dispatch, dispatch.lines.get()

    def _receive(self, dispatch, dispatch_line, received, accepted, rejected):
        return self.client.post(
            reverse("inventory:transfer-receipt", args=[dispatch.pk]),
            {
                "lines": [
                    {
                        "dispatch_line": str(dispatch_line.pk),
                        "quantity_received": received,
                        "quantity_accepted": accepted,
                        "quantity_rejected": rejected,
                        "quantity_damaged": "0",
                    }
                ]
            },
            format="json",
        )

    def test_dispatch_and_clean_receipt_are_notified(self):
        transfer, dispatch, dispatch_line = self._create_and_dispatch()

        response = self._receive(
            dispatch, dispatch_line, "10", "10", "0"
        )
        self.assertEqual(response.status_code, 201, response.data)

        events = list(
            self.inbox(self.user_a)
            .order_by("created_at")
            .values_list("event_type", flat=True)
        )
        self.assertEqual(
            events,
            [
                "transfer.created",
                "transfer.dispatched",
                "transfer.received",
            ],
        )

        received = self.inbox(self.user_a).get(
            event_type="transfer.received"
        )
        self.assertIn(transfer.transaction.reference, received.message)
        self.assertIn("Lagos Warehouse to Ikeja Branch", received.message)

    def test_receipt_with_rejected_stock_raises_an_alert(self):
        transfer, dispatch, dispatch_line = self._create_and_dispatch()

        response = self._receive(dispatch, dispatch_line, "10", "8", "2")
        self.assertEqual(response.status_code, 201, response.data)

        alert = self.inbox(self.user_b).get(
            event_type="transfer.exception_opened"
        )
        self.assertEqual(alert.severity, "IMPORTANT")
        self.assertEqual(alert.metadata["exceptions"], 1)
        self.assertFalse(
            self.inbox(self.user_b)
            .filter(event_type="transfer.received")
            .exists()
        )


class NotificationAPITests(NotificationTestBase):
    def make_notes(self, user, count, **extra):
        for index in range(count):
            Notification.objects.create(
                event_id="00000000-0000-0000-0000-000000000001",
                recipient=user,
                event_type="test.event",
                category=extra.get("category", "PRODUCTS"),
                title=f"Note {index}",
                message="Something happened.",
            )

    def test_user_sees_only_their_own_notifications(self):
        self.make_notes(self.user_a, 2)
        self.make_notes(self.user_b, 3)
        self.act_as(self.director_a)

        data = self.client.get(reverse("notification-list")).data

        self.assertEqual(data["count"], 2)
        self.assertEqual(data["unread_count"], 2)
        self.assertEqual(len(data["results"]), 2)

    def test_list_requires_authentication(self):
        self.client.force_authenticate(user=None)

        self.assertEqual(
            self.client.get(reverse("notification-list")).status_code,
            401,
        )

    def test_unread_count_and_mark_read(self):
        self.make_notes(self.user_a, 3)
        self.act_as(self.director_a)

        url = reverse("notification-unread-count")
        self.assertEqual(self.client.get(url).data["unread_count"], 3)

        note = self.inbox(self.user_a).first()
        response = self.client.post(
            reverse("notification-read", args=[note.id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["is_read"])
        self.assertEqual(self.client.get(url).data["unread_count"], 2)

    def test_cannot_mark_someone_elses_notification(self):
        self.make_notes(self.user_b, 1)
        other = self.inbox(self.user_b).get()
        self.act_as(self.director_a)

        response = self.client.post(
            reverse("notification-read", args=[other.id])
        )

        self.assertEqual(response.status_code, 404)
        other.refresh_from_db()
        self.assertIsNone(other.read_at)

    def test_mark_all_read_only_touches_own_notifications(self):
        self.make_notes(self.user_a, 3)
        self.make_notes(self.user_b, 2)
        self.act_as(self.director_a)

        response = self.client.post(reverse("notification-read-all"))

        self.assertEqual(response.data["marked"], 3)
        self.assertEqual(
            self.inbox(self.user_b).filter(read_at__isnull=True).count(), 2
        )

    def test_filters_and_pagination(self):
        self.make_notes(self.user_a, 3, category="PRODUCTS")
        self.make_notes(self.user_a, 2, category="STAFF")
        first = self.inbox(self.user_a).first()
        first.read_at = timezone.now() - timedelta(minutes=1)
        first.save(update_fields=["read_at"])
        self.act_as(self.director_a)
        url = reverse("notification-list")

        staff = self.client.get(url, {"category": "staff"}).data
        self.assertEqual(staff["count"], 2)

        unread = self.client.get(url, {"unread": "true"}).data
        self.assertEqual(unread["count"], 4)

        page = self.client.get(url, {"limit": 2, "offset": 2}).data
        self.assertEqual(page["count"], 5)
        self.assertEqual(len(page["results"]), 2)

    def test_ordinary_staff_can_read_their_own_empty_inbox(self):
        officer = self.make_staff("Stock Officer")
        self.act_as(officer)

        data = self.client.get(reverse("notification-list")).data

        self.assertEqual(data["count"], 0)
