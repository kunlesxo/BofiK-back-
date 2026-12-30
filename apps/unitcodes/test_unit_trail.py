from .serializers import UnitCodeRecordSerializer
from .test_unit_codes import UnitCodeBase


class UnitTrailTests(UnitCodeBase):
    def test_record_shows_order_customer_and_payments(self):
        code = self.create_code(quantity=10, location=self.branch_a)
        order = self.order_unpaid(code, 2)
        data = UnitCodeRecordSerializer(code).data
        self.assertEqual(data["sales"][0]["order"], order.reference)
        self.assertEqual(data["sales"][0]["other_items"], [])
        self.assertEqual(data["sales"][0]["payments"], [])
        self.assertEqual(data["transactions"], [])
