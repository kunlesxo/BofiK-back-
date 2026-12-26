from django.core.exceptions import ValidationError

from apps.accounts.models import CustomerProfile, User

from . import services
from .test_unit_codes import UnitCodeBase


class LiveUnitTests(UnitCodeBase):
    def test_next_unit_of_a_product_waits_until_the_first_is_sold_out(self):
        first = self.create_code(quantity=5)
        second = self.create_code(quantity=5)
        self.assertEqual(services.live_unit_for(self.branch_a, self.product), first)
        self.assertEqual([code.pk for code in services.live_units_at(self.branch_a.pk)], [first.pk])

        order = self.order(first, 5)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        first.refresh_from_db()
        self.assertEqual(first.quantity_remaining, 0)
        self.assertEqual(services.live_unit_for(self.branch_a, self.product), second)

    def test_order_cannot_draw_from_a_unit_that_is_not_live(self):
        self.create_code(quantity=5)
        second = self.create_code(quantity=5)
        with self.assertRaises(ValidationError):
            self.order_unpaid(second, 1)

    def test_cart_sells_from_the_live_unit_and_checkout_uses_it(self):
        first = self.create_code(quantity=5)
        self.create_code(quantity=5)
        cart = services.open_cart(user=self.sales_a, location_id=self.branch_a.pk, customer_name="Mama Chidi")
        services.add_to_cart(user=self.sales_a, cart_id=cart.pk, product_id=self.product.pk, quantity=3)

        summary = services.cart_summary(self.sales_a, cart.pk)
        self.assertEqual(summary["lines"][0]["unit_code"], first.code)

        order = services.checkout_cart(user=self.sales_a, cart_id=cart.pk)
        self.assertEqual(order.lines.get().unit_code, first)

    def test_cart_refuses_a_product_with_no_unit_on_sale(self):
        cart = services.open_cart(user=self.sales_a, location_id=self.branch_a.pk, customer_name="Mama Chidi")
        with self.assertRaises(ValidationError):
            services.add_to_cart(user=self.sales_a, cart_id=cart.pk, product_id=self.product.pk, quantity=1)

    def test_registered_customer_is_attached_to_the_cart_and_order(self):
        self.create_code(quantity=5)
        buyer = User.objects.create_user(email="buyer@example.com", password="TestPassword123!")
        profile = CustomerProfile.objects.create(user=buyer)
        cart = services.open_cart(user=self.sales_a, location_id=self.branch_a.pk, customer_id=profile.pk)
        self.assertEqual(cart.customer, profile)
        self.assertEqual(cart.customer_name, "buyer@example.com")

        services.add_to_cart(user=self.sales_a, cart_id=cart.pk, product_id=self.product.pk, quantity=1)
        order = services.checkout_cart(user=self.sales_a, cart_id=cart.pk)
        self.assertEqual(order.customer, profile)

    def test_walk_in_cart_needs_a_name(self):
        with self.assertRaises(ValidationError):
            services.open_cart(user=self.sales_a, location_id=self.branch_a.pk, customer_name="")
