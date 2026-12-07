from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from friends import services as friends
from friends.serializers import SharedHabitSerializer, UserCardSerializer

from . import services
from .models import MAX_MEMBERS, Squad

User = get_user_model()

ROLES = ["owner", "member"]


def role_of(squad: Squad, user) -> str:
    return "owner" if squad.owner_id == user.pk else "member"


class SquadWriteSerializer(serializers.ModelSerializer):
    """Body for creating or editing a squad (only the owner may edit)."""

    class Meta:
        model = Squad
        fields = ["name", "icon", "description"]
        extra_kwargs = {
            "icon": {"required": False, "help_text": "One emoji. Default 👥."},
            "description": {"required": False},
        }

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give your squad a name.")
        return value

    def validate_description(self, value: str) -> str:
        return value.strip()


class SquadSummarySerializer(serializers.ModelSerializer):
    """A squad in a list: what it is, who owns it, how big it is, and your role.

    Needs the request in the context. `member_count` comes from an annotation
    when there is one (lists), otherwise it's counted.
    """

    owner = UserCardSerializer(read_only=True)
    member_count = serializers.SerializerMethodField()
    my_role = serializers.SerializerMethodField()

    class Meta:
        model = Squad
        fields = ["id", "name", "icon", "description", "owner", "member_count", "my_role", "created_at"]
        read_only_fields = fields

    def get_member_count(self, squad) -> int:
        count = getattr(squad, "member_count", None)
        return count if count is not None else squad.memberships.count()

    @extend_schema_field(serializers.ChoiceField(choices=ROLES))
    def get_my_role(self, squad) -> str:
        return role_of(squad, self.context["request"].user)


class MemberSerializer(serializers.Serializer):
    """One member on the squad page, with the habits they share (and streaks)."""

    user = UserCardSerializer()
    role = serializers.ChoiceField(choices=ROLES)
    joined_at = serializers.DateTimeField()
    habits = SharedHabitSerializer(many=True, help_text="Habits not set to private.")
    nudged_today = serializers.BooleanField(help_text="I already nudged them today.")
    can_nudge = serializers.BooleanField(
        help_text="Show the Nudge button: not me, not nudged yet today, and they still have a "
        "shared habit to do today."
    )


class PendingInviteSerializer(serializers.Serializer):
    """An invite still waiting for an answer, as squad members see it."""

    id = serializers.IntegerField()
    user = UserCardSerializer(source="to_user", help_text="Who was invited.")
    invited_by = UserCardSerializer(source="from_user")
    created_at = serializers.DateTimeField()


class SquadDetailSerializer(SquadSummarySerializer):
    """The squad page. Needs `members` (list of member dicts) in the context."""

    members = serializers.SerializerMethodField()
    invites = serializers.SerializerMethodField()
    max_members = serializers.SerializerMethodField()

    class Meta(SquadSummarySerializer.Meta):
        fields = [*SquadSummarySerializer.Meta.fields, "max_members", "members", "invites"]
        read_only_fields = fields

    def get_member_count(self, squad) -> int:
        return len(self.context["members"])

    def get_max_members(self, squad) -> int:
        return MAX_MEMBERS

    @extend_schema_field(MemberSerializer(many=True))
    def get_members(self, squad) -> list:
        return MemberSerializer(self.context["members"], many=True, context=self.context).data

    @extend_schema_field(PendingInviteSerializer(many=True))
    def get_invites(self, squad) -> list:
        """Invites waiting for an answer (each one holds a place in the squad)."""
        invites = squad.invites.select_related("from_user", "to_user")
        return PendingInviteSerializer(invites, many=True, context=self.context).data


class InviteCreateSerializer(serializers.Serializer):
    """Body for inviting someone. Needs `squad` and the request in the context."""

    username = serializers.CharField(help_text="The @username of a friend (no @).")

    def validate_username(self, value: str):
        me = self.context["request"].user
        squad = self.context["squad"]
        username = value.strip().lstrip("@")
        user = User.objects.filter(username__iexact=username, is_active=True).first()
        if user is None:
            raise serializers.ValidationError("We couldn't find anyone with that username.")
        if user.pk == me.pk:
            raise serializers.ValidationError("You're already in this squad.")
        if services.is_member(squad, user):
            raise serializers.ValidationError("They're already in this squad.")
        if squad.invites.filter(to_user=user).exists():
            raise serializers.ValidationError("You've already invited them.")
        if not friends.are_friends(me, user):
            raise serializers.ValidationError("You can only invite friends.")
        if services.is_full(squad):
            raise serializers.ValidationError(
                f"This squad is full ({MAX_MEMBERS} people, counting pending invites)."
            )
        return user


class SquadBriefSerializer(serializers.ModelSerializer):
    """Just enough about a squad to decide whether to join."""

    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Squad
        fields = ["id", "name", "icon", "description", "member_count"]
        read_only_fields = fields

    def get_member_count(self, squad) -> int:
        return squad.memberships.count()


class MyInviteSerializer(serializers.Serializer):
    """An invite sent to me."""

    id = serializers.IntegerField()
    squad = SquadBriefSerializer()
    invited_by = UserCardSerializer(source="from_user")
    created_at = serializers.DateTimeField()
