from django.contrib.auth import get_user_model
from rest_framework import serializers

from accounts.models import Role
from accounts.serializers import AvatarUrlMixin
from pledges.models import Pledge

User = get_user_model()


class StaffUserCardSerializer(AvatarUrlMixin, serializers.ModelSerializer):
    """A person as moderators see them: who they are, their role and whether their
    account is on."""

    avatar = serializers.SerializerMethodField()
    role = serializers.ChoiceField(source="effective_role", choices=Role.choices, read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "full_name", "avatar", "role", "is_active"]
        read_only_fields = fields


class StaffUserSerializer(StaffUserCardSerializer):
    """A row in the admin area's user list. Needs the queryset's `habit_count` and
    `open_report_count` annotations."""

    habit_count = serializers.IntegerField(read_only=True)
    open_report_count = serializers.IntegerField(
        read_only=True, help_text="Open reports about this person."
    )

    class Meta(StaffUserCardSerializer.Meta):
        fields = [
            *StaffUserCardSerializer.Meta.fields,
            "email",
            "date_joined",
            "last_login",
            "habit_count",
            "open_report_count",
        ]
        read_only_fields = fields


class StaffUserUpdateSerializer(serializers.Serializer):
    """PATCH /api/admin/users/<id>/: send one or both."""

    is_active = serializers.BooleanField(
        required=False, help_text="false = deactivate, true = reactivate."
    )
    role = serializers.ChoiceField(choices=Role.choices, required=False, help_text="Admins only.")

    def validate(self, attrs: dict) -> dict:
        if not attrs:
            raise serializers.ValidationError("Send is_active and/or role.")
        return attrs


class UserStatsSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    active = serializers.IntegerField(help_text="Accounts that are switched on.")
    active_last_7_days = serializers.IntegerField(help_text="Logged in during the last 7 days.")
    new_last_7_days = serializers.IntegerField()
    deactivated = serializers.IntegerField()


class CheckInStatsSerializer(serializers.Serializer):
    last_24_hours = serializers.IntegerField()
    last_7_days = serializers.IntegerField()
    total = serializers.IntegerField()


class ChallengeStatsSerializer(serializers.Serializer):
    active = serializers.IntegerField(help_text="Started and not finished yet.")
    total = serializers.IntegerField()


class PledgeStatsSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    amount = serializers.IntegerField(help_text="Rupees (test mode).")


class PledgesByStatusSerializer(serializers.Serializer):
    def get_fields(self):
        return {status: PledgeStatsSerializer() for status in Pledge.Status.values}


class StatsSerializer(serializers.Serializer):
    """Read-only: the shape of GET /api/admin/stats/."""

    users = UserStatsSerializer()
    checkins = CheckInStatsSerializer()
    squads = serializers.IntegerField()
    challenges = ChallengeStatsSerializer()
    open_reports = serializers.IntegerField()
    pledges = PledgesByStatusSerializer(help_text="Count and rupees for each pledge status.")
