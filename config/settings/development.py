
from .base import *

DEBUG = True

# Set ALLOWED_HOSTS in .env, e.g. localhost,127.0.0.1,<your-tunnel-host>
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# Vercel deployments of the bofik-front projects (production and previews).
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://bofik-front[a-z0-9-]*\.vercel\.app$",
]

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
