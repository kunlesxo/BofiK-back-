from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from . import services
from .models import OpeningStockRequest, StockAdjustment, UnitCode, UnitCodeEvent
from .test_unit_codes import UnitCodeBase


class ReceivingTests(UnitCodeBase):
    def uncounted(self, quantity=100, location=None):
        submission = self.submit("1000.00")
        return services.create_unit_code(
            user=self.tech_user, purchase_id=self.purchase.pk,
            price_submission_id=submission.pk,
            location_id=(location or self.branch_a).pk, quantity=quantity,
        )

    def test_stock_cannot_be_sold_until_it_is_counted_in(self):
        code = self.uncounted()
        with self.assertRaises(ValidationError):
            self.order_unpaid(code, 5)
        with self.assertRaises(ValidationError):
            services.add_to_cart(
                user=self.sales_a, cart_id=services.open_cart(
                    user=self.sales_a, location_id=self.branch_a.pk, customer_name="A").pk,
                product_id=code.product_id, quantity=5,
            )

    def test_full_count_makes_stock_sellable(self):
        code = self.uncounted(quantity=100)
        services.confirm_receipt(user=self.stock_a, unit_code_id=code.pk, counted_quantity=100, driver_number="DRV-1", plate_number="ABC-123")
        code.refresh_from_db()
        self.assertIsNotNone(code.receipt_confirmed_at)
        self.assertEqual(code.counted_quantity, 100)
        self.assertEqual(self.order_unpaid(code, 5).total_amount, Decimal("5000.00"))

    def test_short_count_is_recorded_as_a_shortage_on_receipt(self):
        code = self.uncounted(quantity=100)
        services.confirm_receipt(user=self.stock_a, unit_code_id=code.pk, counted_quantity=94, driver_number="DRV-1", plate_number="ABC-123")
        code.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 94)
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.SHORTAGE, quantity_change=-6).exists())

    def test_count_above_what_was_received_is_refused(self):
        code = self.uncounted(quantity=100)
        with self.assertRaises(ValidationError):
            services.confirm_receipt(user=self.stock_a, unit_code_id=code.pk, counted_quantity=101, driver_number="DRV-1", plate_number="ABC-123")

    def test_stock_is_counted_once(self):
        code = self.uncounted(quantity=10)
        services.confirm_receipt(user=self.stock_a, unit_code_id=code.pk, counted_quantity=10, driver_number="DRV-1", plate_number="ABC-123")
        with self.assertRaises(ValidationError):
            services.confirm_receipt(user=self.stock_a, unit_code_id=code.pk, counted_quantity=10, driver_number="DRV-1", plate_number="ABC-123")

    def test_only_stock_keepers_at_that_location_can_count(self):
        code = self.uncounted(quantity=10, location=self.branch_a)
        with self.assertRaises(PermissionDenied):
            services.confirm_receipt(user=self.stock_b, unit_code_id=code.pk, counted_quantity=10, driver_number="DRV-1", plate_number="ABC-123")
        with self.assertRaises(PermissionDenied):
            services.confirm_receipt(user=self.sales_a, unit_code_id=code.pk, counted_quantity=10, driver_number="DRV-1", plate_number="ABC-123")


class AdjustmentTests(UnitCodeBase):
    def test_adjustment_needs_a_second_person_to_approve(self):
        code = self.create_code(quantity=100)
        adjustment = services.request_adjustment(user=self.stock_a, unit_code_id=code.pk,
                                                 quantity_change=-3, reason="Found torn bags")
        with self.assertRaises(PermissionDenied):
            services.decide_adjustment(user=self.stock_a, adjustment_id=adjustment.pk, approve=True)

        services.decide_adjustment(user=self.gm_user, adjustment_id=adjustment.pk, approve=True)
        code.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 97)
        self.assertTrue(code.events.filter(event_type=UnitCodeEvent.EventType.ADJUSTMENT, quantity_change=-3).exists())

    def test_rejected_adjustment_changes_nothing(self):
        code = self.create_code(quantity=100)
        adjustment = services.request_adjustment(user=self.stock_a, unit_code_id=code.pk,
                                                 quantity_change=-10, reason="Count error?")
        services.decide_adjustment(user=self.gm_user, adjustment_id=adjustment.pk, approve=False, notes="Recount")
        code.refresh_from_db()
        adjustment.refresh_from_db()
        self.assertEqual(code.quantity_remaining, 100)
        self.assertEqual(adjustment.status, StockAdjustment.Status.REJECTED)

    def test_cannot_request_taking_off_more_than_is_available(self):
        code = self.create_code(quantity=100)
        self.order_unpaid(code, 95)
        with self.assertRaises(ValidationError):
            services.request_adjustment(user=self.stock_a, unit_code_id=code.pk,
                                        quantity_change=-10, reason="Missing")

    def test_positive_adjustment_raises_received_and_remaining_together(self):
        code = self.create_code(quantity=100)
        adjustment = services.request_adjustment(user=self.stock_a, unit_code_id=code.pk,
                                                 quantity_change=5, reason="Extra bags found on pallet")
        services.decide_adjustment(user=self.gm_user, adjustment_id=adjustment.pk, approve=True)
        code.refresh_from_db()
        self.assertEqual((code.quantity_received, code.quantity_remaining), (105, 105))


class OpeningStockTests(UnitCodeBase):
    def test_opening_stock_is_counted_and_issued_only_after_approval(self):
        self.submit("1000.00")
        request = services.request_opening_stock(
            user=self.stock_a, purchase_id=self.purchase.pk, location_id=self.branch_a.pk,
            quantity=40, reason="Stock on shelf at go-live",
        )
        self.assertEqual(UnitCode.objects.filter(origin=UnitCode.Origin.OPENING_STOCK).count(), 0)

        services.decide_opening_stock(user=self.gm_user, request_id=request.pk, approve=True)
        request.refresh_from_db()
        code = request.unit_code
        self.assertEqual(code.origin, UnitCode.Origin.OPENING_STOCK)
        self.assertEqual(code.quantity_remaining, 40)
        self.assertIsNotNone(code.receipt_confirmed_at)
        self.assertEqual(code.cost_per_unit, Decimal("900.0000"))
        self.assertEqual(self.order_unpaid(code, 2).total_amount, Decimal("2000.00"))

    def test_opening_stock_cannot_be_issued_without_an_active_price(self):
        request = services.request_opening_stock(
            user=self.stock_a, purchase_id=self.purchase.pk, location_id=self.branch_a.pk,
            quantity=40, reason="Shelf count",
        )
        with self.assertRaises(ValidationError):
            services.decide_opening_stock(user=self.gm_user, request_id=request.pk, approve=True)

    def test_requester_cannot_approve_their_own_opening_stock(self):
        self.submit("1000.00")
        request = services.request_opening_stock(
            user=self.stock_a, purchase_id=self.purchase.pk, location_id=self.branch_a.pk,
            quantity=10, reason="Shelf count",
        )
        with self.assertRaises(PermissionDenied):
            services.decide_opening_stock(user=self.stock_a, request_id=request.pk, approve=True)
        self.assertEqual(OpeningStockRequest.objects.get(pk=request.pk).status, "PENDING")
