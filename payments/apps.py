from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    """eSewa (test mode only), shared by pledges and premium, and a local stand-in for
    eSewa's test page for development."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "payments"

    def ready(self):
        from . import checks  # noqa: F401  (registers it)
