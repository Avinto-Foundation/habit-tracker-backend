from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    """One browser or device that turned push notifications on.

    The browser gives us an `endpoint` (an address at its push service, e.g.
    Google's or Mozilla's) and two keys used to encrypt the messages, so only that
    browser can read them. A person can have several devices.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200, help_text="The browser's public key.")
    auth = models.CharField(max_length=100, help_text="The browser's auth secret.")
    user_agent = models.CharField(max_length=300, blank=True, help_text="Which browser, for admins.")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Push for {self.user_id}: {self.endpoint[:40]}…"

    def as_subscription_info(self) -> dict:
        """The shape pywebpush expects (the same as the browser's subscription.toJSON())."""
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}
