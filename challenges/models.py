from datetime import date, timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

MIN_DAYS = 3
MAX_DAYS = 60
# A challenge can start today or up to this many days ahead.
MAX_DAYS_AHEAD = 30
# Not-finished challenges a squad can have at once (keeps the list readable).
MAX_OPEN_PER_SQUAD = 5


class Challenge(models.Model):
    """A squad goal over fixed dates, e.g. "Read every day", 14 days from 20 Dec,
    goal 12 of the 14 days.

    Squad members join with one of their own habits (a `Participant`); progress is
    the number of days in the challenge with a check-in on that habit. When it's
    over, each person is marked completed or not (services.decide_results).

    People may pledge money on it (pledges app); money from those who don't complete
    it goes to its `cause`.
    """

    class Cause(models.TextChoices):
        EDUCATION = "education", "Children's education"
        CLEAN_WATER = "clean_water", "Clean water"
        ANIMALS = "animals", "Animal welfare"
        TREES = "trees", "Planting trees"

    squad = models.ForeignKey("squads.Squad", on_delete=models.CASCADE, related_name="challenges")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="challenges_created",
    )
    name = models.CharField(max_length=60)
    start_date = models.DateField()
    days = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(MIN_DAYS), MaxValueValidator(MAX_DAYS)],
        help_text="How long it lasts, start day included.",
    )
    goal_days = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)], help_text="Days with a check-in needed to complete it."
    )
    cause = models.CharField(
        max_length=20,
        choices=Cause.choices,
        default=Cause.EDUCATION,
        help_text="Where forfeited pledges go (test mode: recorded only).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(
        null=True, blank=True, help_text="When every result was decided."
    )

    class Meta:
        ordering = ["-start_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(days__gte=MIN_DAYS, days__lte=MAX_DAYS),
                name="challenge_length",
            ),
            models.CheckConstraint(
                condition=models.Q(goal_days__gte=1, goal_days__lte=models.F("days")),
                name="challenge_goal_fits",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.start_date}, {self.days} days)"

    @property
    def end_date(self) -> date:
        """The last day (included)."""
        return self.start_date + timedelta(days=self.days - 1)


class Participant(models.Model):
    """`user` is in `challenge` with one of their habits.

    `completed` and `days_done` stay empty until the result is decided; from then on
    they're fixed (later changes to check-ins don't change a result).
    """

    challenge = models.ForeignKey(Challenge, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="challenge_entries"
    )
    habit = models.ForeignKey(
        "habits.Habit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="challenge_entries",
        help_text="Empty if the habit was deleted (its check-ins are gone too).",
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    completed = models.BooleanField(null=True, blank=True)
    days_done = models.PositiveSmallIntegerField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["joined_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["challenge", "user"], name="one_entry_per_challenge"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.challenge_id}"
