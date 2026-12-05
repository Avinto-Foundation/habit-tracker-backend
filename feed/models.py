from django.conf import settings
from django.db import models

# Streaks worth celebrating in the feed ("🔥 7-day streak!").
MILESTONES = {"days": (7, 30, 100, 365), "weeks": (4, 12, 52)}


class Activity(models.Model):
    """One thing that happened, shown in friends' and squad mates' feeds.

    For now the only kind is a check-in. It's linked to its check-in, so undoing
    the check-in deletes the activity too (CASCADE). The streak is saved as it was
    right after checking in, because it keeps changing afterwards.

    Who may see an activity is decided when the feed is read (friends, squad mates,
    habit visibility), so privacy changes apply to old activity as well.
    """

    class Kind(models.TextChoices):
        CHECKIN = "checkin", "Check-in"

    class StreakUnit(models.TextChoices):
        DAYS = "days", "Days"
        WEEKS = "weeks", "Weeks"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="activities"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.CHECKIN)
    habit = models.ForeignKey("habits.Habit", on_delete=models.CASCADE, related_name="activities")
    checkin = models.OneToOneField(
        "habits.CheckIn", on_delete=models.CASCADE, related_name="activity"
    )
    date = models.DateField(help_text="The day that was checked in (the actor's calendar).")
    streak = models.PositiveIntegerField(help_text="Current streak right after this check-in.")
    streak_unit = models.CharField(max_length=5, choices=StreakUnit.choices)
    milestone = models.PositiveIntegerField(
        null=True, blank=True, help_text="Set when this check-in reached e.g. a 7-day streak."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "activities"
        indexes = [models.Index(fields=["actor", "-created_at"], name="activity_actor_newest")]

    def __str__(self) -> str:
        return f"{self.actor.username}: {self.habit.name} on {self.date}"
