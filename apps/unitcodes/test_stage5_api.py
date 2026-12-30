from decimal import Decimal

from rest_framework.test import APIClient

from . import services
from .test_unit_codes import UnitCodeBase


class Stage5ApiTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()

    def uncounted(self, quantity=100):
        submission = self.submit("1000.00")
        return services.create_unit_code(
            user=self.tech_user, purchase_id=self.purchase.pk,
            price_submission_id=submission.pk, location_id=self.branch_a.pk, quantity=quantity,
        )

    def test_awaiting_count_then_count_in_over_api(self):
        code = self.uncounted(quantity=50)
        self.client.force_authenticate(user=self.stock_a)
        waiting = self.client.get("/api/v1/unitcodes/stock/awaiting-count/").json()
        self.assertEqual([c["id"] for c in waiting], [str(code.pk)])
        response = self.client.post(f"/api/v1/unitcodes/codes/{code.pk}/count/",
                                    {"counted_quantity": 48, "driver_number": "DRV-1", "plate_number": "ABC-123"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["quantity_remaining"], 48)

    def test_adjustment_request_and_approval_over_api(self):
        code = self.create_code(quantity=100)
        self.client.force_authenticate(user=self.stock_a)
        created = self.client.post(f"/api/v1/unitcodes/codes/{code.pk}/adjustments/",
                                   {"quantity_change": -4, "reason": "Torn bags"}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        adjustment_id = created.json()["id"]
        self.client.force_authenticate(user=self.gm_user)
        decided = self.client.post(f"/api/v1/unitcodes/adjustments/{adjustment_id}/decide/",
                                   {"approve": True}, format="json")
        self.assertEqual(decided.status_code, 200, decided.content)
        self.assertEqual(decided.json()["status"], "APPROVED")

    def test_opening_stock_request_then_approval_over_api(self):
        self.submit("1000.00")
        self.client.force_authenticate(user=self.stock_a)
        created = self.client.post("/api/v1/unitcodes/opening-stock/", {
            "purchase_id": str(self.purchase.pk), "location_id": str(self.branch_a.pk),
            "quantity": 20, "reason": "Shelf count at go-live",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        self.client.force_authenticate(user=self.gm_user)
        approved = self.client.post(f"/api/v1/unitcodes/opening-stock/{created.json()['id']}/decide/",
                                    {"approve": True}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(approved.json()["status"], "APPROVED")

    def test_site_summary_gives_totals_for_own_site_only(self):
        code = self.create_code(quantity=100)
        self.order_unpaid(code, 10)
        self.client.force_authenticate(user=self.stock_a)
        summary = self.client.get(f"/api/v1/unitcodes/stock/site-summary/?location={self.branch_a.pk}").json()
        self.assertEqual(summary["units_on_hand"], 100)
        self.assertEqual(summary["units_reserved"], 10)
        self.assertEqual(summary["units_available"], 90)
        self.assertEqual(summary["orders_awaiting_payment"], 1)
        other = self.client.get(f"/api/v1/unitcodes/stock/site-summary/?location={self.branch_b.pk}")
        self.assertEqual(other.status_code, 403)


class UnitCodeRecordTests(UnitCodeBase):
    def test_record_shows_purchase_price_count_sales_and_history(self):
        from rest_framework.test import APIClient
        code = self.create_code(quantity=100)
        self.order(code, 10)
        client = APIClient()
        client.force_authenticate(user=self.tech_user)
        body = client.get(f"/api/v1/unitcodes/codes/{code.pk}/").json()
        self.assertEqual(body["purchase"]["reference"], self.purchase.reference)
        self.assertEqual(body["price_submission"]["selling_price"], "1000.00")
        self.assertEqual(body["count"]["counted_quantity"], 100)
        self.assertEqual(body["sales"][0]["quantity"], 10)
        self.assertTrue(any(e["event_type"] == "CREATED" for e in body["events"]))
