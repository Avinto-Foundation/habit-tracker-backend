from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from friends.serializers import UserCardSerializer
from habits.dates import local_date
from habits.models import Habit

from .models import Activity


class FeedHabitSerializer(serializers.ModelSerializer):
    """The habit, as the feed shows it: what it is, nothing more."""

    class Meta:
        model = Habit
        fields = ["id", "name", "icon", "color"]
        read_only_fields = fields


class FeedItemSerializer(serializers.ModelSerializer):
    """One item in the feed. Check-in notes are never included."""

    type = serializers.CharField(source="kind", read_only=True, help_text="`checkin` for now.")
    user = UserCardSerializer(source="actor", read_only=True)
    habit = FeedHabitSerializer(read_only=True)
    for_yesterday = serializers.SerializerMethodField()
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
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.BooleanField())
    def get_for_yesterday(self, activity) -> bool:
        """True when the check-in was for the day before it was made (their calendar)."""
        return activity.date < local_date(activity.created_at, activity.actor)
