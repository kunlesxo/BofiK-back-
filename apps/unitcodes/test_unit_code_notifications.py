from rest_framework.test import APIClient

from apps.notifications.models import Notification

from . import services
from .test_unit_codes import UnitCodeBase


class UnitCodeNotificationTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.procurement_user, _ = self.make_staff("procure@bofik.com", "Procurement Officer", "BOF-P-1")

    def raise_code(self, quantity=5):
        submission = self.submit()
        return services.create_unit_code(
            user=self.tech_user, purchase_id=self.purchase.pk, price_submission_id=submission.pk,
            location_id=self.branch_a.pk, quantity=quantity,
        )

    def test_raising_a_code_tells_the_branch_stock_officer_to_count_it_in(self):
        code = self.raise_code()
        note = Notification.objects.get(recipient=self.stock_a, event_type="unit_code_to_count")
        self.assertIn(code.code, note.message)
        self.assertEqual(note.object_id, str(code.pk))
        self.assertFalse(
            Notification.objects.filter(recipient=self.stock_b, event_type="unit_code_to_count").exists()
        )

    def test_raising_a_code_tells_procurement_it_exists(self):
        code = self.raise_code()
        note = Notification.objects.get(recipient=self.procurement_user, event_type="unit_code_raised")
        self.assertIn(code.code, note.message)
        self.assertIn(self.purchase.reference, note.message)

    def test_count_in_tells_the_branch_sales_officer_the_unit_is_ready_to_sell(self):
        code = self.raise_code()
        services.confirm_receipt(
            user=self.stock_a, unit_code_id=code.pk, counted_quantity=5,
            driver_number="0803 555 0100", plate_number="LSD-123-XY",
        )
        note = Notification.objects.get(recipient=self.sales_a, event_type="unit_code_on_sale")
        self.assertIn(code.code, note.message)
        self.assertFalse(
            Notification.objects.filter(recipient=self.stock_b, event_type="unit_code_on_sale").exists()
        )

    def test_procurement_officer_can_see_the_raised_code(self):
        code = self.raise_code()
        client = APIClient()
        client.force_authenticate(user=self.procurement_user)
        response = client.get("/api/v1/unitcodes/codes/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(str(code.pk), [row["id"] for row in response.json()])
