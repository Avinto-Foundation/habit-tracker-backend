import re

from rest_framework import serializers

from .models import validate_repo

GITHUB_URL = re.compile(r"^(https?://)?(www\.)?github\.com/", re.IGNORECASE)


class LinkedHabitSerializer(serializers.Serializer):
    habit = serializers.IntegerField(source="habit.id")
    name = serializers.CharField(source="habit.name")
    icon = serializers.CharField(source="habit.icon")
    repo = serializers.CharField(help_text="Empty: a push to any repository counts.")


class GitHubStatusSerializer(serializers.Serializer):
    """Read-only: the shape of GET /api/github/."""

    available = serializers.BooleanField(
        help_text="False when the server has no GitHub app set up (connecting is off)."
    )
    connected = serializers.BooleanField()
    login = serializers.CharField(allow_null=True, help_text="The GitHub username.")
    profile_url = serializers.URLField(allow_null=True)
    connected_at = serializers.DateTimeField(allow_null=True)
    last_synced_at = serializers.DateTimeField(allow_null=True)
    last_sync_error = serializers.CharField(
        allow_blank=True, help_text="Why the last sync failed; empty when it worked."
    )
    habits = LinkedHabitSerializer(many=True, help_text="Habits checked in from GitHub.")


class ConnectStartSerializer(serializers.Serializer):
    authorize_url = serializers.URLField(help_text="Send the browser here.")


class ConnectFinishSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=100, help_text="`code` from the return address.")
    state = serializers.CharField(max_length=500, help_text="`state` from the return address.")


class SyncResultSerializer(serializers.Serializer):
    created = serializers.IntegerField(help_text="New check-ins made by this sync.")
    status = GitHubStatusSerializer()


class HabitLinkSerializer(serializers.Serializer):
    """PUT /api/habits/<id>/github/"""

    repo = serializers.CharField(
        max_length=140,
        required=False,
        allow_blank=True,
        default="",
        help_text='Only count pushes to this repository, e.g. "octocat/hello-world" (a '
        "github.com link works too). Leave empty to count a push to any repository.",
    )

    def validate_repo(self, value: str) -> str:
        value = GITHUB_URL.sub("", value.strip()).rstrip("/")
        if value.endswith(".git"):
            value = value[:-4]
        if value:
            validate_repo(value)
        return value


class HabitLinkResultSerializer(serializers.Serializer):
    habit = serializers.IntegerField(source="habit_id")
    repo = serializers.CharField()
