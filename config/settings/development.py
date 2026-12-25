from .base import *

DEBUG = True

# A leading dot matches every subdomain, so any Dev Tunnels host is allowed.
# Override in .env with a comma-separated list to restrict it.
ALLOWED_HOSTS = env.list(
    "ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1", "0.0.0.0", ".devtunnels.ms"],
)

# Frontends: Vercel deployments of bofik-front, and Dev Tunnels on port 5173
# (https://<tunnel>-5173.<region>.devtunnels.ms).
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://bofik-front[a-z0-9-]*\.vercel\.app$",
    r"^https://[a-z0-9-]+-5173\.[a-z0-9]+\.devtunnels\.ms$",
]

# CSRF_TRUSTED_ORIGINS supports a "*" wildcard subdomain (Django 4.0+).
CSRF_TRUSTED_ORIGINS = [
    *CSRF_TRUSTED_ORIGINS,
    "https://*.devtunnels.ms",
]

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Lets a sales rep confirm a payment by code while there is no live bank feed.
SALES_CONFIRM_DEV_CODE = env("SALES_CONFIRM_DEV_CODE", default="200110") if DEBUG else ""
