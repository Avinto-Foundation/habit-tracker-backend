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


class Reaction(models.Model):
    """Someone's emoji on a feed item. One per person per item (choosing another
    emoji replaces it). Deleted with the item (and so with the check-in)."""

    class Emoji(models.TextChoices):
        FIRE = "fire", "🔥"
        CLAP = "clap", "👏"
        STRONG = "strong", "💪"
        HEART = "heart", "❤️"

    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reactions"
    )
    emoji = models.CharField(max_length=10, choices=Emoji.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["activity", "user"], name="one_reaction_per_person"),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} {self.get_emoji_display()} on #{self.activity_id}"


class Nudge(models.Model):
    """A friendly poke ("Keep going!") to a friend or squad mate who hasn't finished
    today. At most one per sender → receiver per day (the receiver's day)."""

    class Message(models.TextChoices):
        KEEP_GOING = "keep_going", "Keep going!"
        YOU_GOT_THIS = "you_got_this", "You've got this!"
        DONT_BREAK_STREAK = "dont_break_streak", "Don't break your streak!"

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="nudges_sent"
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="nudges_received"
    )
    message = models.CharField(max_length=20, choices=Message.choices)
    day = models.DateField(help_text="The receiver's calendar day when it was sent.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(sender=models.F("receiver")), name="no_nudging_yourself"
            ),
            models.UniqueConstraint(
                fields=["sender", "receiver", "day"], name="one_nudge_per_person_per_day"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.sender.username} → {self.receiver.username} ({self.day})"
