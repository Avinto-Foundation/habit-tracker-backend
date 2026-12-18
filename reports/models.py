from django.conf import settings
from django.db import models
from django.utils import timezone


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class Report(models.Model):
    """Someone reported a person, or one of their feed items, to the moderators.

    `reported_user` is always set (for a feed item: whoever posted it). The feed item
    can be removed later (that's one of the actions), so what it showed is kept in
    `item_text`.
    """

    class Reason(models.TextChoices):
        SPAM = "spam", "Spam"
        HARASSMENT = "harassment", "Harassment or bullying"
        INAPPROPRIATE = "inappropriate", "Inappropriate content"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"

    class Action(models.TextChoices):
        NONE = "", "None yet"
        DISMISS = "dismiss", "Dismissed: nothing wrong"
        REMOVE_CONTENT = "remove_content", "Removed the feed item"
        DEACTIVATE_USER = "deactivate_user", "Deactivated the account"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_made"
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_about"
    )
    activity = models.ForeignKey(
        "feed.Activity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports",
        help_text="The reported feed item. Empty for a report about the person, or once "
        "the item is gone.",
    )
    about_item = models.BooleanField(
        default=False, help_text="About a feed item (even after it's gone), not the person."
    )
    item_text = models.CharField(
        max_length=200, blank=True, help_text='What the item showed, e.g. "Check-in: Read (20 Nov)".'
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    action = models.CharField(max_length=20, choices=Action.choices, blank=True, default="")
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports_handled",
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=now)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # One open report per person per feed item. (Reports about a person are
            # checked in code: when a reported item is undone, its report's
            # `activity` becomes empty and must not clash with those.)
            models.UniqueConstraint(
                fields=["reporter", "activity"],
                condition=models.Q(status="open"),
                name="one_open_report_per_item",
            ),
            models.CheckConstraint(
                condition=~models.Q(reporter=models.F("reported_user")),
                name="no_reporting_yourself",
            ),
        ]

    def __str__(self) -> str:
        what = self.item_text or f"@{self.reported_user.username}"
        return f"{self.get_reason_display()}: {what} ({self.status})"
