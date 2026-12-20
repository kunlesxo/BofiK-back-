"""
Bank provider adapters.

Everything that talks to a real bank lives behind one interface, so connecting
a provider means writing one class and setting PAYMENT_PROVIDER.

SandboxBankProvider issues accounts locally. It is for development and tests only.
Any other PAYMENT_PROVIDER value raises until a real adapter is written.
"""

import secrets

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class SandboxBankProvider:
    name = "sandbox"

    def issue_account(self, order):
        number = "9" + "".join(secrets.choice("0123456789") for _ in range(9))
        return {
            "account_number": number,
            "bank_name": "Sandbox Bank",
            "provider_reference": f"SB-{order.reference}",
        }


class UnconfiguredBankProvider:
    name = "unconfigured"

    def issue_account(self, order):
        raise ImproperlyConfigured(
            "No bank provider is configured. Set PAYMENT_PROVIDER and the provider's credentials."
        )


def get_provider():
    name = getattr(settings, "PAYMENT_PROVIDER", "sandbox")
    if name == "sandbox":
        return SandboxBankProvider()
    return UnconfiguredBankProvider()
