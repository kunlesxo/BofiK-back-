from .base import *

DEBUG = True

# Defaults match the previous hardcoded list. Override in .env with a
# comma-separated list, e.g. localhost,127.0.0.1,<your-tunnel-host>.
ALLOWED_HOSTS = env.list(
    "ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1", "0.0.0.0", "wlzp0fgv-8000.uks1.devtunnels.ms"],
)

# Vercel deployments of the bofik-front projects (production and previews).
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://bofik-front[a-z0-9-]*\.vercel\.app$",
]

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Dev Tunnels (development only).
ALLOWED_HOSTS += [".devtunnels.ms"]
CORS_ALLOWED_ORIGIN_REGEXES += [
    r"^https://[a-z0-9-]+-5173\.[a-z0-9]+\.devtunnels\.ms$",
]
