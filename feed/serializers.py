from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from friends.serializers import UserCardSerializer
from habits.dates import local_date
from habits.models import Habit

from .models import Activity, Nudge, Reaction


class FeedHabitSerializer(serializers.ModelSerializer):
    """The habit, as the feed shows it: what it is, nothing more."""

    class Meta:
        model = Habit
        fields = ["id", "name", "icon", "color"]
        read_only_fields = fields


def reaction_counts(counts: dict) -> dict:
    """All four emojis, with 0 for the ones nobody used."""
    return {emoji: counts.get(emoji, 0) for emoji in Reaction.Emoji.values}


class ReactionCountsSerializer(serializers.Serializer):
    """How many people reacted with each emoji."""

    fire = serializers.IntegerField(help_text="🔥")
    clap = serializers.IntegerField(help_text="👏")
    strong = serializers.IntegerField(help_text="💪")
    heart = serializers.IntegerField(help_text="❤️")


class FeedItemSerializer(serializers.ModelSerializer):
    """One item in the feed. Check-in notes are never included."""

    type = serializers.CharField(source="kind", read_only=True, help_text="`checkin` for now.")
    user = UserCardSerializer(source="actor", read_only=True)
    habit = FeedHabitSerializer(read_only=True)
    for_yesterday = serializers.SerializerMethodField()
    reactions = serializers.SerializerMethodField()
    my_reaction = serializers.SerializerMethodField()
    # Same choices as streak_unit everywhere else in the API (one enum in the docs).
    streak_unit = serializers.ChoiceField(choices=["days", "weeks"], read_only=True)

    class Meta:
        model = Activity
        fields = [
            "id",
            "type",
            "user",
            "habit",
            "date",
            "for_yesterday",
            "streak",
            "streak_unit",
            "milestone",
            "reactions",
            "my_reaction",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(ReactionCountsSerializer)
    def get_reactions(self, activity) -> dict:
        """How many of each emoji (all four, 0 when none). Needs `reaction_counts`."""
        counts = self.context.get("reaction_counts", {}).get(activity.pk, {})
        return reaction_counts(counts)

    @extend_schema_field(
        serializers.ChoiceField(choices=Reaction.Emoji.choices, allow_null=True)
    )
    def get_my_reaction(self, activity) -> str | None:
        """My emoji on this item, or null. Needs `my_reactions`."""
        return self.context.get("my_reactions", {}).get(activity.pk)

    @extend_schema_field(serializers.BooleanField())
    def get_for_yesterday(self, activity) -> bool:
        """True when the check-in was for the day before it was made (their calendar)."""
        return activity.date < local_date(activity.created_at, activity.actor)


# --- Reactions ------------------------------------------------------------------------


class ReactionInputSerializer(serializers.Serializer):
    emoji = serializers.ChoiceField(
        choices=Reaction.Emoji.choices, help_text="fire 🔥, clap 👏, strong 💪 or heart ❤️"
    )


class ReactionSummarySerializer(serializers.Serializer):
    """An item's reactions after I reacted."""

    reactions = ReactionCountsSerializer()
    my_reaction = serializers.ChoiceField(choices=Reaction.Emoji.choices, allow_null=True)


class ReactionSerializer(serializers.ModelSerializer):
    """Who reacted, and with what."""

    user = UserCardSerializer(read_only=True)

    class Meta:
        model = Reaction
        fields = ["user", "emoji", "updated_at"]
        read_only_fields = fields


# --- Nudges ---------------------------------------------------------------------------


class NudgeCreateSerializer(serializers.Serializer):
    username = serializers.CharField(help_text="Who to nudge (no @).")
    message = serializers.ChoiceField(
        choices=Nudge.Message.choices,
        default=Nudge.Message.KEEP_GOING,
        help_text="keep_going, you_got_this or dont_break_streak.",
    )


class NudgeSerializer(serializers.ModelSerializer):
    """A nudge: who sent it to whom, and the message (as a code and as text)."""

    sender = UserCardSerializer(read_only=True)
    receiver = UserCardSerializer(read_only=True)
    message_text = serializers.CharField(source="get_message_display", read_only=True)

    class Meta:
        model = Nudge
        fields = ["id", "sender", "receiver", "message", "message_text", "created_at"]
        read_only_fields = fields

