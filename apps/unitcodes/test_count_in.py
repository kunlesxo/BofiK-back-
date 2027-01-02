from django.core.exceptions import ValidationError

from . import services
from .models import UnitCodeEvent
from .test_unit_codes import UnitCodeBase

Event = UnitCodeEvent.EventType


class CountInTests(UnitCodeBase):
    def uncounted_code(self, quantity=5):
        submission = self.submit()
        return services.create_unit_code(
            user=self.tech_user, purchase_id=self.purchase.pk, price_submission_id=submission.pk,
            location_id=self.branch_a.pk, quantity=quantity,
        )

    def test_count_in_records_driver_and_plate_on_the_code_and_its_history(self):
        code = self.uncounted_code()
        services.confirm_receipt(
            user=self.stock_a, unit_code_id=code.pk, counted_quantity=5,
            driver_number="0803 555 0100", plate_number="LSD-123-XY",
        )
        code.refresh_from_db()
        self.assertEqual(code.receipt_driver_number, "0803 555 0100")
        self.assertEqual(code.receipt_plate_number, "LSD-123-XY")
        event = code.events.get(event_type=Event.RECEIPT_CONFIRMED)
        self.assertIn("driver 0803 555 0100", event.reason)
        self.assertIn("plate LSD-123-XY", event.reason)

    def test_count_in_needs_driver_and_plate(self):
        code = self.uncounted_code()
        with self.assertRaises(ValidationError) as blank_driver:
            services.confirm_receipt(
                user=self.stock_a, unit_code_id=code.pk, counted_quantity=5,
                driver_number="   ", plate_number="LSD-123-XY",
            )
        self.assertIn("driver_number", blank_driver.exception.message_dict)
        with self.assertRaises(ValidationError) as blank_plate:
            services.confirm_receipt(
                user=self.stock_a, unit_code_id=code.pk, counted_quantity=5,
                driver_number="0803 555 0100", plate_number="",
            )
        self.assertIn("plate_number", blank_plate.exception.message_dict)
        code.refresh_from_db()
        self.assertIsNone(code.receipt_confirmed_at)

    def test_uncounted_unit_does_not_hold_up_a_counted_one(self):
        waiting = self.uncounted_code(quantity=5)
        counted = self.create_code(quantity=10)
        self.assertEqual(services.live_unit_for(self.branch_a, self.product).pk, counted.pk)
        self.assertEqual([c.pk for c in services.live_units_at(self.branch_a.pk)], [counted.pk])
        with self.assertRaises(ValidationError):
            services.create_sales_order(
                user=self.sales_a, location_id=self.branch_a.pk, customer_name="Mama Chidi",
                lines=[{"unit_code_id": str(waiting.pk), "quantity": 1}],
            )
        services.confirm_receipt(
            user=self.stock_a, unit_code_id=waiting.pk, counted_quantity=5,
            driver_number="0803 555 0100", plate_number="LSD-123-XY",
        )
        self.assertEqual(services.live_unit_for(self.branch_a, self.product).pk, waiting.pk)
