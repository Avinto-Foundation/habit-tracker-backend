from datetime import timedelta

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from friends.serializers import UserCardSerializer
from habits.models import Habit
from pledges.models import Pledge
from pledges.serializers import PledgeSerializer
from squads.models import Squad

from . import services
from .models import MAX_DAYS, MAX_DAYS_AHEAD, MIN_DAYS, Challenge

STATUSES = [services.UPCOMING, services.ACTIVE, services.FINISHED]


class ChallengeSquadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Squad
        fields = ["id", "name", "icon"]
        read_only_fields = fields


class HabitBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Habit
        fields = ["id", "name", "icon"]
        read_only_fields = fields


class EntrySerializer(serializers.Serializer):
    """One person on the leaderboard."""

    user = UserCardSerializer()
    habit = HabitBriefSerializer(
        allow_null=True, help_text="Null if it's private (or was deleted); yours is always shown."
    )
    progress = serializers.IntegerField(help_text="Days with a check-in so far.")
    completed = serializers.BooleanField(allow_null=True, help_text="Null until decided.")
    pledged = serializers.IntegerField(
        allow_null=True, help_text="Rupees they put on it (paid), or null."
    )


class MyEntrySerializer(serializers.Serializer):
    habit = HabitBriefSerializer(allow_null=True)
    progress = serializers.IntegerField()
    completed = serializers.BooleanField(allow_null=True)


def _habit_shown(entry, viewer):
    habit = entry.habit
    if habit is None:
        return None
    if habit.owner_id == viewer.pk or habit.visibility == Habit.Visibility.FRIENDS:
        return HabitBriefSerializer(habit).data
    return None


class ChallengeSerializer(serializers.ModelSerializer):
    """A challenge in a list. Needs `request` and `today` (the viewer's) in the
    context, and the challenge's participants prefetched (with user and habit)."""

    squad = ChallengeSquadSerializer(read_only=True)
    created_by = UserCardSerializer(read_only=True, allow_null=True)
    end_date = serializers.DateField(read_only=True, help_text="The last day (included).")
    status = serializers.SerializerMethodField()
    participant_count = serializers.SerializerMethodField()
    me = serializers.SerializerMethodField()
    cause_label = serializers.CharField(source="get_cause_display", read_only=True)
    total_pledged = serializers.SerializerMethodField()

    class Meta:
        model = Challenge
        fields = [
            "id",
            "name",
            "squad",
            "created_by",
            "start_date",
            "end_date",
            "days",
            "goal_days",
            "status",
            "participant_count",
            "me",
            "cause",
            "cause_label",
            "total_pledged",
        ]
        read_only_fields = fields

    def _pledges(self, challenge) -> dict[int, Pledge]:
        """{user id: pledge} for the pledges with money behind them (prefetched by
        the views as `money_pledges`)."""
        pledges = getattr(challenge, "money_pledges", None)
        if pledges is None:
            pledges = challenge.pledges.filter(status__in=Pledge.WITH_MONEY)
        return {pledge.user_id: pledge for pledge in pledges}

    def get_total_pledged(self, challenge) -> int:
        """Rupees at stake: pledges of the people in it (also once paid back or
        forfeited). Money of people who left before the start doesn't count."""
        in_it = {entry.user_id for entry in self._info(challenge)[0]}
        pledges = self._pledges(challenge)
        return sum(pledge.amount for user_id, pledge in pledges.items() if user_id in in_it)

    def _info(self, challenge):
        """The participants and their progress, worked out once per challenge."""
        cache = self.context.setdefault("_challenge_info", {})
        if challenge.pk not in cache:
            entries = list(challenge.participants.all())
            cache[challenge.pk] = (entries, services.progress_for(challenge, entries))
        return cache[challenge.pk]

    def _viewer(self):
        return self.context["request"].user

    @extend_schema_field(serializers.ChoiceField(choices=STATUSES))
    def get_status(self, challenge) -> str:
        """For the viewer's own calendar day."""
        return services.status_for(challenge, self.context["today"])

    def get_participant_count(self, challenge) -> int:
        return len(self._info(challenge)[0])

    @extend_schema_field(MyEntrySerializer(allow_null=True))
    def get_me(self, challenge):
        """My place in it, or null if I haven't joined."""
        entries, progress = self._info(challenge)
        mine = next((e for e in entries if e.user_id == self._viewer().pk), None)
        if mine is None:
            return None
        return {
            "habit": HabitBriefSerializer(mine.habit).data if mine.habit else None,
            "progress": progress[mine.pk],
            "completed": mine.completed,
        }


