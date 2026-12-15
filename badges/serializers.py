from rest_framework import serializers

from . import catalog


class BadgeSerializer(serializers.Serializer):
    """One badge, earned or not."""

    key = serializers.ChoiceField(choices=catalog.CHOICES)
    name = serializers.CharField()
    icon = serializers.CharField()
    description = serializers.CharField(help_text="How to earn it.")
    earned = serializers.BooleanField()
    earned_at = serializers.DateTimeField(allow_null=True)


class EarnedBadgeSerializer(serializers.Serializer):
    """A badge someone earned."""

    key = serializers.ChoiceField(choices=catalog.CHOICES)
    name = serializers.CharField()
    icon = serializers.CharField()
    description = serializers.CharField(help_text="How to earn it.")
    earned_at = serializers.DateTimeField()


class LevelSerializer(serializers.Serializer):
    points = serializers.IntegerField(
        help_text="10 per check-in, 50 per completed challenge."
    )
    level = serializers.IntegerField(help_text="1 to 10.")
    level_points = serializers.IntegerField(help_text="Points where this level started.")
    next_level_points = serializers.IntegerField(
        allow_null=True, help_text="Points needed for the next level; null at the top level."
    )


class MyBadgesSerializer(LevelSerializer):
    """Read-only: the shape of GET /api/badges/."""

    badges = BadgeSerializer(many=True, help_text="Every badge, in a fixed order.")


class AchievementsSerializer(LevelSerializer):
    """Points, level and earned badges, as a profile shows them."""

    badges = EarnedBadgeSerializer(many=True, help_text="Earned badges, oldest first.")


def badge_data(badge: catalog.Badge) -> dict:
    return {
        "key": badge.key,
        "name": badge.name,
        "icon": badge.icon,
        "description": badge.description,
    }
