from django.conf import settings
from django.db import models
from django.utils import timezone

from . import catalog


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class UserBadge(models.Model):
    """A badge someone earned. Earned once and kept for good, even if (say) the
    check-in that earned it is undone later."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="badges"
    )
    badge = models.CharField(max_length=20, choices=catalog.CHOICES)
    earned_at = models.DateTimeField(default=now)

    class Meta:
        ordering = ["earned_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "badge"], name="one_of_each_badge"),
        ]

    def __str__(self) -> str:
        return f"{self.info.icon} {self.info.name} for {self.user}"

    @property
    def info(self) -> catalog.Badge:
        return catalog.BY_KEY[self.badge]
