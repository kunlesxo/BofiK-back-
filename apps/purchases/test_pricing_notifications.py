from rest_framework.test import APIClient

from apps.notifications.models import Notification

from . import services
from .test_purchases import PurchaseBase


class PricingNotificationTests(PurchaseBase):
    def test_operations_manager_can_see_the_price_waiting_for_approval(self):
        purchase = self.record()
        services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        api = APIClient()
        api.force_authenticate(user=self.ops)
        body = api.get("/api/v1/purchases/purchases/").json()
        self.assertEqual(body[0]["pending_price"]["selling_price"], "1000.00")
        self.assertIsNone(body[0]["active_price"])


    def test_approved_price_tells_the_technology_room_to_create_the_code(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.approve_price(user=self.ops, submission_id=submission.pk)
        note = Notification.objects.get(recipient=self.tech, event_type="unit_code_ready")
        self.assertIn(purchase.reference, note.message)

    def test_rejected_price_goes_back_to_finance_with_the_reason(self):
        purchase = self.record()
        submission = services.submit_price(user=self.finance, purchase_id=purchase.pk, selling_price="1000.00")
        services.reject_price(user=self.ops, submission_id=submission.pk, reason="Too low for Lagos")
        note = Notification.objects.get(recipient=self.finance, event_type="price_rejected")
        self.assertIn("Too low for Lagos", note.message)
