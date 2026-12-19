from django.conf import settings
from django.db import models
from django.utils import timezone

from .plans import CHOICES


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class PremiumPayment(models.Model):
    """One payment for a premium plan (eSewa, test mode only).

    It counts only once eSewa's status check says it's complete for the right amount;
    then the person's `premium_until` moves on by the plan's days (from now, or from
    the current end date if they're still premium). The person is SET_NULL so the
    money record stays if the account goes.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for eSewa"
        PAID = "paid", "Paid"
        FAILED = "failed", "Not paid"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="premium_payments",
    )
    plan = models.CharField(max_length=10, choices=CHOICES)
    amount = models.PositiveIntegerField(help_text="Whole rupees (NPR).")
    days = models.PositiveIntegerField(help_text="How long it adds.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    transaction_uuid = models.CharField(
        max_length=64, unique=True, help_text="Our id for the payment, sent to eSewa."
    )
    esewa_ref = models.CharField(
        max_length=64, blank=True, help_text="eSewa's reference for the payment."
    )
    created_at = models.DateTimeField(default=now)
    paid_at = models.DateTimeField(null=True, blank=True)
    premium_until = models.DateTimeField(
        null=True, blank=True, help_text="The end date this payment gave."
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.get_plan_display()} Rs {self.amount} ({self.status})"
