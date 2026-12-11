from rest_framework import serializers

from friends.serializers import UserCardSerializer

from .models import Notification

KIND = Notification.Kind


def text_for(notification: Notification) -> str:
    """The sentence the app shows, e.g. "Aarav reacted 🔥 to your check-in: Run"."""
    name = notification.actor.full_name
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
    return name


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
    return "/"  # a nudge: the Today page


class NotificationSerializer(serializers.ModelSerializer):
    """One notification: who, what (as a type and as text), where to go, read or not."""

    type = serializers.ChoiceField(source="kind", choices=KIND.choices, read_only=True)
    actor = UserCardSerializer(read_only=True)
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
]
