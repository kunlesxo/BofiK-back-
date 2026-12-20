from django.conf import settings
from django.test import TestCase


class CorsPreflightTests(TestCase):
    def test_vite_fallback_ports_are_allowed(self):
        for origin in ("http://localhost:5174", "http://127.0.0.1:5173"):
            self.assertIn(origin, settings.CORS_ALLOWED_ORIGINS)

    def test_browser_preflight_from_vite_5174_gets_cors_header(self):
        response = self.client.options(
            "/api/v1/accounts/token/",
            HTTP_ORIGIN="http://localhost:5174",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
        )
        self.assertEqual(
            response.headers.get("Access-Control-Allow-Origin"),
            "http://localhost:5174",
        )
