from django.db import models
from django.utils import timezone


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class TestPayment(models.Model):
    """A payment made on the local stand-in for eSewa's test page (ESEWA_MODE=local).

    The status check asks this table instead of eSewa, so the whole flow (pay → come
    back → check) can be tried while eSewa's sandbox is down. Development only.
    """

    __test__ = False  # not a test class, despite the name (for pytest)

    transaction_uuid = models.CharField(max_length=64, unique=True)
    total_amount = models.PositiveIntegerField()
    ref_id = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Rs {self.total_amount} ({self.transaction_uuid})"
