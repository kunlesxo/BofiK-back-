from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from .test_unit_codes import UnitCodeBase


@override_settings(SALES_CONFIRM_DEV_CODE="200110")
class DevConfirmTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.order_ = self.order_unpaid(self.create_code(quantity=10, location=self.branch_a), 2)

    def post(self, user, code):
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/v1/unitcodes/sales-orders/{self.order_.reference}/confirm-payment/"
        return client.post(url, {"confirmation_code": code}, format="json")

    def test_right_code_pays_once(self):
        self.assertEqual(self.post(self.sales_a, "000000").status_code, 400)
        self.assertEqual(self.post(self.sales_a, "200110").status_code, 200)
        self.order_.refresh_from_db()
        self.assertEqual(self.order_.payment_status, "PAID")
        self.assertEqual(self.post(self.sales_a, "200110").status_code, 400)

    def test_stock_officer_is_refused(self):
        self.assertEqual(self.post(self.stock_a, "200110").status_code, 403)

    @override_settings(SALES_CONFIRM_DEV_CODE="")
    def test_off_without_a_code(self):
        self.assertEqual(self.post(self.sales_a, "").status_code, 400)
