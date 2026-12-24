
from pathlib import Path

import environ


BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DEBUG=(bool, False),
)

environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="unsafe-development-key")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework_simplejwt.token_blacklist",

    "rest_framework",
    "corsheaders",
    "drf_spectacular",

    "apps.accounts.apps.AccountsConfig",
    "apps.customers.apps.CustomersConfig",
    "apps.merchants.apps.MerchantsConfig",
    "apps.locations.apps.LocationsConfig",
    "apps.handovers.apps.HandoversConfig",
    "apps.stores.apps.StoresConfig",
    "apps.products.apps.ProductsConfig",
    "apps.inventory.apps.InventoryConfig",
    "apps.orders.apps.OrdersConfig",
    "apps.payments.apps.PaymentsConfig",
    "apps.notifications.apps.NotificationsConfig",
    "apps.unitcodes.apps.UnitcodesConfig",
    "apps.purchases.apps.PurchasesConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="bofik_db"),
        "USER": env("DB_USER", default="bofik_user"),
        "PASSWORD": env("DB_PASSWORD", default=""),
        "HOST": env("DB_HOST", default="127.0.0.1"),
        "PORT": env("DB_PORT", default="5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-ng"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_RATES": {
        # Public Director-invitation endpoints (verify and accept).
        "director_invitation": "20/hour",
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Bofik API",
    "DESCRIPTION": "Central API for the Bofik Ecosystem",
    "VERSION": "1.0.0",
}

# Vite picks the next free port when 5173 is busy, so allow a small range.
# Override with CORS_ALLOWED_ORIGINS="http://localhost:5173,http://localhost:5174" in .env.
# ------------------------------------------------------------
# CORS CONFIGURATION
# ------------------------------------------------------------

CORS_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:5174",

    "https://wlzp0fgv-5173.uks1.devtunnels.ms",
]

CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    "https://wlzp0fgv-5173.uks1.devtunnels.ms",
]
from datetime import timedelta

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# ------------------------------------------------------------
# Director invitations and email
# ------------------------------------------------------------

# Bofik has two Directors. Active Directors plus pending invitations
# may never exceed this number.
BOFIK_MAX_DIRECTORS = env.int("BOFIK_MAX_DIRECTORS", default=2)

# How long an emailed invitation code stays valid.
BOFIK_DIRECTOR_INVITATION_HOURS = env.int(
    "BOFIK_DIRECTOR_INVITATION_HOURS", default=48
)

# Where the emailed link points (the Bofik admin web app).
FRONTEND_BASE_URL = env(
    "FRONTEND_BASE_URL", default="http://localhost:5173"
)

EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env(
    "DEFAULT_FROM_EMAIL", default="Bofik <no-reply@bofik.com>"
)

# Payments: the bank provider adapter and the secret that signs bank webhooks.
# Webhooks are rejected while PAYMENT_WEBHOOK_SECRET is empty.
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", default="sandbox")
PAYMENT_WEBHOOK_SECRET = env("PAYMENT_WEBHOOK_SECRET", default="")

# Dev-mode sales confirmation: a sales officer confirms a paid sale with this code
# until the bank provider is live. It is off unless set. The fallback applies only
# when DEBUG is on, so production stays closed unless the variable is set explicitly.
SALES_CONFIRM_DEV_CODE = env("SALES_CONFIRM_DEV_CODE", default="200110" if DEBUG else "")

# Procurement rules. A purchase order above the limit needs a second person to approve it.
# Invoice tolerances: quantity must match goods received within this share; price within this share.
PROCUREMENT_APPROVAL_LIMIT = env.float("PROCUREMENT_APPROVAL_LIMIT", default=5000000.0)
PROCUREMENT_QUANTITY_TOLERANCE = env.float("PROCUREMENT_QUANTITY_TOLERANCE", default=0.0)
PROCUREMENT_PRICE_TOLERANCE = env.float("PROCUREMENT_PRICE_TOLERANCE", default=0.01)

