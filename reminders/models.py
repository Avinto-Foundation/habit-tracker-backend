from datetime import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

DEFAULT_TIME = time(20, 0)  # 8 pm in the user's own time zone


def validate_quarter_hour(value: time) -> None:
    """Reminder times are on the hour or 15, 30 or 45 minutes past (the job runs every 15 min)."""
    if value.minute % 15 or value.second or value.microsecond:
        raise ValidationError("Pick a time on the hour or at :15, :30 or :45.")


class ReminderSettings(models.Model):
    """A user's daily reminder email: on or off, and when (their own time zone).

    Made the first time it's needed; until then a user has the defaults (on, 20:00).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminder_settings"
    )
    enabled = models.BooleanField(default=True)
    time = models.TimeField(default=DEFAULT_TIME, validators=[validate_quarter_hour])
    last_checked_on = models.DateField(
        null=True,
        blank=True,
        help_text="The user's day the reminder was last looked at (so at most one a day).",
    )

    class Meta:
        verbose_name_plural = "reminder settings"

    def __str__(self) -> str:
        state = f"at {self.time:%H:%M}" if self.enabled else "off"
        return f"Reminders for {self.user_id}: {state}"


def settings_for(user) -> ReminderSettings:
    """The user's settings (the defaults if they never changed them; not saved)."""
    try:
        return user.reminder_settings
    except ReminderSettings.DoesNotExist:
        return ReminderSettings(user=user)