class ChallengeDetailSerializer(ChallengeSerializer):
    """One challenge with its leaderboard (most days done first) and what I can do."""

    participants = serializers.SerializerMethodField()
    can_join = serializers.SerializerMethodField()
    can_leave = serializers.SerializerMethodField()
    can_cancel = serializers.SerializerMethodField()
    my_pledge = serializers.SerializerMethodField()
    can_pledge = serializers.SerializerMethodField()

    class Meta(ChallengeSerializer.Meta):
        fields = [
            *ChallengeSerializer.Meta.fields,
            "participants",
            "can_join",
            "can_leave",
            "can_cancel",
            "my_pledge",
            "can_pledge",
        ]
        read_only_fields = fields

    def _joined(self, challenge) -> bool:
        return any(e.user_id == self._viewer().pk for e in self._info(challenge)[0])

    @extend_schema_field(EntrySerializer(many=True))
    def get_participants(self, challenge):
        entries, progress = self._info(challenge)
        ranked = sorted(entries, key=lambda e: (-progress[e.pk], e.joined_at, e.pk))
        viewer = self._viewer()
        pledges = self._pledges(challenge)
        return [
            {
                "user": UserCardSerializer(e.user, context=self.context).data,
                "habit": _habit_shown(e, viewer),
                "progress": progress[e.pk],
                "completed": e.completed,
                "pledged": pledges[e.user_id].amount if e.user_id in pledges else None,
            }
            for e in ranked
        ]

    @extend_schema_field(PledgeSerializer(allow_null=True))
    def get_my_pledge(self, challenge):
        """My latest pledge (any status, e.g. still waiting for eSewa), or null."""
        pledge = Pledge.objects.filter(challenge=challenge, user=self._viewer()).first()
        return PledgeSerializer(pledge).data if pledge else None

    def get_can_pledge(self, challenge) -> bool:
        """Joined, not started (my day), and no paid pledge yet."""
        return (
            self._joined(challenge)
            and services.can_join(challenge, self.context["today"])
            and self._viewer().pk not in self._pledges(challenge)
        )

    def get_can_join(self, challenge) -> bool:
        return not self._joined(challenge) and services.can_join(challenge, self.context["today"])

    def get_can_leave(self, challenge) -> bool:
        return self._joined(challenge) and services.can_leave(challenge, self.context["today"])

    def get_can_cancel(self, challenge) -> bool:
        return challenge.created_by_id == self._viewer().pk and services.can_leave(
            challenge, self.context["today"]
        )


@extend_schema_field(OpenApiTypes.INT)
class MyHabitField(serializers.PrimaryKeyRelatedField):
    """The id of one of my own habits (not archived)."""

    default_error_messages = {
        "does_not_exist": "Pick one of your habits.",
        "incorrect_type": "Pick one of your habits.",
    }

    def get_queryset(self):
        return Habit.objects.filter(owner=self.context["request"].user, archived=False)


class ChallengeCreateSerializer(serializers.Serializer):
    """Needs `request` and `today` (the creator's) in the context."""

    name = serializers.CharField(max_length=60)
    start_date = serializers.DateField(
        help_text=f"Today (yours) to {MAX_DAYS_AHEAD} days ahead."
    )
    days = serializers.IntegerField(
        min_value=MIN_DAYS, max_value=MAX_DAYS, help_text="How long it lasts."
    )
    goal_days = serializers.IntegerField(
        min_value=1, required=False, help_text="Days needed to complete it. Default: all of them."
    )
    habit = MyHabitField(
        required=False, allow_null=True, help_text="Join it yourself with this habit (optional)."
    )
    cause = serializers.ChoiceField(
        choices=Challenge.Cause.choices,
        required=False,
        help_text="Where forfeited pledges go. Default: education.",
    )

    def validate_start_date(self, value):
        today = self.context["today"]
        if value < today:
            raise serializers.ValidationError("Pick today or a day after.")
        if value > today + timedelta(days=MAX_DAYS_AHEAD):
            raise serializers.ValidationError(
                f"Pick a day within the next {MAX_DAYS_AHEAD} days."
            )
        return value

    def validate(self, data):
        data.setdefault("goal_days", data["days"])
        if data["goal_days"] > data["days"]:
            raise serializers.ValidationError(
                {"goal_days": "The goal can't be more days than the challenge lasts."}
            )
        return data


class JoinSerializer(serializers.Serializer):
    habit = MyHabitField(help_text="Which of your habits counts for this challenge.")

