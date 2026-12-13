from django.conf import settings
from django.db import models
from django.utils import timezone

MIN_AMOUNT = 100  # NPR
MAX_AMOUNT = 5000


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class Pledge(models.Model):
    """Money (NPR, eSewa test mode) someone put on a challenge.

    Paid up front. If they complete the challenge (or leave, or it's cancelled,
    before it starts) it's paid back: "refund due" until an admin has done it, since
    eSewa's sandbox has no refund API. If they don't, it's forfeited to the
    challenge's cause (recorded only: it's test money).

    The challenge and the person are kept as SET_NULL with the challenge's name
    copied, so the money record stays even if the challenge or account goes.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for eSewa"
        PAID = "paid", "Paid"
        FAILED = "failed", "Not paid"
        REFUND_DUE = "refund_due", "Refund due"
        REFUNDED = "refunded", "Refunded"
        FORFEITED = "forfeited", "Given to the cause"

    # A pledge with money behind it (only one per person per challenge).
    WITH_MONEY = [Status.PAID, Status.REFUND_DUE, Status.REFUNDED, Status.FORFEITED]

    challenge = models.ForeignKey(
        "challenges.Challenge",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pledges",
    )
    challenge_name = models.CharField(max_length=60)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pledges",
    )
    amount = models.PositiveIntegerField(help_text="Whole rupees (NPR).")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    transaction_uuid = models.CharField(
        max_length=64, unique=True, help_text="Our id for the payment, sent to eSewa."
    )
    esewa_ref = models.CharField(
        max_length=64, blank=True, help_text="eSewa's reference for the payment."
    )
    created_at = models.DateTimeField(default=now)
    paid_at = models.DateTimeField(null=True, blank=True)
    settled_at = models.DateTimeField(
        null=True, blank=True, help_text="When it became refund due or was forfeited."
    )
    refunded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["challenge", "user"],
                condition=models.Q(status__in=["paid", "refund_due", "refunded", "forfeited"]),
                name="one_paid_pledge_per_challenge",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=MIN_AMOUNT, amount__lte=MAX_AMOUNT),
                name="pledge_amount_range",
            ),
        ]

    def __str__(self) -> str:
        return f"Rs {self.amount} on {self.challenge_name} ({self.status})"
