from rest_framework.test import APIClient

from . import services
from .test_unit_codes import UnitCodeBase


class UnitCodePurchaseReferenceTests(UnitCodeBase):
    def test_unit_code_list_shows_the_purchase_order_it_came_from(self):
        procurement_user, _ = self.make_staff("procure.ref@bofik.com", "Procurement Officer", "BOF-P-2")
        submission = self.submit()
        code = services.create_unit_code(
            user=self.tech_user, purchase_id=self.purchase.pk, price_submission_id=submission.pk,
            location_id=self.branch_a.pk, quantity=5,
        )
        client = APIClient()
        client.force_authenticate(user=procurement_user)
        response = client.get("/api/v1/unitcodes/codes/")
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.json() if r["id"] == str(code.pk))
        self.assertEqual(row["purchase"], {"id": str(self.purchase.pk), "reference": self.purchase.reference})
