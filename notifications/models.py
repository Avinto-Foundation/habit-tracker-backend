from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

# Notifications older than this are hidden and then deleted (manage.py
# delete_old_notifications).
KEEP_DAYS = 30


def now():
    """The current time (looked up on each call, so tests can freeze the clock)."""
    return timezone.now()


class Notification(models.Model):
    """Something that happened **to me**: a friend request, a squad invite, a reaction
    on my check-in, a nudge... (the bell in the app).

    Each one is linked to the thing it's about, so it disappears with it (CASCADE):
    a cancelled or declined request, a cancelled invite, a removed reaction or an
    undone check-in. The text is worked out when it's read, so it's never out of date
    (e.g. a reaction changed from 🔥 to 👏).
    """

    class Kind(models.TextChoices):
        FRIEND_REQUEST = "friend_request", "Friend request"
        FRIEND_ACCEPTED = "friend_accepted", "Friend request accepted"
        SQUAD_INVITE = "squad_invite", "Squad invite"
        REACTION = "reaction", "Reaction"
        NUDGE = "nudge", "Nudge"
        CHALLENGE_CREATED = "challenge_created", "New challenge in my squad"
        CHALLENGE_ENDED = "challenge_ended", "My challenge result"
        BADGE_EARNED = "badge_earned", "I earned a badge"
        PREMIUM_STARTED = "premium_started", "My premium payment went through"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who did it. Empty when it comes from the app itself (a challenge result, "
        "a badge).",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # What it's about (one of these, depending on the kind).
    friendship = models.ForeignKey(
        "friends.Friendship", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    squad_invite = models.ForeignKey(
        "squads.SquadInvite", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    reaction = models.ForeignKey(
        "feed.Reaction", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    nudge = models.ForeignKey(
        "feed.Nudge", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    challenge = models.ForeignKey(
        "challenges.Challenge", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    participant = models.ForeignKey(
        "challenges.Participant", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    user_badge = models.ForeignKey(
        "badges.UserBadge", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    premium_payment = models.ForeignKey(
        "premium.PremiumPayment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=now)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "-created_at"], name="notification_newest"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(recipient=models.F("actor")), name="no_notifying_yourself"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} for {self.recipient_id} from {self.actor_id}"

    @property
    def read(self) -> bool:
        return self.read_at is not None


def oldest_kept():
    """Notifications created before this are too old to show."""
    return timezone.now() - timedelta(days=KEEP_DAYS)
