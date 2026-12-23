from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from . import services
from .models import SalesOrder, UnitCodeEvent
from .test_unit_codes import UnitCodeBase


class ActivityFeedTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.code_a = self.create_code(quantity=100, location=self.branch_a)
        self.code_b = self.create_code(quantity=50, location=self.branch_b)

    def test_network_viewer_sees_every_branch_and_branch_staff_see_only_theirs(self):
        order = self.order(self.code_a, 5)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        network = services.activity_feed(self.gm_user)
        self.assertIn(
            ("SALE_RELEASED", "EGB"),
            {(e["event_type"], e["location"]["code"]) for e in network},
        )

        branch_b_view = services.activity_feed(self.stock_b)
        self.assertTrue(branch_b_view)
        self.assertTrue(all(e["location"]["code"] == "ABL" for e in branch_b_view))
        self.assertFalse(any(e["event_type"] == "SALE_RELEASED" for e in branch_b_view))

    def test_since_returns_only_events_after_the_moment(self):
        cutoff = timezone.now()
        order = self.order(self.code_a, 3)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        newer = services.activity_feed(self.gm_user, since=cutoff)
        self.assertTrue(newer)
        self.assertFalse(any(e["event_type"] == "CREATED" for e in newer))
        for event in newer:
            self.assertGreater(UnitCodeEvent.objects.get(pk=event["id"]).created_at, cutoff)

    def test_limit_caps_the_number_of_rows(self):
        self.assertLessEqual(len(services.activity_feed(self.gm_user, limit=2)), 2)

    def test_since_pages_a_burst_in_order_without_gaps(self):
        cutoff = timezone.now()
        # Write the events directly: this test is about paging, not role permissions.
        for price in range(10, 17):
            services._record(
                self.code_a,
                UnitCodeEvent.EventType.PRICE_CHANGED,
                self.gm_user,
                old=str(price - 1),
                new=str(price),
            )
        expected = list(
            UnitCodeEvent.objects.filter(created_at__gt=cutoff)
            .order_by("created_at", "pk")
            .values_list("pk", flat=True)
        )
        self.assertGreater(len(expected), 2)

        seen, cursor = [], cutoff
        while True:
            batch = services.activity_feed(self.gm_user, since=cursor, limit=2)
            if not batch:
                break
            seen.extend(reversed(batch))
            cursor = UnitCodeEvent.objects.get(pk=batch[0]["id"]).created_at

        self.assertEqual([int(row["id"]) for row in seen], expected)

    def test_location_filter_narrows_to_one_branch(self):
        rows = services.activity_feed(self.gm_user, location_id=self.branch_b.pk)
        self.assertTrue(rows)
        self.assertTrue(all(e["location"]["code"] == "ABL" for e in rows))


class DailySalesReportTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.code_a = self.create_code(quantity=100, location=self.branch_a)

    def test_released_units_are_listed_with_branch_and_product_totals(self):
        order = self.order(self.code_a, 5)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        report = services.daily_sales_report(self.gm_user)

        self.assertEqual(report["totals"]["units"], 5)
        self.assertEqual(report["totals"]["value"], str(order.total_amount))
        self.assertEqual(len(report["sales"]), 1)
        sale = report["sales"][0]
        self.assertEqual(sale["reference"], order.reference)
        self.assertEqual(sale["quantity"], 5)
        self.assertEqual(sale["unit_code"], self.code_a.code)
        self.assertEqual(sale["unit_code_id"], str(self.code_a.pk))
        self.assertEqual(report["by_branch"][0]["code"], "EGB")
        self.assertEqual(report["by_product"][0]["product"], self.product.name)

    def test_unreleased_orders_are_not_in_the_report(self):
        self.order_unpaid(self.code_a, 4)
        self.assertEqual(services.daily_sales_report(self.gm_user)["sales"], [])

    def test_paid_but_unreleased_orders_count_on_the_day_they_were_paid(self):
        order = self.order(self.code_a, 3)

        report = services.daily_sales_report(self.gm_user)

        self.assertEqual(report["totals"]["units"], 3)
        self.assertEqual(report["totals"]["value"], str(order.total_amount))
        sale = report["sales"][0]
        self.assertEqual(sale["status"], SalesOrder.Status.PENDING)
        self.assertIsNone(sale["released_at"])
        self.assertIsNone(sale["released_by"])

    def test_a_sale_counts_on_its_payment_day_not_its_release_day(self):
        order = self.order(self.code_a, 2)
        yesterday = timezone.now() - timedelta(days=1)
        SalesOrder.objects.filter(pk=order.pk).update(paid_at=yesterday)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        self.assertEqual(services.daily_sales_report(self.gm_user)["sales"], [])
        yesterday_report = services.daily_sales_report(self.gm_user, day=timezone.localdate(yesterday))
        self.assertEqual(yesterday_report["totals"]["units"], 2)
        self.assertEqual(yesterday_report["sales"][0]["status"], SalesOrder.Status.RELEASED)

    def test_branch_staff_only_see_their_own_branch(self):
        order = self.order(self.code_a, 2)
        services.release_sales_order(user=self.stock_a, reference=order.reference)

        report = services.daily_sales_report(self.stock_b)

        self.assertEqual(report["sales"], [])
        self.assertEqual(report["totals"]["units"], 0)

    def test_other_days_are_empty(self):
        order = self.order(self.code_a, 2)
        services.release_sales_order(user=self.stock_a, reference=order.reference)
        yesterday = timezone.localdate() - timedelta(days=1)
        self.assertEqual(services.daily_sales_report(self.gm_user, day=yesterday)["sales"], [])


class ActivityEndpointTests(UnitCodeBase):
    def setUp(self):
        super().setUp()
        self.create_code(quantity=10, location=self.branch_a)
        self.client_api = APIClient()
        self.client_api.force_authenticate(user=self.gm_user)

    def test_feed_and_report_endpoints_respond(self):
        feed = self.client_api.get("/api/v1/unitcodes/activity/?limit=5")
        self.assertEqual(feed.status_code, 200)
        self.assertLessEqual(len(feed.json()), 5)

        report = self.client_api.get(f"/api/v1/unitcodes/reports/daily-sales/?date={timezone.localdate()}")
        self.assertEqual(report.status_code, 200)
        self.assertIn("by_branch", report.json())

    def test_bad_parameters_are_rejected(self):
        bad_since = self.client_api.get("/api/v1/unitcodes/activity/?since=yesterday")
        self.assertEqual(bad_since.status_code, 400)

        bad_date = self.client_api.get("/api/v1/unitcodes/reports/daily-sales/?date=22-12-2026")
        self.assertEqual(bad_date.status_code, 400)
