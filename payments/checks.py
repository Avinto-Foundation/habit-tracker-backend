"""Payments are test mode only: the server won't start with a real eSewa address, and
the local stand-in page (ESEWA_MODE=local) only works with DEBUG on."""

from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Error, register

from .esewa import MODES, SANDBOX_HOSTS


@register()
def esewa_is_test_mode(app_configs, **kwargs):
    errors = []
    if settings.ESEWA_MODE not in MODES:
        errors.append(
            Error(f"ESEWA_MODE must be one of: {', '.join(MODES)}.", id="payments.E002")
        )
    if settings.ESEWA_MODE == "local" and not settings.DEBUG:
        errors.append(
            Error(
                "ESEWA_MODE=local is for development only: it needs DEBUG on.",
                id="payments.E003",
            )
        )
    for name in ("ESEWA_FORM_URL", "ESEWA_STATUS_URL"):
        url = getattr(settings, name)
        if urlparse(url).hostname not in SANDBOX_HOSTS or not url.startswith("https://"):
            errors.append(
                Error(
                    f"{name} must be one of eSewa's sandbox addresses ({', '.join(SANDBOX_HOSTS)}): "
                    "payments are test mode only, no real money.",
                    id="payments.E001",
                )
            )
    return errors
