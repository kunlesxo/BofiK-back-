from .base import *

DEBUG = True

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "wlzp0fgv-8000.uks1.devtunnels.ms",
]

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"