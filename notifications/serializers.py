from rest_framework import serializers

from friends.serializers import UserCardSerializer

from .models import Notification

KIND = Notification.Kind


def text_for(notification: Notification) -> str:
    """The sentence the app shows, e.g. "Aarav reacted 🔥 to your check-in: Run"."""
    name = notification.actor.full_name if notification.actor else "HabitSquad"
    kind = notification.kind
    if kind == KIND.FRIEND_REQUEST:
        return f"{name} sent you a friend request."
    if kind == KIND.FRIEND_ACCEPTED:
        return f"You and {name} are now friends."
    if kind == KIND.SQUAD_INVITE:
        return f"{name} invited you to join {notification.squad_invite.squad.name}."
    if kind == KIND.REACTION:
        reaction = notification.reaction
        return (
            f"{name} reacted {reaction.get_emoji_display()} to your check-in: "
            f"{reaction.activity.habit.name}"
        )
    if kind == KIND.NUDGE:
        return f"{name} nudged you: “{notification.nudge.get_message_display()}”"
    if kind == KIND.CHALLENGE_CREATED:
        challenge = notification.challenge
        return f"{name} started a challenge in {challenge.squad.name}: {challenge.name}"
    if kind == KIND.CHALLENGE_ENDED:
        entry = notification.participant
        challenge = entry.challenge
        if entry.completed:
            text = f"You completed “{challenge.name}”: {entry.days_done} of {challenge.days} days 🎉"
        else:
            text = (
                f"“{challenge.name}” has ended: you did {entry.days_done} of the "
                f"{challenge.goal_days} days you aimed for."
            )
        return text + pledge_text(entry)
    if kind == KIND.BADGE_EARNED:
        badge = notification.user_badge.info
        return f"You earned the {badge.icon} {badge.name} badge!"
    if kind == KIND.PREMIUM_STARTED:
        return f"⭐ You're Premium until {premium_end(notification)}. Thank you!"
    return name


def premium_end(notification: Notification) -> str:
    """The end date the payment gave, in the person's time zone, e.g. "18 Jan 2027"."""
    from zoneinfo import ZoneInfo

    end = notification.premium_payment.premium_until
    day = end.astimezone(ZoneInfo(notification.recipient.timezone)).date()
    return f"{day.day} {day:%b %Y}"


def pledge_text(entry) -> str:
    """The sentence about the money, e.g. " Your Rs 500 will be paid back."."""
    from pledges.models import Pledge

    pledge = Pledge.objects.filter(
        challenge_id=entry.challenge_id,
        user_id=entry.user_id,
        status__in=[Pledge.Status.REFUND_DUE, Pledge.Status.REFUNDED, Pledge.Status.FORFEITED],
    ).first()
    if pledge is None:
        return ""
    if pledge.status == Pledge.Status.FORFEITED:
        return f" Your Rs {pledge.amount:,} goes to {entry.challenge.get_cause_display()}."
    return f" Your Rs {pledge.amount:,} will be paid back."


def link_for(notification: Notification) -> str:
    """Where the app goes when the notification is opened."""
    kind = notification.kind
    if kind == KIND.FRIEND_REQUEST:
        return "/friends"
    if kind == KIND.FRIEND_ACCEPTED:
        return f"/people/{notification.actor.username}"
    if kind == KIND.SQUAD_INVITE:
        return "/squads"
    if kind == KIND.REACTION:
        return "/feed"
    if kind == KIND.CHALLENGE_CREATED:
        return f"/challenges/{notification.challenge_id}"
    if kind == KIND.CHALLENGE_ENDED:
        return f"/challenges/{notification.participant.challenge_id}"
    if kind == KIND.BADGE_EARNED:
        return "/profile"
    if kind == KIND.PREMIUM_STARTED:
        return "/premium"
    return "/"  # a nudge: the Today page


class NotificationSerializer(serializers.ModelSerializer):
    """One notification: who, what (as a type and as text), where to go, read or not."""

    type = serializers.ChoiceField(source="kind", choices=KIND.choices, read_only=True)
    actor = UserCardSerializer(
        read_only=True, allow_null=True, help_text="Null when it comes from the app itself."
    )
    text = serializers.SerializerMethodField()
    link = serializers.SerializerMethodField()
    read = serializers.BooleanField(read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "type", "actor", "text", "link", "read", "created_at"]
        read_only_fields = fields

    def get_text(self, notification) -> str:
        return text_for(notification)

    def get_link(self, notification) -> str:
        """A page of the app, e.g. `/friends` or `/people/aarav`."""
        return link_for(notification)


class UnreadCountSerializer(serializers.Serializer):
    count = serializers.IntegerField(help_text="Unread notifications (last 30 days).")


# Everything the text needs, so a page of 20 costs a fixed number of queries.
RELATED = [
    "actor",
    "squad_invite__squad",
    "reaction__activity__habit",
    "nudge",
    "challenge__squad",
    "participant__challenge",
    "user_badge",
    "premium_payment",
    "recipient",
]
