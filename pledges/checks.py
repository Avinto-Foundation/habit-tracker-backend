"""Pledges are test mode only: the server won't start with a real eSewa address."""

from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Error, register

from .esewa import SANDBOX_HOSTS


@register()
def esewa_is_sandbox(app_configs, **kwargs):
    errors = []
    for name in ("ESEWA_FORM_URL", "ESEWA_STATUS_URL"):
        url = getattr(settings, name)
        if urlparse(url).hostname not in SANDBOX_HOSTS or not url.startswith("https://"):
            errors.append(
                Error(
                    f"{name} must be one of eSewa's sandbox addresses ({', '.join(SANDBOX_HOSTS)}): "
                    "pledges are test mode only, no real money.",
                    id="pledges.E001",
                )
            )
    return errors
